import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
import app as webapp
from wordle_coach import dictionary
from wordle_coach.words import load_lists


def post(path, body):
    r = webapp.app.test_client().post(path, json=body)
    return r.status_code, r.get_json()


class OfflineLookup(unittest.TestCase):
    def test_a_word_comes_with_meaning_and_an_american_pronunciation(self):
        d = dictionary.lookup("rayon")
        self.assertTrue(d["found"] and d["has_meaning"])
        self.assertEqual(d["senses"][0]["pos"], "noun")
        self.assertIn("fabric", d["senses"][0]["defs"][0])
        self.assertTrue(d["us"] and d["us_say"])

    def test_no_australian_or_uk_pronunciation_is_made_up(self):
        d = dictionary.lookup("tarps")
        self.assertNotIn("au", d)
        self.assertNotIn("au_say", d)
        self.assertEqual(d["audio"], {})
        entry = dictionary._load(str(dictionary.DATA_DIR / "dictionary.json"))["tarps"]
        self.assertEqual(set(entry) - {"f"}, {"us", "us_say"})

    def test_pronunciation_is_also_given_in_plain_english_spelling(self):
        self.assertEqual(dictionary.lookup("tarps")["us_say"], "tahrps")
        self.assertEqual(dictionary.lookup("moxie")["us_say"], "MAHK-see")     # the loud syllable is in capitals
        self.assertEqual(dictionary.lookup("night")["us_say"], "nyt")

    def test_an_inflected_word_points_to_its_base_word(self):
        d = dictionary.lookup("raced")
        self.assertEqual(d["forms"][0]["base"], "race")

    def test_a_word_the_data_lacks_is_reported_as_not_found(self):
        d = dictionary.lookup("salet")
        self.assertFalse(d["found"])
        self.assertFalse(d["has_meaning"] if "has_meaning" in d else False)

    def test_input_is_checked_and_case_does_not_matter(self):
        self.assertEqual(dictionary.lookup("  RaYoN ")["word"], "RAYON")
        for bad in ("", "a", "two words", "caf3", "x" * 30, None, 5):
            with self.assertRaises(ValueError):
                dictionary.lookup(bad)

    def test_most_answers_have_a_meaning(self):
        answers, _ = load_lists(include_past=False)
        have = sum(1 for w in answers if dictionary.lookup(w).get("has_meaning"))
        self.assertGreater(have / len(answers), 0.9)


