"""Run with:  python -m unittest discover -s tests -v   (from the project folder)"""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
from wordle_coach.engine import (ALL_GREEN, WordleEngine, decode, encode, hard_mode_violation,
                                 parse_pattern, pattern_to_emoji, score_guess)
from wordle_coach.explain import explain_comparison, explain_suggestion
from wordle_coach.words import load_lists

ANSWERS, GUESSES = load_lists()
ENGINE = WordleEngine(ANSWERS, GUESSES)


def colours(guess, answer):
    return "".join("-yg"[d] for d in decode(score_guess(guess, answer)))


class ScoringRules(unittest.TestCase):
    def test_all_green(self):
        self.assertEqual(score_guess("crane", "crane"), ALL_GREEN)

    def test_duplicate_letters(self):
        # classic traps with repeated letters
        self.assertEqual(colours("speed", "abide"), "--y-y")
        self.assertEqual(colours("eerie", "where"), "y-y-g")
        self.assertEqual(colours("llama", "hello"), "yy---")
        # the 2nd E in GEESE finds no spare E, because the other three Es are greens
        self.assertEqual(colours("geese", "these"), "--ggg")
        self.assertEqual(colours("robot", "floor"), "yy-g-")
        # only two Ls and one A in LABEL: the second A and the extra L can't be yellow
        self.assertEqual(colours("allay", "label"), "yyy--")
        # the green A is matched first; only one spare A remains for a yellow
        self.assertEqual(colours("aabbb", "caaaa"), "yg---")

    def test_matrix_matches_reference(self):
        rnd = random.Random(3)
        for _ in range(5000):
            gi, ai = rnd.randrange(len(ENGINE.guesses)), rnd.randrange(len(ENGINE.answers))
            self.assertEqual(int(ENGINE.M[gi, ai]), score_guess(ENGINE.guesses[gi], ENGINE.answers[ai]))

    def test_parse_pattern(self):
        self.assertEqual(parse_pattern("g-y--"), encode([2, 0, 1, 0, 0]))
        self.assertEqual(parse_pattern("\U0001f7e9⬛\U0001f7e8⬛⬛"), encode([2, 0, 1, 0, 0]))
        self.assertEqual(pattern_to_emoji(ALL_GREEN), "\U0001f7e9" * 5)
        with self.assertRaises(ValueError):
            parse_pattern("gg")
        with self.assertRaises(ValueError):
            parse_pattern("gzgyg")


class Solving(unittest.TestCase):
    def test_candidates_shrink_and_contain_answer(self):
        answer = "blush"
        history = [("slate", score_guess("slate", answer))]
        an = ENGINE.analyse(history)
        self.assertIn(answer, an.candidates)
        self.assertLess(an.n, len(ANSWERS))

    def test_known_best_opener_family(self):
        top = {s.word for s in ENGINE.analyse([], top=10).top}
        self.assertTrue({"soare", "roate"} & top)

    def test_prefers_possible_answer_when_two_left(self):
        # Find a real position with exactly two candidates left, then check the coach
        # recommends one of them (50% chance to win) instead of an equally-splitting outsider.
        found = 0
        for answer in ANSWERS[::40]:
            history = [("slate", score_guess("slate", answer)), ("crony", score_guess("crony", answer))]
            an = ENGINE.analyse(history, top=3)
            if an.n == 2:
                found += 1
                self.assertTrue(an.best.is_candidate)
        self.assertGreater(found, 0, "test data never produced a two-candidate position")

    def test_single_candidate_is_best(self):
        # follow the coach's own advice until one candidate is left; it must then say that word
        answer = "blush"
        history = []
        for _ in range(6):
            an = ENGINE.analyse(history)
            if an.n == 1:
                self.assertEqual(an.best.word, answer)
                return
            history.append((an.best.word, score_guess(an.best.word, answer)))
        self.fail("never isolated the answer within six guesses")

    def test_contradiction_detected(self):
        an = ENGINE.analyse([("slate", parse_pattern("ggggg")), ("crane", parse_pattern("ggggg"))], pool="answers")
        self.assertTrue(an.contradiction)

    def test_unknown_word_rejected(self):
        with self.assertRaises(ValueError):
            ENGINE.analyse([("zzzzz", "-----")])

    def test_fallback_to_full_list(self):
        # 'aahed' is a valid guess but not an answer; the answer-list search finds nothing and widens
        history = [("aahed", parse_pattern("ggggg"))]
        an = ENGINE.analyse(history)
        self.assertEqual(an.pool, "all")
        self.assertEqual(an.candidates, ["aahed"])


class HardMode(unittest.TestCase):
    def test_violations(self):
        history = [("crane", parse_pattern("g-y--"))]        # C green in 1st place, A yellow
        self.assertIsNotNone(hard_mode_violation(history, "slate"))   # first letter must be C
        self.assertIsNotNone(hard_mode_violation(history, "cough"))   # must contain A
        self.assertIsNone(hard_mode_violation(history, "cloak"))

    def test_hard_mode_best_is_legal(self):
        history = [("crane", parse_pattern("g-y--"))]
        an = ENGINE.analyse(history, hard_mode=True)
        self.assertIsNone(hard_mode_violation(ENGINE.normalise_history(history), an.best.word))
        for s in an.top:
            self.assertIsNone(hard_mode_violation(ENGINE.normalise_history(history), s.word))

    def test_hard_mode_never_better_than_normal(self):
        history = [("slate", score_guess("slate", "blush"))]
        normal = ENGINE.analyse(history).best.score
        hard = ENGINE.analyse(history, hard_mode=True).best.score
        self.assertLessEqual(hard, normal + 1e-9)


class Explanations(unittest.TestCase):
    def test_start_word_comparison(self):
        res = ENGINE.compare([], "tarps")
        self.assertGreater(res["gap_bits"], 0.3)
        ex = explain_comparison(res, [])
        self.assertTrue(ex["simple"] and ex["technical"])

    def test_suggestion_text(self):
        history = [("slate", score_guess("slate", "blush"))]
        an = ENGINE.analyse(history)
        ex = explain_suggestion(an, an.best, ENGINE.normalise_history(history))
        self.assertTrue(any("possible answers" in line or "answers are left" in line for line in ex["simple"]))
        self.assertTrue(any("bits" in line for line in ex["technical"]))

    def test_outcome_groups_add_up(self):
        history = [("slate", score_guess("slate", "blush"))]
        an = ENGINE.analyse(history)
        out = ENGINE.outcome_groups(history, an.best.word, limit=999)
        self.assertEqual(sum(g["count"] for g in out["groups"]), an.n)


if __name__ == "__main__":
    unittest.main()
