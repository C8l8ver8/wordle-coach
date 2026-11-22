"""Tests that check the solver's numbers against independent, deliberately simple calculations.

Each one exists because a plausible bug would otherwise slip through: wrong entropy, a Hard Mode rule that ignores
repeated letters, a wrong cache key in the simulation, a slow wide-pool search, and so on.
"""
import math
import random
import sys
import time
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
from wordle_coach.engine import (ALL_GREEN, TIE_MARGIN, WordleEngine, make_prior, _pattern_matrix_by_answer, hard_mode_violation,
                                 parse_pattern, pattern_matrix, score_guess)
from wordle_coach.explain import explain_comparison, explain_suggestion
from wordle_coach import familiarity
from wordle_coach.words import load_lists
from slowmark import slow

ANSWERS, GUESSES = load_lists()
ENGINE = WordleEngine(ANSWERS, GUESSES)
AFTER_SLATE = [("slate", score_guess("slate", ANSWERS[500]))]


def pick_answer(n_min, n_max, first="slate", hard=False):
    """Deterministically find an answer whose position after `first` has between n_min and n_max candidates."""
    for answer in ANSWERS[::7]:
        h = [(first, score_guess(first, answer))]
        n = len(ENGINE.analyse(h, refine=False).candidates)
        if n_min <= n <= n_max:
            return answer, h
    raise AssertionError("no suitable position found")


class NumbersMatchBruteForce(unittest.TestCase):
    def test_entropy_expected_remaining_and_worst_case(self):
        _, history = pick_answer(8, 40)
        cands = ENGINE.analyse(history, refine=False).candidates
        n = len(cands)
        rnd = random.Random(2)
        words = rnd.sample(ENGINE.guesses, 25) + cands[:3]
        for w in words:
            counts = Counter(score_guess(w, c) for c in cands)
            entropy = -sum(v / n * math.log2(v / n) for v in counts.values())
            mine = ENGINE.compare(history, w)["mine"]
            self.assertAlmostEqual(mine.entropy, entropy, places=9, msg=w)
            self.assertAlmostEqual(mine.expected_remaining, sum(v * v for v in counts.values()) / n, places=9, msg=w)
            self.assertEqual(mine.worst_case, max(counts.values()), w)
            self.assertEqual(mine.is_candidate, w in cands, w)
            self.assertAlmostEqual(mine.p_win, (1 / n) if w in cands else 0.0, places=9)

    def test_candidate_filtering_matches_reference(self):
        answer, history = pick_answer(8, 40)
        history = history + [("crony", score_guess("crony", answer))]
        expected = [a for a in ANSWERS if all(score_guess(w, a) == c for w, c in history)]
        self.assertEqual(ENGINE.analyse(history, refine=False).candidates, expected)

    def test_both_pattern_matrix_orientations_agree(self):
        rnd = random.Random(4)
        few = rnd.sample(ENGINE.guesses, 40) + ["geese", "eerie", "llama", "allay", "robot", "floor", "speed", "abide"]
        a = pattern_matrix(ENGINE.guesses[:600], few)          # few answers -> uses the by-answer routine
        b = _pattern_matrix_by_answer(ENGINE.guesses[:600], few)
        c = pattern_matrix(few, ENGINE.guesses[:600])          # the other way round, many answers
        self.assertTrue((a == b).all())
        for gi in rnd.sample(range(600), 60):
            for ai in range(len(few)):
                self.assertEqual(int(a[gi, ai]), score_guess(ENGINE.guesses[gi], few[ai]))
        for gi in range(len(few)):
            for ai in rnd.sample(range(600), 60):
                self.assertEqual(int(c[gi, ai]), score_guess(few[gi], ENGINE.guesses[ai]))


class HardModeRepeatedLetters(unittest.TestCase):
    # GEESE against ELDER: two Es are in the answer, so Hard Mode must make you reuse BOTH of them.
    HISTORY = [("geese", score_guess("geese", "elder"))]

    def test_needs_two_es(self):
        norm = ENGINE.normalise_history(self.HISTORY)
        self.assertIsNotNone(hard_mode_violation(norm, "crane"))     # only one E
        self.assertIsNone(hard_mode_violation(norm, "eerie"))
        self.assertIsNone(hard_mode_violation(norm, "elder"))

    def test_analyse_and_compare_agree_with_the_rule(self):
        norm = ENGINE.normalise_history(self.HISTORY)
        an = ENGINE.analyse(self.HISTORY, hard_mode=True, top=50)
        for s in an.top:
            self.assertGreaterEqual(s.word.count("e"), 2, s.word)
            self.assertIsNone(hard_mode_violation(norm, s.word))
        res = ENGINE.compare(self.HISTORY, "crane", hard_mode=True)
        self.assertFalse(res["mine"].legal)
        self.assertEqual(res["mine"].rank, 0)
        self.assertIsNone(res["expected"])
        text = explain_comparison(res, norm)
        self.assertIn("Not a legal guess in Hard Mode", text["verdict"])
        self.assertEqual(text["label"], "weak")

    def test_legal_count_matches_rule_exactly(self):
        norm = ENGINE.normalise_history(self.HISTORY)
        legal = sum(hard_mode_violation(norm, w) is None for w in ENGINE.guesses)
        self.assertEqual(ENGINE.analyse(self.HISTORY, hard_mode=True).legal_count, legal)


