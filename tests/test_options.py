"""Tests for the real-guess-vs-filler logic and the likely/unlikely grouping."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
from wordle_coach import familiarity, likelihood
from wordle_coach.engine import MAX_SIM_N, WordleEngine, make_prior, score_guess
from wordle_coach.explain import explain_comparison, explain_options, explain_suggestion
from wordle_coach.words import load_lists
from slowmark import slow

ANSWERS, GUESSES = load_lists()
ENGINE = WordleEngine(ANSWERS, GUESSES)
IGHT = [("light", score_guess("light", "night"))]        # leaves EIGHT FIGHT MIGHT NIGHT RIGHT SIGHT TIGHT WIGHT


class GuessVersusFiller(unittest.TestCase):
    def test_ight_trap_prefers_a_filler(self):
        an = ENGINE.analyse(IGHT)
        self.assertEqual(an.n, 8)
        g, f, exp = an.options["guess"], an.options["filler"], an.options["expected"]
        self.assertTrue(g.is_candidate)
        self.assertFalse(f.is_candidate)
        self.assertLess(exp[f.word], exp[g.word] - 0.4)          # the filler should clearly win (the real guess is now the best of its kind by expected guesses)
        self.assertEqual(an.best.word, f.word)                   # and be the headline recommendation
        self.assertLess(exp[f.word], 3.0)                           # roughly 2.4 with the downloaded lists

    def test_expected_guesses_are_sane(self):
        an = ENGINE.analyse(IGHT)
        for value in an.options["expected"].values():
            self.assertGreaterEqual(value, 1.0)
            self.assertLessEqual(value, 6.0)

    def test_no_simulation_for_large_sets_or_when_disabled(self):
        self.assertIsNone(ENGINE.analyse([]).options["expected"])
        self.assertIsNone(ENGINE.analyse(IGHT, refine=False).options["expected"])
        self.assertGreater(len(ENGINE.analyse([]).candidates), MAX_SIM_N)

    def test_options_best_is_headline_when_not_simulated(self):
        an = ENGINE.analyse([])
        top_is_candidate = an.best.is_candidate
        self.assertEqual(an.best.word, (an.options["guess"] if top_is_candidate else an.options["filler"]).word)

    @slow
    def test_two_words_left_just_guess(self):
        found = False
        for answer in ANSWERS[::25]:
            h = [("slate", score_guess("slate", answer)), ("crony", score_guess("crony", answer))]
            an = ENGINE.analyse(h)
            if an.n == 2:
                found = True
                self.assertEqual(explain_options(an)["pick"], "guess")
                self.assertTrue(an.best.is_candidate)
        self.assertTrue(found)

    def test_single_candidate_has_no_panel(self):
        h = []
        answer = "blush"
        for _ in range(6):
            an = ENGINE.analyse(h)
            if an.n == 1:
                self.assertIsNone(explain_options(an))
                return
            h.append((an.best.word, score_guess(an.best.word, answer)))
        self.fail("never isolated the answer")

    def test_hard_mode_options_are_legal(self):
        an = ENGINE.analyse(IGHT, hard_mode=True)
        for opt in (an.options["guess"], an.options["filler"]):
            self.assertTrue(opt.legal)
            self.assertTrue(opt.word.endswith("ight"))          # Hard Mode forces the green letters

    def test_compare_has_expected_guesses_for_small_sets(self):
        res = ENGINE.compare(IGHT, "night")
        self.assertIn("night", res["expected"])
        self.assertIn(res["best"].word, res["expected"])
        text = explain_comparison(res, ENGINE.normalise_history(IGHT))
        self.assertIn("finishes in about", " ".join(text["simple"]))
        self.assertIn(text["label"], ("ok", "weak"))             # NIGHT is clearly worse than the filler here

    def test_compare_without_simulation_for_large_sets(self):
        self.assertIsNone(ENGINE.compare([], "tarps")["expected"])

    def test_suggestion_text_names_the_strategy(self):
        an = ENGINE.analyse(IGHT)
        text = " ".join(explain_suggestion(an, an.best, ENGINE.normalise_history(IGHT))["simple"])
        self.assertIn("This is a filler", text)
        # the filler splits the eight look-alikes, so far fewer remain once it has been played against NIGHT
        an = ENGINE.analyse(IGHT + [(an.best.word, score_guess(an.best.word, "night"))])
        self.assertIn("night", an.candidates)
        self.assertLessEqual(len(an.candidates), 3)


class Likelihood(unittest.TestCase):
    def test_tiers(self):
        r = likelihood.group_candidates(["eight", "crane", "aahed"], set(ANSWERS), {"crane"})
        self.assertEqual(r["counts"], {"likely": 1, "used": 1, "unlikely": 1})
        self.assertEqual(r["groups"]["likely"][0]["word"], "EIGHT")

    @unittest.skipUnless(familiarity.AVAILABLE, "wordfreq not installed")
    def test_familiarity_bands_and_order(self):
        r = likelihood.group_candidates(["wight", "fight", "eight"], set(ANSWERS), set())
        words = [e["word"] for e in r["groups"]["likely"]]
        self.assertEqual(words[-1], "WIGHT")                       # the least familiar sorts last
        self.assertEqual(r["groups"]["likely"][0]["band"], "common")
        self.assertEqual(familiarity.band(2.9), "less common")
        self.assertEqual(familiarity.band(3.0), "fairly common")
        self.assertEqual(familiarity.band(4.0), "common")

    def test_works_without_wordfreq(self):
        saved = (familiarity._zipf_frequency, familiarity.AVAILABLE)
        familiarity._zipf_frequency, familiarity.AVAILABLE = None, False
        familiarity.zipf.cache_clear()
        try:
            r = likelihood.group_candidates(["fight", "eight"], set(ANSWERS), set())
            self.assertFalse(r["familiarity_available"])
            self.assertEqual([e["word"] for e in r["groups"]["likely"]], ["EIGHT", "FIGHT"])   # alphabetical
            self.assertIsNone(r["groups"]["likely"][0]["band"])
        finally:
            familiarity._zipf_frequency, familiarity.AVAILABLE = saved
            familiarity.zipf.cache_clear()

    def test_limit(self):
        r = likelihood.group_candidates(ANSWERS[:50], set(ANSWERS), set(), limit=10)
        self.assertEqual(r["counts"]["likely"], 50)
        self.assertEqual(len(r["groups"]["likely"]), 10)


if __name__ == "__main__":
    unittest.main()


class LongShotIsAFiller(unittest.TestCase):
    """A possible answer with under a 1 in 1,000 chance (a word the NYT used recently) is a filler in the panel."""

    def _position(self):
        # 18 words left; CHAIR is clearly the most informative of the possible answers
        h = [("salet", 3), ("pound", 0)]
        an = ENGINE.analyse(h, top=40, refine=False)
        word = max((s for s in an.top if s.is_candidate), key=lambda s: s.entropy).word
        self.assertEqual(word, "chair")
        return h, word

    def test_long_shot_is_not_the_real_guess(self):
        h, w = self._position()
        prior = make_prior([w], 0.5, answers=ANSWERS, by_word={w: 1e-6})
        for real_only, refine in ((False, False), (False, True), (True, True)):
            an = ENGINE.analyse(h, prior=prior, real_only=real_only, refine=refine)
            g, f = an.options["guess"], an.options["filler"]
            if not real_only:
                self.assertNotEqual(g.word, w)
                self.assertGreaterEqual(g.p_win, 0.001)
            if g and f:
                self.assertNotEqual(g.word, f.word)         # never the same word as both the real guess and the filler

    def test_without_a_prior_nothing_changes(self):
        h, w = self._position()
        an = ENGINE.analyse(h)
        self.assertGreaterEqual(an.options["guess"].p_win, 0.001)


class NearCertainAnswer(unittest.TestCase):
    """When one word is over 99% likely: say why the others don't matter, and don't compare with a filler (the card is hidden)."""

    def _analysis(self):
        h = [("salet", 3), ("pound", 0)]
        an = ENGINE.analyse(h, top=40, refine=False)
        cands = list(an.candidates)
        target = cands[0]
        prior = make_prior(cands[1:], 1e-6, answers=ANSWERS)          # the others still fit, but are far less likely
        return h, ENGINE.analyse(h, prior=prior), target

    def test_says_why_the_others_are_unlikely(self):
        h, an, target = self._analysis()
        self.assertGreaterEqual(an.best.p_win, 0.99)
        text = explain_suggestion(an, an.best, ENGINE.normalise_history(h))["simple"]
        self.assertIn("almost certainly the answer (over 99%)", text[0])
        self.assertIn("under a 1% chance", text[0])
        self.assertFalse(any("Only " in line and "answers are left" in line for line in text))

    def test_no_filler_comparison_when_the_card_is_hidden(self):
        h, an, target = self._analysis()
        text = explain_suggestion(an, an.best, ENGINE.normalise_history(h))["simple"]
        self.assertFalse(any("A filler such as" in line for line in text))


class FewAnswersLeftMentionsFillers(unittest.TestCase):
    """With only a few answers left the table still lists fillers; the 'answers left' line says so (so they aren't read as answers)."""

    def test_line_explains_the_fillers_in_the_table(self):
        h = [("salet", 3), ("pound", 0), ("crack", 15)]
        an = ENGINE.analyse(h)
        self.assertLessEqual(an.n, 8)
        self.assertTrue(any(not s.is_candidate for s in an.top[:10]))
        text = explain_suggestion(an, an.best, ENGINE.normalise_history(h))["simple"]
        line = next(l for l in text if "answers are left" in l or "Only " in l)
        self.assertIn("also lists words that can't be the answer", line)

    def test_no_mention_when_the_table_has_no_fillers(self):
        h = [("salet", 3), ("pound", 0), ("crack", 15)]
        an = ENGINE.analyse(h, real_only=True)
        if any(not s.is_candidate for s in an.top[:10]):
            self.skipTest("table still has fillers")
        text = explain_suggestion(an, an.best, ENGINE.normalise_history(h))["simple"]
        self.assertFalse(any("also lists words that can't be the answer" in l for l in text))
