"""Tests for the Letters left card: the shares are right, they follow the colours and the likelihood weights, and the page wiring is in place."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
import app as webapp
from wordle_coach import engine as E

CLIENT = webapp.app.test_client()


def eng():
    return webapp.get_engine(False)


def fitting(history):
    return eng().analyse(history).candidates


class Shares(unittest.TestCase):
    def test_every_share_matches_a_plain_count_of_the_fitting_words(self):
        history = [("slate", "y--g-")]
        words = fitting(history)
        d = eng().letter_shares(history)
        self.assertEqual(d["n"], len(words))
        for item in d["letters"]:
            expect = sum(item["letter"] in w for w in words) / len(words)
            self.assertAlmostEqual(item["share"], expect, places=9)

    def test_a_repeated_letter_counts_once_for_its_word(self):
        d = eng().letter_shares([])
        words = eng().answers
        self.assertEqual(d["n"], len(words))
        e = next(x for x in d["letters"] if x["letter"] == "e")
        self.assertAlmostEqual(e["share"], sum("e" in w for w in words) / len(words), places=9)   # "geese" is one word, not three

    def test_no_word_played_shows_all_26_letters_most_common_first(self):
        d = eng().letter_shares([])
        self.assertEqual(len(d["letters"]), 26)
        shares = [x["share"] for x in d["letters"]]
        self.assertEqual(shares, sorted(shares, reverse=True))
        self.assertEqual(d["letters"][0]["letter"], "e")

    def test_ruled_out_letters_drop_off_and_known_ones_stay(self):
        d = eng().letter_shares([("slate", "y--g-")])
        letters = {x["letter"] for x in d["letters"]}
        self.assertNotIn("l", letters)
        self.assertNotIn("a", letters)
        self.assertNotIn("e", letters)
        self.assertIn("s", letters)
        self.assertIn("t", letters)
        self.assertEqual(d["found"], {"s": 1, "t": 2})

    def test_the_order_changes_with_the_colours(self):
        """Letters that go with E and S are not the ones that go with P and L."""
        def top(history):
            return [x["letter"] for x in eng().letter_shares(history)["letters"] if x["letter"] not in "".join(w for w, _ in history)][:5]
        self.assertNotEqual(top([("press", "y---y")]), top([("plump", "yy---")]))

    def test_by_place_lists_match_a_plain_count(self):
        history = [("slate", "y--g-")]
        words = fitting(history)
        d = eng().letter_shares(history, per_position=26)
        for place, rows in enumerate(d["positions"]):
            for item in rows:
                expect = sum(w[place] == item["letter"] for w in words) / len(words)
                self.assertAlmostEqual(item["share"], expect, places=9)
        self.assertEqual([x["letter"] for x in d["positions"][3]], ["t"])      # the green T is the only letter for place 4

    def test_only_the_top_few_letters_are_listed_for_each_place(self):
        d = eng().letter_shares([])
        self.assertTrue(all(len(p) == 8 for p in d["positions"]))

    def test_used_before_words_count_for_less_when_the_coach_weights_them(self):
        e = eng()
        used = {w for w in e.answers if "q" in w}
        prior = E.make_prior(used, 0.001, e.answers)
        plain = next((x["share"] for x in e.letter_shares([])["letters"] if x["letter"] == "q"), 0)
        weighted = next((x["share"] for x in e.letter_shares([], prior=prior)["letters"] if x["letter"] == "q"), 0)
        self.assertGreater(plain, 0)
        self.assertLess(weighted, plain / 100)

    def test_colours_that_contradict_each_other_give_an_empty_list(self):
        d = eng().letter_shares([("slate", "ggggy")])
        self.assertEqual(d["n"], 0)
        self.assertEqual(d["letters"], [])
        self.assertEqual(len(d["positions"]), 5)

    def test_a_solved_game_leaves_just_that_word(self):
        d = eng().letter_shares([("slate", "ggggg")])
        self.assertEqual(d["n"], 1)
        self.assertEqual({x["letter"] for x in d["letters"]}, set("slate"))


class Api(unittest.TestCase):
    def post(self, body, **kw):
        return CLIENT.post("/api/letters", json=body, **kw)

    def test_upper_case_letters_and_colours_come_back(self):
        d = self.post({"history": [{"word": "slate", "pattern": "y--g-"}]}).get_json()
        self.assertEqual(d["found"], {"S": 1, "T": 2})
        self.assertTrue(all(x["letter"].isupper() for x in d["letters"]))
        self.assertTrue(all(x["letter"].isupper() for p in d["positions"] for x in p))

    def test_it_counts_the_same_words_as_the_coach_does(self):
        """Same settings, same words: here the "Allow new words" tickbox changes how many words fit, for both."""
        h = [{"word": "slate", "pattern": "y--g-"}]
        for extra in ({}, {"new_words": False}, {"pool": "all", "new_words": False}):
            mine = self.post({"history": h, **extra}).get_json()["n"]
            theirs = CLIENT.post("/api/analyse", json={"history": h, **extra}).get_json()["n"]
            self.assertEqual(mine, theirs, extra)
        self.assertLess(self.post({"history": h, "new_words": False}).get_json()["n"], self.post({"history": h}).get_json()["n"])

    def test_an_unknown_word_is_a_plain_error(self):
        r = self.post({"history": [{"word": "zzzzz", "pattern": "-----"}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("error", r.get_json())

    def test_it_refuses_other_hosts_and_non_json(self):
        self.assertEqual(self.post({"history": []}, headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(CLIENT.post("/api/letters", data="x=1", content_type="text/plain").status_code, 415)


class Page(unittest.TestCase):
    def test_the_card_and_its_tickbox_are_on_the_page(self):
        html = CLIENT.get("/").get_data(as_text=True)
        for ident in ("lettersCard", "lettersOnly", "lettersOut", "suggestCard"):
            self.assertIn(f'id="{ident}"', html)

    def test_ticking_hides_best_next_guess_and_unticking_brings_it_back(self):
        js = CLIENT.get("/static/app.js").get_data(as_text=True)
        self.assertIn('$("suggestCard").hidden = lettersOn()', js)
        self.assertIn('"/api/letters"', js)
        self.assertIn("if (!o || lettersOn())", js)               # the Real guess or filler panel names the coach's picks, so it hides too
        self.assertIn("if (!lettersOn()) runAnalysis();", js)    # unticking rebuilds the panels
        self.assertIn('if (lettersOn()) $("optionsCard").hidden = true;', js)   # ticking hides it straight away
        self.assertIn("refreshLetters(h)", js)                  # refreshed after every analysis, including errors
        self.assertNotIn("innerHTML", js)


if __name__ == "__main__":
    unittest.main()