class SimulationIsConsistent(unittest.TestCase):
    @staticmethod
    def brute_expected(history, first, hard):
        """The same simulation written the slow, obvious way (no cache)."""
        cands = ENGINE.analyse(history, hard_mode=hard, refine=False).candidates
        total = 0
        for answer in cands:
            h, word, steps = list(history), first, 0
            while True:
                steps += 1
                code = score_guess(word, answer)
                if code == ALL_GREEN:
                    break
                h.append((word, code))
                nxt = ENGINE.analyse(h, hard_mode=hard, refine=False)
                word = nxt.candidates[0] if nxt.n <= 2 else nxt.best.word
            total += steps
        return total / len(cands)

    def check(self, history, hard):
        an = ENGINE.analyse(history, hard_mode=hard)
        exp = an.options["expected"]
        self.assertIsNotNone(exp)
        for word, value in exp.items():
            self.assertAlmostEqual(value, self.brute_expected(history, word, hard), places=9, msg=f"{word} hard={hard}")

    def test_matches_uncached_simulation_normal_and_hard(self):
        ight = [("light", score_guess("light", "night"))]
        _, mid = pick_answer(10, 30)
        for history in (ight, mid):
            for hard in (False, True):
                self.check(history, hard)

    def test_ties_go_to_the_real_guess_and_headline_matches_panel(self):
        history = [("slate", parse_pattern("-y--y")), ("renew", parse_pattern("-g-g-"))]
        an = ENGINE.analyse(history)
        self.assertEqual(sorted(an.candidates), ["bevel", "bezel", "level"])
        self.assertTrue(an.best.is_candidate)
        exp = an.options["expected"]
        self.assertLess(exp[an.options["guess"].word], exp[an.options["filler"].word])
        self.assertEqual(an.best.word, an.options["guess"].word)


class WideAndFallbackPools(unittest.TestCase):
    def test_pool_all_is_a_superset_and_is_quick(self):
        history = [("salet", parse_pattern("-----")), ("crony", parse_pattern("-----"))]
        narrow = ENGINE.analyse(history, pool="answers")
        started = time.time()
        wide = ENGINE.analyse(history, pool="all")
        elapsed = time.time() - started
        self.assertTrue(set(narrow.candidates) <= set(wide.candidates))
        self.assertGreater(wide.n, narrow.n)
        self.assertEqual(wide.pool, "all")
        self.assertIsNone(wide.options["expected"])          # the simulation is skipped in this mode
        self.assertLess(elapsed, 20, "wide-pool analysis became slow again (it was 30-60 s before)")

    def test_answer_list_miss_falls_back_with_a_note(self):
        an = ENGINE.analyse([("aahed", parse_pattern("ggggg"))])
        self.assertEqual((an.pool, an.candidates), ("all", ["aahed"]))
        self.assertIn("widened", an.note)


class TextQuality(unittest.TestCase):
    def test_comparing_the_coachs_own_pick_does_not_compare_it_with_itself(self):
        pick = ENGINE.analyse([]).best.word
        res = ENGINE.compare([], pick)
        text = explain_comparison(res, [])
        joined = " ".join(text["simple"] + text["technical"])
        self.assertEqual(text["verdict"], "That is the coach's pick")
        self.assertNotIn("versus", joined)
        self.assertEqual(sum(l.startswith(pick.upper() + ":") for l in text["technical"]), 1)

    def test_no_negative_zero_in_text(self):
        for history in ([], [("light", score_guess("light", "night"))]):
            an = ENGINE.analyse(history)
            text = " ".join(explain_suggestion(an, an.best, ENGINE.normalise_history(history))["technical"])
            self.assertNotIn("-0.00", text)
            self.assertTrue(all(s.entropy >= 0 and math.copysign(1, s.entropy) > 0 for s in an.top))

    @slow
    def test_single_word_claim_is_only_made_when_true(self):
        for answer in ANSWERS[::60]:
            h = [("slate", score_guess("slate", answer))]
            an = ENGINE.analyse(h)
            if an.n > 1:
                lines = " ".join(explain_suggestion(an, an.best, ENGINE.normalise_history(h))["simple"])
                if "a single word" in lines:
                    self.assertEqual(an.best.worst_case, 1)

    def test_no_simulation_text_when_one_word_left(self):
        h = []
        for _ in range(6):
            an = ENGINE.analyse(h)
            if an.n == 1:
                self.assertIsNone(an.options["expected"])
                return
            h.append((an.best.word, score_guess(an.best.word, ANSWERS[123])))
        self.fail("never isolated the answer")

    def test_top_zero_is_safe(self):
        self.assertEqual(len(ENGINE.analyse([], top=0).top), 1)


