"""Tests for the random starting word: a fair draw, a cooldown, and a history file that can't be broken by bad data."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
import app as webapp
from wordle_coach import randomopener as R

CLIENT = webapp.app.test_client()


def words(n):
    """n distinct five-letter words."""
    import itertools
    return ["".join(t) + "ab" for t in itertools.islice(itertools.product("abcdefghijklmnopqrstuvwxyz", repeat=3), n)]


class First:
    """A stand-in for the random source that always takes the first word, so the rest of the logic can be checked exactly."""
    @staticmethod
    def choice(seq):
        return seq[0]


class Draw(unittest.TestCase):
    def test_only_words_that_are_allowed_are_offered(self):
        pool = words(50)
        recent = pool[:10]
        excluded = set(pool[10:20])
        for _ in range(300):
            d = R.draw(pool, recent, excluded)
            self.assertIn(d["word"], pool[20:])
        self.assertEqual((d["pool_size"], d["resting"], d["available"]), (40, 10, 30))   # 50 words, 10 never offered, 10 resting

    def test_counts_resting_words_that_are_in_the_pool(self):
        pool = words(50)
        d = R.draw(pool, pool[:10] + ["zzzzz"], set())
        self.assertEqual((d["pool_size"], d["resting"], d["available"], d["ignored_rest"]), (50, 10, 40, False))

    def test_the_word_on_show_is_not_offered_again(self):
        pool = words(5)
        for _ in range(100):
            self.assertNotEqual(R.draw(pool, [], set(), avoid=pool[2])["word"], pool[2])
        self.assertEqual(R.draw(pool[:1], [], set(), avoid=pool[0])["word"], pool[0])   # (only one left: it has to be that one)

    def test_every_word_resting_means_the_rest_list_is_ignored_not_an_error(self):
        pool = words(3)
        d = R.draw(pool, pool, set())
        self.assertIn(d["word"], pool)
        self.assertTrue(d["ignored_rest"])
        self.assertEqual(d["resting"], 0)

    def test_nothing_to_choose_from_is_a_clear_error(self):
        with self.assertRaises(ValueError):
            R.draw(words(3), [], set(words(3)))

    def test_only_the_last_cooldown_words_rest(self):
        pool = words(20)
        recent = pool[:10]                               # oldest first
        with mock.patch.object(R, "COOLDOWN", 4):
            d = R.draw(pool, recent, set(), rng=First)
        self.assertEqual(d["word"], pool[0])             # pool[0] is the oldest and has rested long enough
        self.assertEqual(d["resting"], 4)

    def test_every_word_has_the_same_chance(self):
        """20 words, 60,000 draws: the counts must look like fair dice (chi-square limit far beyond chance, so this never flakes)."""
        pool = words(20)
        counts = dict.fromkeys(pool, 0)
        for _ in range(60000):
            counts[R.draw(pool, [], set())["word"]] += 1
        expected = 60000 / 20
        chi_square = sum((c - expected) ** 2 / expected for c in counts.values())
        self.assertLess(chi_square, 60)                  # 19 degrees of freedom: 60 is about one chance in half a million

    def test_a_word_never_returns_within_the_cooldown(self):
        pool = words(300)
        recent: list[str] = []
        last_seen: dict[str, int] = {}
        with mock.patch.object(R, "COOLDOWN", 100):
            for t in range(3000):
                w = R.draw(pool, recent, set())["word"]
                if w in last_seen:
                    self.assertGreaterEqual(t - last_seen[w], 101, w)
                last_seen[w] = t
                recent = R._clean(recent + [w])[-R.COOLDOWN:]

    def test_every_word_still_turns_up_equally_often_over_a_long_run(self):
        pool = words(40)
        recent: list[str] = []
        counts = dict.fromkeys(pool, 0)
        with mock.patch.object(R, "COOLDOWN", 10):
            for _ in range(40000):
                w = R.draw(pool, recent, set())["word"]
                counts[w] += 1
                recent = R._clean(recent + [w])[-R.COOLDOWN:]
        self.assertLess(max(counts.values()) / min(counts.values()), 1.3)      # about 1000 each, spread of a few per cent

    def test_uses_the_operating_systems_random_numbers(self):
        import secrets
        self.assertIsInstance(R._rng, secrets.SystemRandom)


class HistoryFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "random_openers.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_missing_file_is_an_empty_list(self):
        self.assertEqual(R.load_recent(self.path), [])

    def test_damaged_or_odd_files_are_an_empty_list(self):
        for text in ("", "{", "not json", "[]", "null", "42", '{"recent": 5}', '{"recent": "abcde"}', '{"recent": null}'):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(R.load_recent(self.path), [], text)

    def test_bad_entries_are_dropped_and_the_rest_kept(self):
        self.path.write_text(json.dumps({"recent": ["crane", "ABCDE", 7, None, "abcd", "abcdef", "ab-de", " slate ", "crane", {}]}), encoding="utf-8")
        self.assertEqual(R.load_recent(self.path), ["abcde", "slate", "crane"])      # (repeats keep the newest place)

    def test_a_long_list_keeps_the_newest_words(self):
        many = words(R.COOLDOWN + 50)
        self.path.write_text(json.dumps({"recent": many}), encoding="utf-8")
        self.assertEqual(R.load_recent(self.path), many[-R.COOLDOWN:])

    def test_marking_a_word_played_writes_a_valid_file(self):
        R.mark_played("Crane", self.path)
        R.mark_played("slate", self.path)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"version": 1, "recent": ["crane", "slate"]})
        self.assertFalse(self.path.with_suffix(".json.tmp").exists())             # (no leftover half-written file)

    def test_playing_a_word_again_moves_it_to_the_end_instead_of_listing_it_twice(self):
        for w in ("crane", "slate", "crane"):
            R.mark_played(w, self.path)
        self.assertEqual(R.load_recent(self.path), ["slate", "crane"])

    def test_the_list_never_grows_past_the_cooldown(self):
        with mock.patch.object(R, "COOLDOWN", 5):
            for w in words(12):
                R.mark_played(w, self.path)
            self.assertEqual(R.load_recent(self.path), words(12)[-5:])

    def test_a_bad_word_is_refused_and_nothing_is_written(self):
        for bad in ("", "abcd", "abcdef", "ab1de", "ab de"):
            with self.assertRaises(ValueError):
                R.mark_played(bad, self.path)
        self.assertFalse(self.path.exists())

    def test_marking_played_repairs_a_damaged_file(self):
        self.path.write_text("{ this is not json", encoding="utf-8")
        R.mark_played("crane", self.path)
        self.assertEqual(R.load_recent(self.path), ["crane"])


class ExcludeFile(unittest.TestCase):
    def test_reads_words_ignores_comments_and_junk(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.txt"
            p.write_text("# words I never want\nCRANE\n\n  slate  # a trailing note\nabcd\nno way\n#hidden\n", encoding="utf-8")
            self.assertEqual(R.excluded_words(p), {"crane", "slate"})
            self.assertEqual(R.excluded_words(Path(tmp) / "missing.txt"), set())


class Api(unittest.TestCase):
    """The two web calls, using temporary files so your own history is never touched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.patches = [mock.patch.object(R, "HISTORY_FILE", base / "random_openers.json"),
                        mock.patch.object(R, "EXCLUDE_FILE", base / "random_exclude.txt")]
        for p in self.patches:
            p.start()
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches:
            self.addCleanup(p.stop)

    def draw(self, **body):
        r = CLIENT.post("/api/random_opener", json=body)
        return r.status_code, r.get_json()

    def played(self, **body):
        r = CLIENT.post("/api/random_opener_played", json=body)
        return r.status_code, r.get_json()

    def test_a_word_comes_from_the_chosen_pool(self):
        eng = webapp.get_engine(False)
        code, d = self.draw(pool="answers")
        self.assertEqual(code, 200)
        self.assertIn(d["word"].lower(), set(eng.answers))
        self.assertEqual(d["pool_size"], len(eng.answers))
        self.assertTrue(d["word"].isupper() and len(d["word"]) == 5)
        code, d = self.draw(pool="all")
        self.assertIn(d["word"].lower(), set(eng.guesses))
        self.assertEqual(d["pool_size"], len(eng.guesses))
        self.assertEqual(d["cooldown"], 365)

    def test_the_default_pool_is_the_answers(self):
        code, d = self.draw()
        self.assertEqual(d["pool_size"], len(webapp.get_engine(False).answers))

    def test_bad_requests_get_a_plain_error(self):
        for body in ({"pool": "other"}, {"remember": "yes"}, {"avoid": 5}):
            code, d = self.draw(**body)
            self.assertEqual(code, 400, body)
        self.assertEqual(self.played(word="zzzzz")[0], 400)            # not a valid word
        self.assertEqual(self.played(word=5)[0], 400)
        self.assertEqual(self.played(word="crane", remember="no")[0], 400)

    def test_asking_for_a_word_uses_nothing_up(self):
        for _ in range(5):
            self.draw(pool="answers")
        self.assertFalse(R.HISTORY_FILE.exists())

    def test_a_played_word_rests_and_the_next_draw_skips_it(self):
        with mock.patch.object(R, "_rng", First):
            first = self.draw(pool="answers")[1]["word"].lower()
            self.assertEqual(self.played(word=first), (200, {"recorded": True, "kept": 1}))
            d = self.draw(pool="answers")[1]
            self.assertNotEqual(d["word"].lower(), first)
            self.assertEqual(d["resting"], 1)
            self.assertEqual(d["available"], d["pool_size"] - 1)

    def test_one_rest_list_covers_both_pools(self):
        with mock.patch.object(R, "_rng", First):
            word = self.draw(pool="answers")[1]["word"].lower()
            self.played(word=word)
            d = self.draw(pool="all")[1]
        self.assertEqual(d["resting"], 1)                              # (answers are part of the valid guesses)
        self.assertNotEqual(d["word"].lower(), word)

    def test_a_word_played_from_the_big_pool_rests_in_the_answers_pool_when_it_is_an_answer(self):
        answer = webapp.get_engine(False).answers[0]
        self.played(word=answer)
        with mock.patch.object(R, "_rng", First):
            d = self.draw(pool="answers")[1]
        self.assertEqual((d["resting"], d["word"].lower() == answer), (1, False))

    def test_asking_again_gives_a_different_word(self):
        with mock.patch.object(R, "_rng", First):
            a = self.draw(pool="answers")[1]["word"]
            b = self.draw(pool="answers", avoid=a.lower())[1]["word"]
        self.assertNotEqual(a, b)

    def test_remember_off_ignores_and_keeps_no_list(self):
        R.mark_played("aahed")
        with mock.patch.object(R, "_rng", First):
            d = self.draw(pool="all", remember=False)[1]
        self.assertEqual((d["word"], d["resting"], d["remembering"]), ("AAHED", 0, False))   # the first word, though it rests
        self.assertEqual(self.played(word="crane", remember=False), (200, {"recorded": False}))
        self.assertEqual(R.load_recent(), ["aahed"])

    def test_words_in_the_exclude_file_are_never_offered(self):
        R.EXCLUDE_FILE.write_text("# never\naahed\n", encoding="utf-8")
        with mock.patch.object(R, "_rng", First):
            d = self.draw(pool="all")[1]
        self.assertNotEqual(d["word"], "AAHED")
        self.assertEqual(d["pool_size"], len(webapp.get_engine(False).guesses) - 1)