class OnlineLookup(unittest.TestCase):
    SAMPLE = [{"word": "moxie", "phonetic": "/ˈmɒksi/", "meanings": [
        {"partOfSpeech": "noun", "definitions": [{"definition": "Courage and determination."}, {"definition": "Energy."}]}]}]

    def test_the_online_answer_is_turned_into_the_same_shape(self):
        d = dictionary.parse_online(self.SAMPLE, "moxie")
        self.assertTrue(d["found"] and d["online"])
        self.assertEqual(d["senses"][0], {"pos": "noun", "defs": ["Courage and determination.", "Energy."]})
        self.assertEqual(d["other_ipa"], "/ˈmɒksi/")

    def test_recordings_are_labelled_by_accent(self):
        data = [{"word": "hello", "phonetics": [
            {"text": "/h\u0259\u02c8l\u0259\u028a/", "audio": "https://api.dictionaryapi.dev/media/pronunciations/en/hello-au.mp3"},
            {"audio": "https://api.dictionaryapi.dev/media/pronunciations/en/hello-uk.mp3"},
            {"audio": "//ssl.gstatic.com/dictionary/static/sounds/20200429/hello--_gb_1.mp3"},
            {"audio": "https://api.dictionaryapi.dev/media/pronunciations/en/hello-us.mp3"},
            {"audio": "http://insecure.example/hello-au.mp3"}], "meanings": []}]
        d = dictionary.parse_online(data, "hello")
        self.assertEqual(sorted(d["audio"]), ["au", "uk", "us"])
        self.assertTrue(d["audio"]["au"].endswith("hello-au.mp3") and d["audio"]["au"].startswith("https://"))
        self.assertTrue(d["audio"]["uk"].endswith("hello-uk.mp3"))             # the first UK link wins
        self.assertIsNone(dictionary.accent_of("https://x.example/word.mp3"))

    def test_lookup_online_uses_the_service_and_sends_only_the_word(self):
        seen = {}

        def fake(req, timeout):
            seen["url"], seen["timeout"] = req.full_url, timeout
            return io.BytesIO(json.dumps(self.SAMPLE).encode())
        d = dictionary.lookup_online("Moxie", opener=fake)
        self.assertTrue(d["found"])
        self.assertTrue(seen["url"].endswith("/moxie"))
        self.assertLessEqual(seen["timeout"], 10)

    def test_no_entry_and_no_connection_are_reported_plainly(self):
        def not_found(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

        def down(req, timeout):
            raise urllib.error.URLError("no network")
        self.assertFalse(dictionary.lookup_online("zzzzz", opener=not_found)["found"])
        with self.assertRaises(ConnectionError):
            dictionary.lookup_online("moxie", opener=down)


class DefineEndpoint(unittest.TestCase):
    def test_define_returns_the_entry(self):
        code, d = post("/api/define", {"word": "rayon"})
        self.assertEqual(code, 200)
        self.assertTrue(d["found"])

    def test_bad_input_is_a_400(self):
        code, d = post("/api/define", {"word": "no way"})
        self.assertEqual(code, 400)
        self.assertIn("letters", d["error"])

    def test_an_unreachable_online_dictionary_is_a_clear_502(self):
        from unittest import mock
        with mock.patch.object(dictionary, "lookup_online", side_effect=ConnectionError("Couldn't reach the online dictionary.")):
            code, d = post("/api/define", {"word": "moxie", "online": True})
        self.assertEqual(code, 502)
        self.assertIn("online dictionary", d["error"])


if __name__ == "__main__":
    unittest.main()


class WiktionaryAndAnagrams(unittest.TestCase):
    SAMPLE = {"en": [{"partOfSpeech": "Noun", "language": "English",
                      "definitions": [{"definition": '<i>Alternative form of <a href="/wiki/sallet">sallet</a></i> ("helmet").'}]}],
              "nl": [{"partOfSpeech": "Noun", "definitions": [{"definition": "dutch only"}]}]}

    def _opener(self, wiki):
        import io
        import urllib.error

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def op(req, timeout):
            if "dictionaryapi" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
            if wiki is None:
                raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
            return Resp(json.dumps(wiki).encode())
        return op

    def test_parse_wiktionary_strips_html_and_keeps_english_only(self):
        s = dictionary.parse_wiktionary(self.SAMPLE, "salet")["senses"]
        self.assertEqual(s, [{"pos": "noun", "defs": ['Alternative form of sallet ("helmet").']}])

    def test_wiktionary_is_the_fallback_when_the_first_service_has_nothing(self):
        d = dictionary.lookup_online("salet", opener=self._opener(self.SAMPLE))
        self.assertTrue(d["has_meaning"])
        self.assertIn("Wiktionary", d["source"])

    def test_no_entry_anywhere_is_not_an_error(self):
        d = dictionary.lookup_online("zzzzz", opener=self._opener(None))
        self.assertFalse(d["has_meaning"])
        self.assertIn("Wiktionary", d["source"])

    def test_anagrams_endpoint(self):
        d = post("/api/anagrams", {"word": "stale"})[1]
        words = {i["word"] for i in d["items"]}
        self.assertTrue({"SLATE", "LEAST", "STEAL"} <= words)
        self.assertNotIn("STALE", words)
        self.assertEqual(d["letters"], "AELST")
        self.assertEqual(post("/api/anagrams", {"word": "xx"})[1]["items"], [])
        self.assertEqual(post("/api/anagrams", {"word": "1"})[0], 400)