class UsedBeforeWeighting(unittest.TestCase):
    """Answers the NYT has used before count for less (but are not ruled out)."""
    W = 0.1

    @classmethod
    def setUpClass(cls):
        cls.history = pick_answer(10, 40)[1]
        cls.cands = ENGINE.analyse(cls.history, refine=False).candidates
        cls.used = frozenset(cls.cands[::3])                        # every third candidate counts as used before
        cls.prior = make_prior(cls.used, cls.W)

    def weight(self, w):
        return self.W if w in self.used else 1.0

    def test_numbers_match_a_brute_force_calculation(self):
        cands, total = self.cands, sum(self.weight(c) for c in self.cands)
        words = random.Random(5).sample(ENGINE.guesses, 20) + cands[:4]
        an = ENGINE.analyse(self.history, refine=False, prior=self.prior)
        self.assertTrue(an.weighted)
        for w in words:
            mass, size = Counter(), Counter()
            for c in cands:
                code = score_guess(w, c)
                mass[code] += self.weight(c)
                size[code] += 1
            entropy = -sum(m / total * math.log2(m / total) for m in mass.values())
            expected = sum(mass[k] / total * size[k] for k in mass)
            mine = ENGINE.compare(self.history, w, prior=self.prior)["mine"]
            self.assertAlmostEqual(mine.entropy, entropy, places=9, msg=w)
            self.assertAlmostEqual(mine.expected_remaining, expected, places=9, msg=w)
            self.assertEqual(mine.worst_case, max(size.values()), w)
            want_p = self.weight(w) / total if w in cands else 0.0
            self.assertAlmostEqual(mine.p_win, want_p, places=9, msg=w)
        self.assertEqual(an.n, len(cands))                       # nothing was removed

    def test_bits_remaining_is_the_weighted_entropy(self):
        total = sum(self.weight(c) for c in self.cands)
        want = -sum(self.weight(c) / total * math.log2(self.weight(c) / total) for c in self.cands)
        an = ENGINE.analyse(self.history, refine=False, prior=self.prior)
        self.assertAlmostEqual(an.bits_remaining, want, places=9)
        self.assertLess(an.bits_remaining, math.log2(len(self.cands)))

    def test_no_op_priors_change_nothing(self):
        base = ENGINE.analyse(self.history, refine=False)
        self.assertIsNone(make_prior(self.used, 1.0))
        self.assertIsNone(make_prior(set(), 0.1))
        everything = make_prior(self.cands, self.W)                  # every candidate used: all equal -> unweighted
        same = ENGINE.analyse(self.history, refine=False, prior=everything)
        self.assertFalse(same.weighted)
        self.assertEqual([(s.word, round(s.score, 9)) for s in base.top], [(s.word, round(s.score, 9)) for s in same.top])

    def test_simulation_is_weighted_and_matches_the_slow_version(self):
        norm = ENGINE.normalise_history(self.history)
        an = ENGINE.analyse(self.history, prior=self.prior)
        exp = an.options["expected"]
        self.assertIsNotNone(exp)

        def slow(first):
            cands = ENGINE.analyse(norm, refine=False).candidates
            num = den = 0.0
            for answer in cands:
                h, word, steps = list(norm), first, 0
                while True:
                    steps += 1
                    code = score_guess(word, answer)
                    if code == ALL_GREEN:
                        break
                    h.append((word, code))
                    nxt = ENGINE.analyse(h, refine=False, prior=self.prior)
                    word = max(nxt.candidates, key=self.weight) if nxt.n <= 2 else nxt.best.word
                num += steps * self.weight(answer)
                den += self.weight(answer)
            return num / den
        for word, value in exp.items():
            self.assertAlmostEqual(value, slow(word), places=9, msg=word)

    def test_a_used_word_is_less_likely_to_be_recommended_as_a_win(self):
        used_one = self.cands[0]
        fresh_one = next(c for c in self.cands if c not in self.used)
        prior = make_prior({used_one}, 0.01)
        pw = {s.word: s.p_win for s in ENGINE.analyse(self.history, refine=False, prior=prior, top=3000).top}
        self.assertLess(pw[used_one], pw[fresh_one] / 50)


