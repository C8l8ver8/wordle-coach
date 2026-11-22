"""Tests for the word-trap warning (words that differ in just one letter, like EIGHT FIGHT MIGHT ...)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
from wordle_coach import traps
from wordle_coach.engine import WordleEngine, score_guess
from wordle_coach.words import load_lists

ANSWERS, GUESSES = load_lists()
ENGINE = WordleEngine(ANSWERS, GUESSES)
IGHT = [w for w in ANSWERS if w.endswith("ight")]
NINE = ["rally", "rajah", "rangy", "ranch", "randy", "rabbi", "rainy", "radii", "rabid"]   # a real position with no trap


class FindTrap(unittest.TestCase):
    def test_the_ight_family_is_found(self):
        t = traps.find_trap(IGHT, 4)
        self.assertEqual(t["pattern"], "_ight")
        self.assertEqual(t["size"], len(IGHT))
        self.assertEqual(t["level"], "danger")
        self.assertNotIn("t", t["testable"])          # T is also in the shared part, so testing it tells you nothing
        self.assertIn("f", t["testable"])

    def test_no_trap_when_the_words_do_not_share_a_pattern(self):
        self.assertIsNone(traps.find_trap(NINE, 4))
        self.assertIsNone(traps.find_trap(NINE[:2], 4))

    def test_a_small_family_among_many_words_is_not_flagged(self):
        many = ["batty", "catty", "fatty", "patty"] + [w for w in ANSWERS[:40] if not w.endswith("atty")]
        self.assertIsNone(traps.find_trap(many, 5))

    def test_three_words_are_flagged_only_when_there_is_no_spare_guess(self):
        three = ["dumpy", "jumpy", "lumpy"]
        self.assertIsNone(traps.find_trap(three, 5))
        self.assertEqual(traps.find_trap(three, 3)["level"], "danger")

    def test_level_is_watch_when_there_are_spare_guesses(self):
        t = traps.find_trap(["batch", "catch", "hatch", "latch"], 6)
        self.assertEqual(t["level"], "watch")

    def test_no_guesses_left_means_no_warning(self):
        self.assertIsNone(traps.find_trap(IGHT, 0))


class Describe(unittest.TestCase):
    def test_hard_mode_says_one_letter_per_guess(self):
        t = traps.find_trap([w for w in IGHT if w != "light"], 4)
        legal = [w for w in GUESSES if w.endswith("ight")]
        d = traps.describe(t, "eight", True, legal)
        self.assertEqual(d["title"], "Word trap: _IGHT")
        self.assertTrue(any("Hard Mode" in line and "only one" in line for line in d["lines"]))
        self.assertIn("EIGHT", d["lines"][0])

    def test_normal_mode_names_a_word_that_tests_several_letters(self):
        t = traps.find_trap([w for w in IGHT if w != "light"], 4)
        d = traps.describe(t, "eight", False, GUESSES)
        self.assertTrue(any("tests" in line and "at once" in line for line in d["lines"]))
        self.assertIn("avoid this next time", d["tip"])


class EdgeCases(unittest.TestCase):
    def test_a_family_whose_letters_are_all_in_the_shared_part_does_not_crash(self):
        t = {"pattern": "_aaaa", "slot": 0, "words": ["aaaaa", "baaaa", "caaaa"], "letters": ["a", "b", "c"], "testable": [],
             "size": 3, "left": 3, "guesses_left": 3, "level": "danger"}
        d = traps.describe(t, "baaaa", False, ["aaaaa"])
        self.assertEqual(d["tip"], "")
        self.assertEqual(traps._join([]), "")
        self.assertEqual(traps._join(["x"]), "x")


class WayOut(unittest.TestCase):
    TRAP = {"pattern": "_ight", "slot": 0, "words": ["eight", "fight", "might", "night", "right", "sight"],
            "letters": ["e", "f", "m", "n", "r", "s"], "testable": ["e", "f", "m", "n", "r", "s"],
            "size": 6, "left": 6, "guesses_left": 4, "level": "danger"}

    def test_a_word_outside_the_family_is_said_not_to_win(self):
        d = traps.describe(self.TRAP, "night", False, ["night", "fermns"[:5]], candidates=self.TRAP["words"])
        self.assertTrue(any("cannot be the answer" in l for l in d["lines"]))

    def test_a_played_word_left_out_of_the_choices_is_not_offered(self):
        d = traps.describe(self.TRAP, "night", False, ["mensr", "night"], candidates=self.TRAP["words"])
        self.assertTrue(any("MENSR" in l for l in d["lines"]))
        d = traps.describe(self.TRAP, "night", False, ["night"], candidates=self.TRAP["words"])
        self.assertFalse(any("MENSR" in l for l in d["lines"]))


class InTheApp(unittest.TestCase):
    def analyse(self, answer, guesses, hard=True):
        import app as webapp
        client = webapp.app.test_client()
        hist = [{"word": g, "pattern": "".join("-yg"[(score_guess(g, answer) // 3 ** i) % 3] for i in range(5))} for g in guesses]
        r = client.post("/api/analyse", json={"history": hist, "hard_mode": hard, "used_weight": 0.1, "used_by_age": True,
                                              "pool": "answers", "new_words": False}, headers={"Host": "127.0.0.1"})
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def test_the_trap_appears_for_the_ight_position(self):
        d = self.analyse("night", ["light"])
        self.assertIsNotNone(d["trap"])
        self.assertEqual(d["trap"]["title"], "Word trap: _IGHT")

    def test_no_trap_on_an_ordinary_position(self):
        self.assertIsNone(self.analyse("randy", ["peart", "maror"])["trap"])

    def test_no_trap_on_the_first_guess(self):
        self.assertIsNone(self.analyse("night", [])["trap"])


if __name__ == "__main__":
    unittest.main()
