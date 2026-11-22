"""Tests added after the second systematic review: each one pins a defect that was found and fixed, or a test gap that was
reported (listed-word figures, the panel and the headline agreeing, strict settings, word-trap details)."""
import random
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
import app as webapp
from wordle_coach import familiarity, traps
from wordle_coach.engine import RERANK_REAL, TIE_MARGIN, WordleEngine, make_prior, score_guess
from wordle_coach.explain import explain_options
from wordle_coach.words import load_lists

ANSWERS, GUESSES = load_lists()
ENGINE = WordleEngine(ANSWERS, GUESSES)
HOST = {"Host": "127.0.0.1"}


def pattern_text(guess, answer):
    return "".join("-yg"[(score_guess(guess, answer) // 3 ** i) % 3] for i in range(5))


def post(path, **body):
    return webapp.app.test_client().post(path, json=body, headers=HOST)


def positions(count, seed):
    """Deterministic two-guess positions (SALET, then a random answer) played against random answers."""
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        answer = rng.choice(ANSWERS)
        out.append([{"word": g, "pattern": pattern_text(g, answer)} for g in ("salet", rng.choice(ANSWERS))])
    return out


class PanelAndHeadlineAgree(unittest.TestCase):
    """Over several positions, with new words in play: the panel names the headline word, its figures are the ones the
    ordering used (so they cannot contradict its verdict), and the listed-word figures belong to the two words shown."""

    BASE = {"pool": "answers", "new_words": True, "used_by_age": True, "used_weight": 0.1}

    def test_normal_and_real_only(self):
        checked = 0
        for hist in positions(6, 11):
            for real_only in (False, True):
                d = post("/api/analyse", history=hist, real_only=real_only, **self.BASE).get_json()
                o, best = d.get("options"), d.get("best")
                if not o or not best or not o["explain"]:
                    continue
                checked += 1
                shown = o["guess"] if o["explain"]["pick"] == "guess" else o["filler"]
                if not (real_only and o["explain"]["pick"] == "guess"):
                    self.assertEqual(shown["word"], best["word"], hist)
                if o["guess"] and real_only:
                    self.assertEqual(o["guess"]["word"], best["word"], hist)       # "real guesses only": the panel's real guess IS the pick
                if o["expected_known"]:
                    self.assertEqual(set(o["expected_known"]), {o["guess"]["word"], o["filler"]["word"]})
                figures = o["expected_known"] or o["expected"]
                if figures and not real_only and o["explain"]["pick"] == "guess" and o["filler"]:
                    self.assertLessEqual(figures[o["guess"]["word"]], figures[o["filler"]["word"]] + TIE_MARGIN + 0.001, hist)
        self.assertGreaterEqual(checked, 4)


class CompareUsesTheRankingsMeasure(unittest.TestCase):
    """Compare used full-count figures while the pick used listed-only ones, so it could rate another top word above the
    coach's own pick. These three positions did."""

    POSITIONS = ([["salet", "-yy--"], ["round", "-y---"]], [["salet", "g---y"], ["stoic", "gyg--"]],
                 [["salet", "--g--"], ["basin", "----g"]])
    BASE = {"pool": "answers", "new_words": True, "used_by_age": True, "used_weight": 0.1}

    def test_no_word_beats_the_pick_by_more_than_the_margin(self):
        for pairs in self.POSITIONS:
            hist = [{"word": w, "pattern": p} for w, p in pairs]
            d = post("/api/analyse", history=hist, top=6, **self.BASE).get_json()
            best = d["best"]["word"]
            for row in d["top"][1:4]:
                r = post("/api/compare", history=hist, word=row["word"], **self.BASE).get_json()
                ex = r.get("expected")
                if ex and row["word"] in ex and best in ex:
                    self.assertGreaterEqual(ex[row["word"]], ex[best] - TIE_MARGIN - 0.001, (pairs, row["word"]))

    def test_the_listed_words_note_is_shown(self):
        hist = [{"word": w, "pattern": p} for w, p in self.POSITIONS[0]]
        d = post("/api/analyse", history=hist, top=3, **self.BASE).get_json()
        other = d["top"][1]["word"]
        text = post("/api/compare", history=hist, word=other, **self.BASE).get_json()
        self.assertTrue(any("NYT lists" in line for line in text["explain"]["simple"]), text["explain"]["simple"])


class ListedOnlyFiguresMatchBruteForce(unittest.TestCase):
    """`_expected_guesses(known_only=True)` plays only the answers on the NYT lists, each by its likelihood."""

    def test_matches_a_plain_loop(self):
        hist = ENGINE.normalise_history([("salet", "yyy--"), ("woozy", "-----")])
        prior = make_prior(set(), 1.0, None, ENGINE.new_word_weight(frozenset()), None, ENGINE.new_word_rates())
        comp = ENGINE._compute(hist, "answers", prior)
        self.assertLess(comp.n_known, len(comp.cand_words))
        weights = comp.wvec
        for word in ("class", "chaps"):
            total = 0.0
            for answer, w in zip(comp.cand_words[:comp.n_known], weights[:comp.n_known]):
                h, cur, steps = list(hist), word, 0
                while True:
                    steps += 1
                    code = score_guess(cur, answer)
                    if code == 242:
                        break
                    h.append((cur, code))
                    cur = ENGINE._next_word(h, False, "answers", {}, prior)
                total += steps * w
            expected = total / weights[:comp.n_known].sum()
            got = ENGINE._expected_guesses(hist, word, False, "answers", ENGINE._sim_memo(False, "answers", prior), prior, True)
            self.assertAlmostEqual(got, expected, places=9, msg=word)


class UnlistedWordsCountAsFillers(unittest.TestCase):
    """With new words in play the ordering uses listed-word figures, where an unlisted word is just a filler. The listed-word
    swap must not then override that order (SALET, WOOZY: CHALS and CHAPS beat the real guess CLASS)."""

    def test_the_headline_is_not_swapped_back_to_a_worse_real_guess(self):
        hist = [{"word": "salet", "pattern": "yyy--"}, {"word": "woozy", "pattern": "-----"}]
        d = post("/api/analyse", history=hist, pool="answers", new_words=True, used_by_age=True, used_weight=0.1).get_json()
        known = d["options"]["expected_known"]
        self.assertIsNotNone(known)
        best = d["best"]["word"].lower()
        self.assertLessEqual(known.get(best, min(known.values())), min(known.values()) + TIE_MARGIN + 0.001)
        self.assertEqual(d["options"]["explain"]["pick"], "filler")


class RealGuessChosenByExpectedGuesses(unittest.TestCase):
    def test_the_panels_real_guess_is_the_best_of_all_candidates(self):
        hist = [("peart", score_guess("peart", "randy")), ("maror", score_guess("maror", "randy"))]
        an = ENGINE.analyse(hist, hard_mode=False, top=3)
        norm = ENGINE.normalise_history(hist)
        memo = ENGINE._sim_memo(False, "answers", None)
        need = {w: ENGINE._expected_guesses(norm, w, False, "answers", memo) for w in an.candidates}
        self.assertLessEqual(len(an.candidates), 12)
        self.assertGreater(len(an.candidates), RERANK_REAL)       # more candidates than the extras the engine adds
        self.assertAlmostEqual(need[an.options["guess"].word], min(need.values()), places=9)

    @unittest.skipUnless(familiarity.AVAILABLE, "needs the optional wordfreq package")
    def test_ties_fall_back_to_alphabetical_without_wordfreq(self):
        hist = [("peart", score_guess("peart", "randy")), ("maror", score_guess("maror", "randy"))]
        with mock.patch.object(familiarity, "zipf", lambda w: None):
            an = ENGINE.analyse(hist, hard_mode=False, top=10)
        memo = ENGINE._sim_memo(False, "answers", None)
        norm = ENGINE.normalise_history(hist)
        rows = [(s.is_candidate, round(ENGINE._expected_guesses(norm, s.word, False, "answers", memo), 2), s.word, s.score)
                for s in an.top]
        for a, b in zip(rows, rows[1:]):
            if a[:2] == b[:2] and abs(a[3] - b[3]) < 1e-9:
                self.assertLess(a[2], b[2])


class StrictSettings(unittest.TestCase):
    def test_text_is_not_a_switch(self):
        for key in ("hard_mode", "real_only", "new_words", "used_by_age", "exclude_used"):
            r = post("/api/analyse", history=[], **{key: "false"})
            self.assertEqual(r.status_code, 400, key)
            self.assertIn(key, r.get_json()["error"])

    def test_real_booleans_still_work(self):
        r = post("/api/analyse", history=[], hard_mode=True, real_only=False, new_words=False, used_by_age=True)
        self.assertEqual(r.status_code, 200)

    def test_top_must_be_a_number(self):
        self.assertEqual(post("/api/analyse", history=[], top=True).status_code, 400)
        self.assertEqual(post("/api/analyse", history=[], top="x").status_code, 400)
        self.assertEqual(post("/api/analyse", history=[], top=3).status_code, 200)

    def test_online_lookup_flag_is_checked(self):
        self.assertEqual(post("/api/define", word="stare", online="yes").status_code, 400)


class EngineBuiltOnlyOnce(unittest.TestCase):
    def test_two_simultaneous_first_requests_build_one_engine(self):
        built = []
        real = webapp._engines.copy()

        def slow_engine(answers, guesses):
            built.append(1)
            time.sleep(0.2)
            return real[False]

        webapp._engines.clear()
        try:
            with mock.patch.object(webapp, "WordleEngine", slow_engine):
                threads = [threading.Thread(target=webapp.get_engine, args=(False,)) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
        finally:
            webapp._engines.clear()
            webapp._engines.update(real)
        self.assertEqual(len(built), 1)


class AnagramsReadTheListsOnce(unittest.TestCase):
    def test_one_context_for_the_whole_lookup(self):
        calls = []
        original = webapp._profile_context

        def counting():
            calls.append(1)
            return original()

        with mock.patch.object(webapp, "_profile_context", counting):
            r = post("/api/anagrams", word="stare")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertGreater(len(d["items"]), 3)
        self.assertEqual(len(calls), 1)
        self.assertTrue(all("status" in i for i in d["items"]))


class TradeoffWording(unittest.TestCase):
    def test_the_setting_is_blamed_only_when_it_decided_the_pick(self):
        hist = [("salet", score_guess("salet", "tight"))]
        an = ENGINE.analyse(hist, hard_mode=True, real_only=True)
        out = explain_options(an, real_only=True)
        last = out["lines"][-1]
        g, f = an.options["guess"], an.options["filler"]
        fig = an.options.get("expected_known") or an.options.get("expected") or {}
        if g.word in fig and f.word in fig:
            filler_better = fig[f.word] < fig[g.word] - TIE_MARGIN
        else:
            filler_better = f.score > g.score
        self.assertEqual("because you turned on Real guesses only" in last, filler_better, last)


class TrapDetails(unittest.TestCase):
    FAMILY = {"pattern": "_ight", "slot": 0, "words": ["eight", "fight", "might", "night", "right", "sight"],
              "letters": ["e", "f", "m", "n", "r", "s"], "testable": ["e", "f", "m", "n", "r", "s"],
              "size": 6, "left": 6, "guesses_left": 4, "level": "danger"}

    def test_equal_families_choose_the_earliest_slot_then_alphabetical_whatever_the_order(self):
        words = ["batch", "catch", "hatch", "latch", "bound", "found", "hound", "mound"]
        for order in (words, words[::-1], sorted(words)):
            t = traps.find_trap(order, 3)
            self.assertEqual(t["pattern"], "_atch")
        shifted = ["cabin", "cadet", "cager", "cakes", "bound", "found", "hound", "mound"]       # slot 2 against slot 0
        self.assertEqual(traps.find_trap(shifted, 3)["pattern"], "_ound")

    def test_no_trap_without_a_spare_guess_to_count(self):
        self.assertIsNone(traps.find_trap(["eight", "fight", "might", "night"], 0))
        self.assertIsNone(traps.find_trap(["eight", "fight", "might", "night"], -2))

    def test_the_picks_own_way_out_is_named(self):
        d = traps.describe(self.FAMILY, "frems", False, ["frems", "night"], ["eight", "fight"])
        self.assertTrue(any("already works against the trap" in l for l in d["lines"]))

    def test_a_long_family_is_cut_with_an_ellipsis(self):
        t = dict(self.FAMILY, words=[f"{c}ight" for c in "abcdefghijk"], letters=list("abcdefghijk"), size=11, left=11)
        d = traps.describe(t, "night", False, ["night"])
        self.assertIn("…", d["lines"][0])
        self.assertEqual(len(d["words"]), 11)

    def test_normal_mode_with_no_way_out_says_so_by_saying_nothing_more(self):
        d = traps.describe(self.FAMILY, "night", False, ["night", "light"])
        self.assertEqual(len(d["lines"]), 1)
        self.assertNotIn("Hard Mode", d["lines"][0])

    def test_hard_mode_explains_the_limit(self):
        d = traps.describe(self.FAMILY, "night", True, ["night"])
        self.assertTrue(any("Hard Mode" in l for l in d["lines"]))

    def test_a_candidate_way_out_is_said_to_be_possible(self):
        d = traps.describe(self.FAMILY, "night", False, ["night", "fremm"], candidates=["fremm", "night"])
        self.assertTrue(any("could also be the answer" in l for l in d["lines"]))


class TrapsInTheApp(unittest.TestCase):
    def hist(self, answer, guesses):
        return [{"word": g, "pattern": pattern_text(g, answer)} for g in guesses]

    def test_with_new_words_on_the_trap_still_appears(self):
        d = post("/api/analyse", history=self.hist("night", ["light"]), hard_mode=True, pool="answers", new_words=True,
                 used_by_age=True, used_weight=0.1).get_json()
        self.assertIsNotNone(d["trap"])
        self.assertEqual(d["trap"]["pattern"], "_IGHT")

    def test_used_words_are_left_out_of_the_family(self):
        history = self.hist("night", ["light"])
        base = post("/api/analyse", history=history, hard_mode=False, pool="answers", new_words=False, used_by_age=True,
                    used_weight=0.1).get_json()["trap"]
        self.assertIsNotNone(base)
        with mock.patch.object(webapp, "used_answers", lambda: {"fight", "might", "eight"}):
            d = post("/api/analyse", history=history, hard_mode=False, pool="answers", new_words=False, used_by_age=True,
                     used_weight=0.1).get_json()
        for gone in ("FIGHT", "MIGHT", "EIGHT"):
            self.assertNotIn(gone, (d["trap"] or {"words": []})["words"])

    def test_a_played_word_is_never_offered_as_the_way_out(self):
        d = post("/api/analyse", history=self.hist("night", ["light"]), hard_mode=False, pool="answers", new_words=False,
                 used_by_age=True, used_weight=0.1).get_json()
        text = " ".join(d["trap"]["lines"])
        self.assertNotIn("LIGHT tests", text)

    def test_seven_guesses_do_not_crash(self):
        r = post("/api/analyse", history=self.hist("night", ["light", "slate", "crony", "pudgy", "wacky", "jumbo", "vivid"]),
                 hard_mode=False, pool="answers", new_words=False)
        self.assertIn(r.status_code, (200, 400))


class ThinkingIndicator(unittest.TestCase):
    """The page shows that the coach is working (the first Add guess can take a few seconds). The behaviour itself was checked
    in a real browser; this keeps the pieces from being lost."""

    ROOT = Path(__file__).resolve().parent.parent

    def test_the_page_has_the_note_and_the_script_uses_it(self):
        html = (self.ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        js = (self.ROOT / "static" / "app.js").read_text(encoding="utf-8")
        css = (self.ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn('id="busyNote"', html)
        self.assertIn("hidden", html.split('id="busyNote"')[1].split(">")[0])        # hidden until something is slow
        for needle in ("setBusy(true)", "setBusy(false)", "adding = true", "adding = false", "Adding"):
            self.assertIn(needle, js)
        self.assertIn(".busy-note", css)
        self.assertIn("prefers-reduced-motion", css)

    def test_the_busy_state_is_always_cleared(self):
        js = (self.ROOT / "static" / "app.js").read_text(encoding="utf-8")
        run = js.split("async function runAnalysis")[1].split("\n}\n")[0]
        self.assertIn("finally", run)                      # even when the server returns an error
        add = js.split("async function addGuess")[1].split("\n}\n")[0]
        self.assertIn("finally", add)


class AgeCurveMatchesTheBot(unittest.TestCase):
    """The used-before curve was fitted to the weights the official WordleBot showed (relative to a fresh word, 3.7% here) for
    words last used on the given dates, read on 2026-11-15 (Wordle No. 1975, turn 2)."""

    READINGS = (("2023-04-09", 2.8), ("2023-04-05", 2.8), ("2023-05-14", 2.6), ("2023-05-12", 2.6), ("2023-08-14", 2.3),
                ("2023-12-08", 2.0), ("2024-04-16", 1.5), ("2024-12-03", 0.7), ("2024-02-13", 1.7), ("2025-03-19", 0.4),
                ("2022-02-03", 3.7), ("2022-05-21", 3.7), ("2025-10-03", 0.03), ("2026-03-31", 0.03), ("2026-10-16", 0.0))

    def test_every_reading_is_within_a_few_percent(self):
        from datetime import date
        from wordle_coach.engine import age_weight
        today = date(2026, 11, 15)
        worst = 0.0
        for day, percent in self.READINGS:
            years = (today - date.fromisoformat(day)).days / 365.25
            worst = max(worst, abs(age_weight(years) - percent / 3.7))
        self.assertLess(worst, 0.04)

    def test_the_ramp_runs_from_500_to_1600_days(self):
        from wordle_coach.engine import USED_AGE_FLOOR, age_weight
        self.assertEqual(age_weight(499 / 365.25), USED_AGE_FLOOR)
        self.assertEqual(age_weight(1601 / 365.25), 1.0)
        self.assertAlmostEqual(age_weight(1050 / 365.25), 0.5, places=2)


class BotConfirmedWords(unittest.TestCase):
    """Words read off the bot's list of remaining solutions after SALET (green S, yellow A) on 2026-11-15; today's answer was one."""

    NEW = ("snark", "swank", "swain", "snarf", "swang", "squab", "shiva", "smarm", "schwa", "scarp")

    def test_they_are_real_answers_now(self):
        from wordle_coach.words import bot_solutions
        self.assertTrue(set(self.NEW) <= bot_solutions())
        self.assertTrue(set(self.NEW) <= set(ANSWERS))

    def test_the_position_after_salet_has_the_bots_43_listed_words(self):
        from wordle_coach.engine import parse_pattern
        an = ENGINE.analyse([("salet", parse_pattern("gy---"))], hard_mode=True)
        self.assertEqual(an.n, 43)
        self.assertTrue(set(self.NEW) <= set(an.candidates))


class OneWordLeftListsOnlyThatWord(unittest.TestCase):
    """With a single word left the list of top guesses holds just that word, not a row of fillers that tell nothing."""

    def test_only_the_answer_is_listed(self):
        from wordle_coach.engine import parse_pattern
        hist = [("salet", parse_pattern("gy---")), ("scamp", parse_pattern("g-g--")), ("shark", parse_pattern("g-ggg"))]
        an = ENGINE.analyse(hist, hard_mode=True, top=10)
        self.assertEqual(an.n, 1)
        self.assertEqual([s.word for s in an.top], ["snark"])
        self.assertEqual(an.best.word, "snark")

    def test_no_zero_bit_filler_is_ever_listed(self):
        from wordle_coach.engine import parse_pattern
        an = ENGINE.analyse([("salet", parse_pattern("gy---"))], hard_mode=True, top=10)
        self.assertTrue(all(s.is_candidate or s.entropy > 0 for s in an.top))


class BotListFile(unittest.TestCase):
    """data/nyt_bot_list.txt (optional): the WordleBot's own answer list. Its words become possible answers, and because
    words on no list at all are then rare, the weight given to "new words" falls."""

    def _dir(self, bot_words):
        import tempfile
        from pathlib import Path
        d = Path(tempfile.mkdtemp())
        (d / "answers.txt").write_text("crane\nslate\n")
        (d / "guesses.txt").write_text("crane\nslate\nirate\nmoxie\n")
        if bot_words is not None:
            (d / "nyt_bot_list.txt").write_text("\n".join(bot_words) + "\n")
        return d

    def test_its_words_become_answers_and_guesses(self):
        from wordle_coach.words import load_lists
        answers, guesses = load_lists(self._dir(["moxie", "abash"]))
        self.assertIn("moxie", answers)
        self.assertIn("abash", answers)
        self.assertIn("abash", guesses)

    def test_without_the_file_nothing_changes(self):
        from wordle_coach.words import load_lists
        answers, _ = load_lists(self._dir(None))
        self.assertEqual(answers, ["crane", "slate"])

    def test_the_original_lists_are_untouched_when_past_answers_are_left_out(self):
        from wordle_coach.words import load_lists
        answers, _ = load_lists(self._dir(["moxie"]), include_past=False)
        self.assertEqual(answers, ["crane", "slate"])

    def test_junk_lines_are_ignored(self):
        from wordle_coach.words import bot_list
        d = self._dir(["moxie", "not a word", "ab", "CAPEd", "x1y2z"])
        self.assertEqual(bot_list(d), {"moxie", "caped"})

    def test_new_words_weigh_less_once_the_list_is_loaded(self):
        import wordle_coach.engine as E
        saved = E.LIST_LOADED_FRACTION
        try:
            weights = {}
            for loaded, fraction in ((False, 10.0), (True, 0.0)):       # force each state, whatever data is installed
                E.LIST_LOADED_FRACTION = fraction
                ENGINE._xcache.clear()
                self.assertEqual(ENGINE.bot_list_loaded, loaded)
                weights[loaded] = ENGINE.new_word_weight(frozenset())
        finally:
            E.LIST_LOADED_FRACTION = saved
            ENGINE._xcache.clear()
        self.assertAlmostEqual(weights[True] / weights[False], E.NEW_SHARE_WITH_LIST / E.NEW_SHARE_NO_LIST, places=6)


class PanelFollowsTheHeadlineWhenInformationDecides(unittest.TestCase):
    """With too many words left to play out, a listed real guess can be the headline although a filler scores a little higher
    (listed words are preferred over new ones). The panel used to say the filler was better; it must follow the headline."""

    def test_panel_agrees_with_a_real_headline(self):
        from types import SimpleNamespace
        from wordle_coach.engine import GuessStats
        from wordle_coach.explain import explain_options

        def stats(word, score, real):
            return GuessStats(word, 3.0, 5.0, 20, 0.2 if real else 0.0, real, score, 1, True)    # (a real chance: not a close call)
        real, filler = stats("crane", 3.00, True), stats("brand", 3.10, False)
        an = SimpleNamespace(n=270, weighted=True, best=real, options={"guess": real, "filler": filler, "expected": None})
        out = explain_options(an)
        self.assertEqual(out["pick"], "guess")
        self.assertIn("CRANE", out["verdict"])
        filler_best = SimpleNamespace(n=270, weighted=True, best=filler, options=an.options)
        self.assertEqual(explain_options(filler_best)["pick"], "filler")


class ReplayCardIsWiredUp(unittest.TestCase):
    """Static checks that the single "Tested starting words" card exists and the script feeds it."""

    def test_page_script_and_tool_agree(self):
        root = Path(__file__).resolve().parent.parent
        html = (root / "templates" / "index.html").read_text(encoding="utf-8")
        js = (root / "static" / "app.js").read_text(encoding="utf-8")
        tool = (root / "tools" / "opener_replay.py").read_text(encoding="utf-8")
        for ident in ("openerCard", "openerHint", "openerTable"):
            self.assertIn(f'id="{ident}"', html)
            self.assertIn(f'$("{ident}")', js)
        for gone in ("replayBlock", "replayTable", "openerOriginal"):          # the two old cards are one table now
            self.assertNotIn(gone, html)
            self.assertNotIn(gone, js)
        self.assertIn("record_replay", tool)
        self.assertIn("--record", tool)
        self.assertIn('"--normal"', tool)                       # normal-mode runs, kept apart from the Hard Mode run
        self.assertIn('"--date"', tool)                         # one date for every batch of a long run
        self.assertIn('"hard_mode": hard', tool)


class LongShotIsNotCalledARealGuess(unittest.TestCase):
    def test_source_checks_long_shot_before_real_guess_wording(self):
        src = (Path(__file__).resolve().parent.parent / "wordle_coach" / "explain.py").read_text(encoding="utf-8")
        i = src.index("if g and is_long_shot(g):")
        self.assertLess(i, src.index("The best real guess would be"))


class BestFillerIncludesLongShots(unittest.TestCase):
    """The "Real guess or filler?" card must pick its filler from the same words the table calls fillers."""

    def test_options_filler_pool_uses_the_long_shot_rule(self):
        from wordle_coach import engine, explain
        self.assertEqual(engine.LONG_SHOT_CHANCE, explain.LONG_SHOT)
        src = (Path(__file__).resolve().parent.parent / "wordle_coach" / "engine.py").read_text(encoding="utf-8")
        body = src[src.index("def _options"):src.index("def _sim_memo")]
        self.assertIn("p_win < LONG_SHOT_CHANCE", body)

    def test_the_filler_is_never_the_same_word_as_the_guess(self):
        from wordle_coach.engine import WordleEngine
        eng = WordleEngine(["crane", "slate", "trace", "crate", "irate", "stare"], ["crane", "slate", "trace", "crate", "irate", "stare", "raise"])
        o = eng.analyse([], False, "answers", top=5).options
        if o["guess"] and o["filler"]:
            self.assertNotEqual(o["guess"].word, o["filler"].word)


class OptionTilesQuoteTheSameFigureAsTheText(unittest.TestCase):
    def test_listed_words_figure_comes_first_in_the_tile(self):
        js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
        i = js.index("if (o.expected_known && o.expected_known[st.word] !== undefined)")
        j = js.index("else if (o.expected && o.expected[st.word] !== undefined)")
        self.assertLess(i, j)


class HardModeListHasOnlyLegalWords(unittest.TestCase):
    """With few legal words left, the top list must be shorter, not padded with words Hard Mode forbids."""

    def test_short_list_is_not_padded_with_illegal_words(self):
        from wordle_coach.engine import WordleEngine, score_guess, hard_mode_violation
        answers = ["crawl", "drawl", "brawl", "trawl", "shawl", "spawl", "water", "pilot", "mouse", "plant"]
        guesses = answers + ["abaca", "aahed", "which", "world", "acids", "ached"]
        eng = WordleEngine(answers, guesses)
        hist = [("brawl", score_guess("brawl", "drawl"))]
        an = eng.analyse(hist, hard_mode=True, top=10)
        self.assertTrue(an.top)
        for s in an.top:
            self.assertIsNone(hard_mode_violation(hist, s.word), s.word)
        self.assertTrue(all(s.legal for s in an.top))


class TopTableColumnHelpers(unittest.TestCase):
    """The two helpers behind the "Chance of winning" and "Past NYT answer" columns, run in Node when it is installed."""

    def test_helpers(self):
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is not installed")
        js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
        code = js[js.index("const MONTHS"):js.index("function renderTop")]
        script = code + """
const today = new Date(2026, 10, 16);
const out = {
  win: chancePercent({is_candidate: true, p_win: 0.86}),
  mid: chancePercent({is_candidate: true, p_win: 0.071}),
  low: chancePercent({is_candidate: true, p_win: 0.0004}),
  none: chancePercent({is_candidate: false, p_win: 0}),
  used: pastAnswerText({status: "used", last_used: "2025-01-10"}, today),
  recent: pastAnswerText({status: "used", last_used: "2026-11-01"}, today),
  onemonth: pastAnswerText({status: "used", last_used: "2026-10-02"}, today),
  old: pastAnswerText({status: "used", last_used: "2021-06-21"}, today),
  day: niceDay("2022-09-02"),
  notday: niceDay("soon"),
  fresh: pastAnswerText({status: "listed"}, today),
  bot: pastAnswerText({status: "bot"}, today),
  unlisted: pastAnswerText({status: "new"}, today),
};
console.log(JSON.stringify(out));
"""
        r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout)
        self.assertEqual((o["win"], o["mid"], o["low"], o["none"]), ("86%", "7.1%", "under 0.1%", "\u2013"))
        self.assertEqual(o["used"], {"used": True, "text": "Used 10 Jan 2025 (22 months ago)"})
        self.assertEqual(o["recent"]["text"], "Used 1 Nov 2026 (15 days ago)")
        self.assertEqual(o["onemonth"]["text"], "Used 2 Oct 2026 (1 month ago)")      # not "1 months"
        self.assertEqual(o["old"]["text"], "Used 21 Jun 2021 (5.4 years ago)")
        self.assertEqual((o["day"], o["notday"]), ("2 Sep 2022", "soon"))     # dates read the same everywhere
        self.assertEqual(o["fresh"], {"used": False, "text": "Not used yet"})
        self.assertEqual(o["bot"]["text"], "Not used yet")
        self.assertEqual(o["unlisted"], {"used": False, "text": "Not on answer list"})


class OpenerTablesAreSortable(unittest.TestCase):
    """Click-to-sort headings on both opener tables: the helpers run in Node when it is installed, plus wiring checks."""

    ROOT = Path(__file__).resolve().parent.parent

    def test_sorting_helpers(self):
        import json, shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is not installed")
        js = (self.ROOT / "static" / "app.js").read_text(encoding="utf-8")
        code = js[js.index("function nextSort"):js.index("function sortableTable")]
        script = code + """
const cols = [{value: (r) => r.word}, {value: (r) => r.avg}, {value: (r) => r.win2}];
const rows = [{word: "SALET", avg: 3.47, win2: 0.075}, {word: "PEART", avg: 3.49, win2: 0.072},
              {word: "LEAST", avg: 3.47, win2: null}, {word: "LANCE", avg: 3.52, win2: 0.06}];
const names = (st) => sortRows(rows, cols, st).map((r) => r.word).join(",");
let st = null, cycle = [];
for (let k = 0; k < 3; k++) { st = nextSort(st, 2, -1); cycle.push(st); }
console.log(JSON.stringify({
  usual: names(null),
  alpha: names({col: 0, dir: 1}),
  avgUp: names({col: 1, dir: 1}),
  avgDown: names({col: 1, dir: -1}),
  winBest: names({col: 2, dir: -1}),
  winWorst: names({col: 2, dir: 1}),
  switchCol: nextSort({col: 0, dir: 1}, 1, 1),
  cycle,
  untouched: rows.map((r) => r.word).join(","),
}));
"""
        r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout)
        self.assertEqual(o["usual"], "SALET,PEART,LEAST,LANCE")
        self.assertEqual(o["alpha"], "LANCE,LEAST,PEART,SALET")
        self.assertEqual(o["avgUp"], "SALET,LEAST,PEART,LANCE")            # SALET and LEAST tie: the usual order decides
        self.assertEqual(o["avgDown"], "LANCE,PEART,SALET,LEAST")
        self.assertEqual(o["winBest"], "SALET,PEART,LANCE,LEAST")          # a blank figure always goes last
        self.assertEqual(o["winWorst"], "LANCE,PEART,SALET,LEAST")
        self.assertEqual(o["switchCol"], {"col": 1, "dir": 1})
        self.assertEqual(o["cycle"], [{"col": 2, "dir": -1}, {"col": 2, "dir": 1}, None])      # best first, reversed, usual order
        self.assertEqual(o["untouched"], "SALET,PEART,LEAST,LANCE")        # the data itself is never reordered

    def test_the_table_uses_it_and_tags_follow_the_words(self):
        js = (self.ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertEqual(js.count('sortableTable($("openerTable")'), 1)
        self.assertIn("row.word === d.best", js)           # tags are decided by the word, not by the row position
        self.assertIn("row.word === d.safest", js)
        self.assertIn("Games lost", js)
        self.assertIn("Longest game (turns)", js)
        self.assertIn("Behind the best average", js)
        self.assertIn("Win by guess 2 (answers equal)", js)
        self.assertIn("Win by guess 2 (coach's weights)", js)
        css = (self.ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("th.sortable", css)


if __name__ == "__main__":
    unittest.main()


class TooCloseToCall(unittest.TestCase):
    """When a real guess is only a hair ahead of the best filler and its chance of winning is small, the panel crowns neither."""

    @staticmethod
    def _analysis(g_p=0.01, g_ent=4.21, f_ent=4.25, g_left=26.2, f_left=18.3, n=291, best="final"):
        from types import SimpleNamespace as NS
        g = NS(word="final", is_candidate=True, p_win=g_p, entropy=g_ent, expected_remaining=g_left, worst_case=72, score=g_ent)
        f = NS(word="aloin", is_candidate=False, p_win=0.0, entropy=f_ent, expected_remaining=f_left, worst_case=43, score=f_ent)
        return NS(n=n, weighted=True, best=g if best == "final" else f, options={"guess": g, "filler": f})

    def test_close_call_has_no_coachs_pick(self):
        out = explain_options(self._analysis())
        self.assertTrue(out["close"])
        self.assertEqual(out["pick"], "close")
        self.assertIn("Too close to call", out["verdict"])
        text = " ".join(out["lines"])
        self.assertIn("could win right now", text)
        self.assertIn("18.3", text)                       # the filler leaves fewer words
        self.assertIn("learn as much as possible", text)
        self.assertNotIn("worth more than the extra information", text)

    def test_a_decent_chance_of_winning_is_not_a_close_call(self):
        out = explain_options(self._analysis(g_p=0.2))
        self.assertFalse(out.get("close"))
        self.assertEqual(out["pick"], "guess")

    def test_clearly_better_real_guess_is_not_a_close_call(self):
        out = explain_options(self._analysis(g_ent=4.6, f_ent=4.2, g_left=15.0, f_left=18.3))
        self.assertFalse(out.get("close"))

    def test_real_guesses_only_setting_is_respected(self):
        out = explain_options(self._analysis(), real_only=True)
        self.assertFalse(out.get("close"))

    def test_card_shows_the_flag_on_both_options(self):
        js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Too close to call", js)
        self.assertIn("o.explain.close", js)
        css = (Path(__file__).resolve().parent.parent / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".opt.close", css)

    def test_filler_ahead_by_a_hair_is_also_a_close_call(self):
        out = explain_options(self._analysis(g_ent=4.21, f_ent=4.27, best="filler"))
        self.assertTrue(out["close"])
        out = explain_options(self._analysis(g_ent=4.0, f_ent=4.6, best="filler"))      # clearly more informative: filler pick stands
        self.assertEqual(out["pick"], "filler")
        self.assertFalse(out.get("close"))


class BestGuessBoxMentionsTheCloseCall(unittest.TestCase):
    """The "Best next guess" box must not sound more certain than the "Real guess or filler?" card."""

    def test_box_follows_the_card(self):
        root = Path(__file__).resolve().parent.parent
        src = (root / "wordle_coach" / "explain.py").read_text(encoding="utf-8")
        body = src[src.index("def explain_suggestion"):src.index("def explain_comparison")] if "def explain_comparison" in src[src.index("def explain_suggestion"):] else src
        self.assertIn('panel.get("close")', body)
        self.assertIn("too close to call", body)
        self.assertIn("explain_suggestion(an, shown, norm, real_only)", (root / "app.py").read_text(encoding="utf-8"))