class WeightedWording(unittest.TestCase):
    @staticmethod
    def two_word_position():
        for answer in ANSWERS[::5]:
            h = [("slate", score_guess("slate", answer))]
            for _ in range(3):
                an = ENGINE.analyse(h, refine=False)
                if an.n == 2:
                    return h, an.candidates
                if an.n < 2:
                    break
                h = h + [(an.best.word, score_guess(an.best.word, answer))]
        raise AssertionError("no two-word position found")

    def test_compare_uses_the_same_weights_as_the_headline(self):
        history = pick_answer(10, 40)[1]
        cands = ENGINE.analyse(history, refine=False).candidates
        prior = make_prior(cands[::2], 0.05)
        want = ENGINE.analyse(history, prior=prior).best.word
        got = ENGINE.compare(history, cands[1], prior=prior)
        self.assertEqual(got["best"].word, want)
        self.assertTrue(got["weighted"])

    def test_one_in_n_wording_follows_the_weighted_chance(self):
        history = pick_answer(10, 40)[1]
        cands = ENGINE.analyse(history, refine=False).candidates
        prior = make_prior(cands[1:], 0.05)                    # all but one candidate used before: that one is much likelier
        an = ENGINE.analyse(history, prior=prior, real_only=True)
        best = an.best
        self.assertTrue(best.is_candidate)
        text = " ".join(explain_suggestion(an, best, ENGINE.normalise_history(history))["simple"])
        shown = f"1 in {round(1 / best.p_win)}" if best.p_win < 0.5 else f"{best.p_win:.0%}"
        self.assertIn(shown, text)
        self.assertNotIn(f"1 in {an.n} ", text)

    def test_two_words_left_names_the_likelier_one(self):
        from wordle_coach.explain import explain_options
        history, (a, b) = self.two_word_position()
        prior = make_prior({a}, 0.1)                       # a used before, b fresh
        an = ENGINE.analyse(history, prior=prior)
        panel = explain_options(an)
        self.assertIn(b.upper(), panel["verdict"])
        text = " ".join(panel["lines"])
        self.assertNotIn("half the time", text)
        self.assertRegex(text, r"about 9\d%")
        headline = " ".join(explain_suggestion(an, an.best, ENGINE.normalise_history(history))["simple"])
        self.assertNotIn("1 in 1 ", headline)
        # unweighted keeps the old wording
        plain = explain_options(ENGINE.analyse(history))
        self.assertIn("half the time", " ".join(plain["lines"]))

    def test_footnote_matches_the_maths(self):
        from wordle_coach.explain import explain_options
        history = pick_answer(10, 40)[1]
        cands = ENGINE.analyse(history, refine=False).candidates
        weighted = explain_options(ENGINE.analyse(history, prior=make_prior(cands[::2], 0.1)))
        plain = explain_options(ENGINE.analyse(history))
        self.assertIn("how likely it is", " ".join(weighted["lines"]))
        self.assertNotIn("equally likely", " ".join(weighted["lines"]))
        self.assertIn("equally likely", " ".join(plain["lines"]))

    def test_compare_explains_a_used_word_gap(self):
        history, (a, b) = self.two_word_position()
        prior = make_prior({a}, 0.1)
        res = ENGINE.compare(history, a, prior=prior)
        self.assertEqual(res["best"].word, b)
        text = explain_comparison(res, ENGINE.normalise_history(history))
        joined = " ".join(text["simple"])
        self.assertIn("less likely to be the answer", joined)
        self.assertNotIn("One reason", joined)
        self.assertNotIn("a lot of possibilities", text["verdict"])

    @slow
    def test_a_filler_must_beat_the_real_guess_by_the_tie_margin(self):
        checked = 0
        for answer in ANSWERS[::37]:
            h = [("slate", score_guess("slate", answer))]
            an = ENGINE.analyse(h)
            exp = an.options.get("expected")
            if not exp:
                continue
            g, f = an.options["guess"], an.options["filler"]
            checked += 1
            if an.best.word == f.word:
                self.assertGreater(exp[g.word] - exp[f.word], TIE_MARGIN)
            else:
                self.assertLessEqual(exp[g.word] - exp[f.word], TIE_MARGIN + 1e-9)
        self.assertGreater(checked, 5)


class RealGuessesOnly(unittest.TestCase):
    def test_opening_headline_and_top_list_are_all_possible_answers(self):
        an = ENGINE.analyse([], top=10, real_only=True)
        self.assertTrue(all(s.is_candidate for s in an.top))
        self.assertEqual(an.best.word, an.options["guess"].word)        # same as the best real guess in the panel
        self.assertIsNotNone(an.options["filler"])                       # the panel still shows the filler
        self.assertFalse(ENGINE.analyse([], top=10).best.is_candidate)   # ...whereas the default opening pick is a filler

    def test_panel_follows_the_headline(self):
        from wordle_coach.explain import explain_options
        an = ENGINE.analyse([], real_only=True)
        self.assertGreater(an.options["filler"].score, an.options["guess"].score)      # the filler is the better word here...
        panel = explain_options(an, real_only=True)                                    # ...but the setting makes the pick the real guess
        self.assertEqual(panel["pick"], "guess")
        self.assertIn(an.best.word.upper(), panel["verdict"])

    def test_ordering_is_kept_and_hard_mode_still_applies(self):
        history = [("geese", score_guess("geese", "elder"))]
        an = ENGINE.analyse(history, hard_mode=True, real_only=True, top=20)
        # (when few words are left the list is ordered by expected guesses, not by score, so only the contents are checked)
        self.assertTrue(all(s.is_candidate and s.word.count("e") >= 2 for s in an.top))
        self.assertTrue(all(s.legal for s in an.top))
        self.assertEqual(an.best.word, an.top[0].word)

    def test_normal_results_are_unchanged_when_off(self):
        a, b = ENGINE.analyse(AFTER_SLATE), ENGINE.analyse(AFTER_SLATE, real_only=False)
        self.assertEqual([s.word for s in a.top], [s.word for s in b.top])