class Page(unittest.TestCase):
    def test_the_page_has_the_random_word_controls(self):
        html = CLIENT.get("/").get_data(as_text=True)
        for ident in ("randomCard", "randomPool", "randomBtn", "randomRemember", "randomMsg", "randomOut"):
            self.assertIn(f'id="{ident}"', html)
        js = CLIENT.get("/static/app.js").get_data(as_text=True)
        for name in ("/api/random_opener", "/api/random_opener_played", "randomWordWasPlayed"):
            self.assertIn(name, js)
        self.assertIn(f'<span id="randomCooldown">{R.COOLDOWN}</span> starting words', html)   # same number as the server

    def test_the_random_code_never_uses_innerhtml(self):
        js = CLIENT.get("/static/app.js").get_data(as_text=True)
        self.assertNotIn("innerHTML", js)

    def test_a_used_word_is_still_recorded_after_another_draw(self):
        js = CLIENT.get("/static/app.js").get_data(as_text=True)
        self.assertIn("randomUsed", js)
        self.assertIn("wc-random-pending", js)

    def test_both_routes_refuse_other_hosts_and_non_json(self):
        for url in ("/api/random_opener", "/api/random_opener_played"):
            r = CLIENT.post(url, json={"word": "crane"}, headers={"Host": "evil.example"})
            self.assertEqual(r.status_code, 403, url)
            r = CLIENT.post(url, data="word=crane", content_type="text/plain")
            self.assertEqual(r.status_code, 415, url)

    def test_the_random_card_hides_once_a_guess_is_in(self):
        js = CLIENT.get("/static/app.js").get_data(as_text=True)
        self.assertIn('$("randomCard").hidden = history.length > 0', js)


if __name__ == "__main__":
    unittest.main()