MOXIE_GAME = [("salet", "---y-"), ("drone", "--y-g"), ("coupe", "-g--g")]


class NewWordsTier(unittest.TestCase):
    """Words on no NYT list (MOXIE was one) are possible answers too, but each is counted as far less likely."""

    @classmethod
    def setUpClass(cls):
        cls.other = ENGINE.new_word_weight(frozenset())
        cls.prior = make_prior(set(), 1.0, None, cls.other)

    def test_prior_rules(self):
        self.assertIsNone(make_prior(set(), 1.0, None, 0.0))          # nothing to weigh
        self.assertIsNotNone(make_prior(set(), 1.0, None, 0.01))      # new words alone are enough
        self.assertGreater(self.other, 0)
        self.assertLess(self.other, 1.0)                                # (with no used-word list every old-list word counts as fresh)

    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_junk_strings_weigh_less_than_real_words(self):
        self.assertLess(self.prior.of_other("mobie") * 10, self.prior.of_other("moxie"))     # ten times or more
        self.assertLess(self.prior.of_other("moxie"), self.other)                            # and any new word below a fresh one

    def test_moxie_is_found_once_the_colours_narrow_it_down(self):
        with_new = ENGINE.analyse(MOXIE_GAME, hard_mode=True, prior=self.prior)
        without = ENGINE.analyse(MOXIE_GAME, hard_mode=True)
        self.assertIn("moxie", with_new.candidates)
        self.assertIn("moxie", without.candidates)                    # MOXIE is now a known real answer (it is in data/bot_solutions.txt)
        self.assertEqual(with_new.n_known, len(without.candidates))
        self.assertEqual(with_new.candidates[:with_new.n_known], without.candidates)

    def test_new_words_wait_until_the_list_is_short(self):
        blank = ENGINE.analyse([], prior=self.prior)                  # thousands of listed words: new words would add nothing
        self.assertEqual((blank.n, blank.n_known), (len(ENGINE.answers),) * 2)
        after_one = ENGINE.analyse(MOXIE_GAME[:1], prior=self.prior)    # a few hundred listed words fit: new words join in
        self.assertLessEqual(after_one.n_known, 250)
        self.assertGreater(after_one.n, after_one.n_known)

    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_the_real_word_beats_the_alphabetical_junk(self):
        an = ENGINE.analyse(MOXIE_GAME + [("movie", "gg-gg")], hard_mode=True, prior=self.prior)
        self.assertEqual(an.best.word, "moxie")
        self.assertIn("mobie", an.candidates)                           # still a candidate, just not a likely one

    def test_new_word_list_matches_brute_force(self):
        hist = ENGINE.normalise_history(MOXIE_GAME)
        brute = [w for w in ENGINE.guesses if w not in ENGINE.answer_index and all(score_guess(h, w) == c for h, c in hist)]
        self.assertEqual(ENGINE._new_word_fits(hist), brute)
        self.assertTrue(np.array_equal(ENGINE._patterns_vs(brute[:20]), pattern_matrix(ENGINE.guesses, brute[:20])))

    def test_weights_run_through_the_sums(self):
        an = ENGINE.analyse(MOXIE_GAME, prior=self.prior, refine=False)
        comp = ENGINE._compute(ENGINE.normalise_history(MOXIE_GAME), "answers", self.prior)
        self.assertEqual(len(comp.wvec), an.n)
        gi = ENGINE.guess_index["voice"]
        mass = {}
        for code, w in zip(comp.sub[gi], comp.wvec):
            mass[code] = mass.get(code, 0.0) + w
        p = np.array(list(mass.values())) / comp.wvec.sum()
        self.assertAlmostEqual(comp.entropy[gi], float(-(p * np.log2(p)).sum()), places=9)

    def test_repeat_analysis_is_stable_with_the_shared_simulation_memory(self):
        first = ENGINE.analyse(MOXIE_GAME[:2], hard_mode=True, prior=self.prior)
        second = ENGINE.analyse(MOXIE_GAME[:2], hard_mode=True, prior=self.prior)
        self.assertEqual([s.word for s in first.top], [s.word for s in second.top])
        self.assertEqual(first.options["expected"], second.options["expected"])


class PastAnswersJoinTheList(unittest.TestCase):
    def test_past_answers_outside_the_original_list_become_answers(self):
        import json, tempfile
        d = Path(tempfile.mkdtemp())
        (d / "answers.txt").write_text("cigar\nrebut\n")
        (d / "guesses.txt").write_text("cigar\nrebut\nmoxie\nzzzzz\n")
        (d / "nyt_past_answers.json").write_text(json.dumps({"2026-01-01": "cigar", "2026-01-02": "moxie"}))
        answers, guesses = load_lists(d)
        self.assertEqual(answers, ["cigar", "moxie", "rebut"])
        self.assertEqual(load_lists(d, exclude_used=True)[0], ["rebut"])        # rule-out mode drops every used word
        self.assertEqual(load_lists(d, include_past=False)[0], ["cigar", "rebut"])
        self.assertIn("moxie", guesses)


class UsedByAge(unittest.TestCase):
    """The official bot counts a used answer by how long ago it was used: ~nothing at first, fresh again by ~4.4 years."""

    def test_age_ramp(self):
        from wordle_coach.engine import age_weight, USED_AGE_FLOOR
        self.assertEqual(age_weight(0.5), USED_AGE_FLOOR)
        self.assertEqual(age_weight(5.0), 1.0)
        self.assertAlmostEqual(age_weight(2.88), 0.5, places=2)
        self.assertTrue(age_weight(2.2) < age_weight(3.1) < age_weight(3.9))

    def test_each_used_word_has_its_own_weight(self):
        prior = make_prior({"aaaaa", "bbbbb", "ccccc"}, 0.1, None, 0.0, {"aaaaa": 0.02, "bbbbb": 1.0, "ccccc": 0.5})
        self.assertEqual([prior.of(w) for w in ("aaaaa", "bbbbb", "ccccc", "ddddd")], [0.02, 1.0, 0.5, 1.0])
        self.assertIsNone(make_prior({"aaaaa"}, 1.0, None, 0.0, {"aaaaa": 1.0}))          # all-fresh weights: no effect
        hash(prior)                                                                           # still usable as a cache key

    def test_old_answers_are_not_discounted_but_recent_ones_are(self):
        from datetime import date
        import json, tempfile
        from unittest import mock
        import app as webapp
        d = Path(tempfile.mkdtemp())
        (d / "nyt_past_answers.json").write_text(json.dumps({"2021-10-30": "gouge", "2024-05-09": "jerky", "2026-03-07": "vogue"}))
        with mock.patch("app.used_dates", lambda: __import__("wordle_coach.words", fromlist=["x"]).used_dates(d)):
            w = webapp._age_weights(date(2026, 11, 13))
        self.assertEqual(w["gouge"], 1.0)
        self.assertTrue(0.3 < w["jerky"] < 0.5)
        self.assertLessEqual(w["vogue"], 0.011)


class ForeignWords(unittest.TestCase):
    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_french_words_count_for_less_than_english_ones(self):
        prior = make_prior(set(), 1.0, None, 1.0)
        self.assertGreater(familiarity.foreign_margin("comme"), 1.5)
        self.assertLess(familiarity.foreign_margin("moxie"), 1.5)
        self.assertLess(familiarity.foreign_margin("bocce"), 1.5)
        self.assertLess(prior.of_other("homme"), prior.of_other("moxie"))


class AnswerLike(unittest.TestCase):
    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_rates_cover_only_unlisted_words_and_are_positive(self):
        from wordle_coach import answerlike
        rates = answerlike.unlisted_rates(ANSWERS, GUESSES)
        self.assertTrue(rates)
        self.assertFalse(set(rates) & set(ANSWERS))
        self.assertTrue(all(r > 0 for r in rates.values()))
        self.assertAlmostEqual(sum(rates.values()) / len(rates), 1.0, places=6)

    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_the_engine_multiplier_is_gentle(self):
        mult = ENGINE.new_word_rates()
        self.assertTrue(all(0.5 <= m <= 2.0 for m in mult.values()))
        prior = make_prior(set(), 1.0, None, 1.0, None, mult)
        word = next(iter(mult))
        self.assertAlmostEqual(prior.of_other(word), mult[word] * make_prior(set(), 1.0, None, 1.0).of_other(word))


class SolveOdds(unittest.TestCase):
    def test_odds_are_cumulative_and_the_win_chance_matches(self):
        history = [("salet", score_guess("salet", ANSWERS[500]))]
        an = ENGINE.analyse(history)
        while an.n > 40:                                       # narrow it down to a small position
            history.append((an.best.word, score_guess(an.best.word, ANSWERS[500])))
            an = ENGINE.analyse(history)
        word = an.best.word
        odds = ENGINE.solve_odds(history, word)
        self.assertEqual(odds["turn"], len(history) + 1)
        vals = [odds["by"][t] for t in sorted(odds["by"])]
        self.assertEqual(vals, sorted(vals))                   # cumulative
        self.assertLessEqual(vals[-1], 1.0 + 1e-9)
        self.assertAlmostEqual(vals[-1] + odds["lost"], 1.0, places=6)
        self.assertAlmostEqual(odds["by"][odds["turn"]], an.best.p_win if an.best.is_candidate else 0.0, places=6)

    def test_no_odds_when_too_many_words_are_left(self):
        self.assertIsNone(ENGINE.solve_odds([], "salet"))


class ListedWordsPreferred(unittest.TestCase):
    def test_a_new_word_only_wins_if_it_is_clearly_better_than_every_listed_one(self):
        import wordle_coach.engine as eng_mod
        prior = make_prior(set(), 1.0, None, ENGINE.new_word_weight(frozenset()))
        for history in (MOXIE_GAME[:1], MOXIE_GAME[:2]):
            an = ENGINE.analyse(history, hard_mode=True, prior=prior, top=50)
            best = an.best
            if best.word in ENGINE._answer_set or not best.is_candidate:
                continue
            for g in an.top:
                if g.is_candidate and g.legal and g.word in ENGINE._answer_set:
                    self.assertLess(g.score, best.score - eng_mod.LISTED_MARGIN + 1e-9, (history, best.word, g.word))

    def test_a_huge_margin_always_picks_a_listed_candidate_when_one_exists(self):
        import wordle_coach.engine as eng_mod
        prior = make_prior(set(), 1.0, None, ENGINE.new_word_weight(frozenset()))
        old = eng_mod.LISTED_MARGIN
        eng_mod.LISTED_MARGIN = 100.0
        try:
            an = ENGINE.analyse(MOXIE_GAME[:2], hard_mode=True, prior=prior)
        finally:
            eng_mod.LISTED_MARGIN = old
        self.assertIn(an.best.word, ENGINE._answer_set)


class ReviewFixes(unittest.TestCase):
    def test_no_odds_once_all_six_guesses_are_used(self):
        h = [("salet", ENGINE.normalise_history([("salet", 0)])[0][1])] * 6
        self.assertIsNone(ENGINE.solve_odds(h, "crane"))

    def test_the_panels_real_guess_matches_the_headline_when_a_listed_word_is_preferred(self):
        from wordle_coach.engine import score_guess
        h = [("salet", score_guess("salet", "drove"))]
        prior = make_prior(set(), 0.01)
        an = ENGINE.analyse(h, refine=False, prior=prior, top=5)
        if an.best.is_candidate and an.options["guess"]:
            self.assertEqual(an.options["guess"].word, an.best.word)

    def test_outcome_groups_report_how_many_words_they_cover(self):
        out = ENGINE.outcome_groups([], "salet", limit=999)
        self.assertEqual(out["total"], len(ENGINE.answers))

    def test_comparison_gives_the_right_reason_for_a_new_word(self):
        mine = ENGINE.word_stats([], "crane")
        best = ENGINE.word_stats([], "salet")
        mine_low = mine.__class__(**{**mine.__dict__, "p_win": 0.001, "is_candidate": True})
        best_hi = best.__class__(**{**best.__dict__, "p_win": 0.5, "is_candidate": True})
        result = {"mine": mine_low, "best": best_hi, "n": 100, "gap_bits": 0.1, "violation": None,
                  "candidates": [], "expected": None, "weighted": True, "mine_status": "new", "n_legal": 12000}
        text = " ".join(explain_comparison(result, [])["simple"])
        self.assertIn("not on any NYT list", text)
        self.assertNotIn("has used", text)


class LongShotWording(unittest.TestCase):
    def test_a_new_word_with_a_tiny_chance_is_described_as_a_filler(self):
        from wordle_coach.explain import _chance, is_long_shot
        self.assertEqual(_chance(1 / 116361, 534), "under 1 in 1,000")
        self.assertEqual(_chance(0.02, 100), "about 1 in 50")
        s = ENGINE.word_stats([], "salet")
        tiny = s.__class__(**{**s.__dict__, "is_candidate": True, "p_win": 5e-6})
        likely = s.__class__(**{**s.__dict__, "is_candidate": True, "p_win": 0.02})
        self.assertTrue(is_long_shot(tiny))
        self.assertFalse(is_long_shot(likely))


class TradeoffText(unittest.TestCase):
    def test_options_panel_ends_with_a_neutral_choice_summary(self):
        from wordle_coach.explain import explain_options
        an = ENGINE.analyse([("salet", score_guess("salet", "tight"))], hard_mode=True, refine=True)
        out = explain_options(an)
        last = out["lines"][-1]
        self.assertTrue(last.startswith("Your choice:"))
        self.assertIn("Both are reasonable", last)
        self.assertNotIn("has about", last)

    def test_no_choice_summary_with_two_words_left(self):
        from wordle_coach.explain import explain_options
        an = ENGINE.analyse([(w, score_guess(w, "cigar")) for w in ("slate", "radon", "briar")], hard_mode=True, refine=True)
        self.assertEqual(an.n, 2)
        out = explain_options(an)
        if out:
            self.assertFalse(out["lines"][-1].startswith("Your choice:"))


class RankedByExpectedGuesses(unittest.TestCase):
    """With few words left the top list is ordered by how many guesses each word needs to finish (as the WordleBot does)."""

    PEART_MAROR = [("peart", "bgybb"), ("maror", "bgybb")]

    def position(self):
        # the nine listed words that fit PEART then MAROR in one real game (RANDY, RAINY, RANGY, RALLY, RANCH, ...)
        hist = [("peart", score_guess("peart", "randy")), ("maror", score_guess("maror", "randy"))]
        return ENGINE.analyse(hist, hard_mode=True, top=8), hist

    def test_the_top_list_follows_expected_guesses(self):
        an, hist = self.position()
        self.assertEqual(an.n, 9)
        memo = ENGINE._sim_memo(True, "answers", None)
        need = [round(ENGINE._expected_guesses(ENGINE.normalise_history(hist), s.word, True, "answers", memo) -
                      (TIE_MARGIN if s.is_candidate else 0.0), 2) for s in an.top]
        self.assertEqual(need, sorted(need))
        self.assertEqual(an.best.word, an.top[0].word)

    def test_real_candidates_outrank_a_filler_that_ties_on_guesses(self):
        # RAINY and RANGY need the same expected guesses as the filler NADIR here, and the bot ranks them above it
        an, _ = self.position()
        order = [s.word for s in an.top]
        self.assertEqual(order[0], "randy")
        self.assertLess(order.index("rainy"), order.index("nadir"))
        self.assertLess(order.index("rangy"), order.index("nadir"))

    def test_the_panel_options_are_the_best_of_each_kind(self):
        an, _ = self.position()
        g, f = an.options["guess"], an.options["filler"]
        self.assertIn(an.best.word, (g.word, f.word))
        first_real = next(s for s in an.top if s.is_candidate)
        first_filler = next(s for s in an.top if not s.is_candidate)
        self.assertEqual((g.word, f.word), (first_real.word, first_filler.word))


class FamiliarFillersFirst(unittest.TestCase):
    """When several fillers need the same expected guesses, the more familiar word is listed first (not the alphabetical one)."""

    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_ties_go_to_the_more_familiar_word(self):
        hist = [("peart", score_guess("peart", "randy")), ("maror", score_guess("maror", "randy"))]
        an = ENGINE.analyse(hist, hard_mode=False, top=10)
        memo = ENGINE._sim_memo(False, "answers", None)
        norm = ENGINE.normalise_history(hist)
        rows = [(round(ENGINE._expected_guesses(norm, s.word, False, "answers", memo) - (TIE_MARGIN if s.is_candidate else 0.0), 2),
                 familiarity.zipf(s.word) or 0.0) for s in an.top]
        for (need_a, zipf_a), (need_b, zipf_b) in zip(rows, rows[1:]):
            if need_a == need_b:
                self.assertGreaterEqual(zipf_a, zipf_b)
        fillers = [s for s in an.top if not s.is_candidate]
        self.assertGreaterEqual(len(fillers), 2)
        self.assertGreaterEqual(familiarity.zipf(fillers[0].word) or 0.0, 3.0)      # not an obscure word like CHYND


class PanelAgreesWithHeadline(unittest.TestCase):
    """The real-guess-or-filler panel must name the same pick as the headline, including when new words are in play and the
    figures count only the words on the NYT lists."""

    def check(self, hard):
        import app as webapp
        client = webapp.app.test_client()
        hist = [{"word": "peart", "pattern": "--yy-"}, {"word": "maror", "pattern": "-gy--"}]
        r = client.post("/api/analyse", json={"history": hist, "hard_mode": hard, "used_weight": 0.1, "used_by_age": True,
                                              "pool": "answers", "new_words": True}, headers={"Host": "127.0.0.1"})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        o = d["options"]
        self.assertIsNotNone(o["expected_known"])
        self.assertEqual(set(o["expected_known"]), {o["guess"]["word"], o["filler"]["word"]})
        picked = o["guess"] if o["explain"]["pick"] == "guess" else o["filler"]
        self.assertEqual(picked["word"], d["best"]["word"])
        self.assertTrue(any("NYT lists" in line for line in o["explain"]["lines"]))

    def test_hard_mode(self):
        self.check(True)

    def test_normal_mode(self):
        self.check(False)


class RealOnlyPanelFollowsHeadline(unittest.TestCase):
    def test_panel_names_the_headline_word(self):
        import app as webapp
        client = webapp.app.test_client()
        bad = 0
        for hist in ([{"word": "salet", "pattern": "-y---"}], [{"word": "salet", "pattern": "--y--"}, {"word": "round", "pattern": "-y---"}]):
            r = client.post("/api/analyse", json={"history": hist, "real_only": True, "pool": "answers", "new_words": False},
                            headers={"Host": "127.0.0.1"})
            d = r.get_json()
            o = d["options"]
            if o and o["guess"] and o["guess"]["word"] != d["best"]["word"]:
                bad += 1
        self.assertEqual(bad, 0)


class HardModeListsStayLegal(unittest.TestCase):
    """Re-ordering by expected guesses must not lift illegal words, or words already played, into the suggestions."""

    def test_illegal_words_stay_below_the_legal_ones(self):
        hist = [("bumpy", score_guess("bumpy", "jumpy"))]       # Hard Mode now needs -UMPY, so few guesses are legal
        an = ENGINE.analyse(hist, hard_mode=True, top=10)
        flags = [s.legal for s in an.top]
        self.assertTrue(flags[0])
        self.assertEqual(flags, sorted(flags, reverse=True))     # every legal word comes before every illegal one

    def test_a_word_already_played_is_never_the_filler(self):
        hist = [("light", score_guess("light", "night"))]
        an = ENGINE.analyse(hist, hard_mode=True, top=10)
        self.assertNotIn("light", [s.word for s in an.top])
        self.assertNotEqual(an.options["filler"].word, "light")


if __name__ == "__main__":
    unittest.main()
