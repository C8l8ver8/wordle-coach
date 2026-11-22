"""Tests for the saved-replay helpers (no replays are run here)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
from wordle_coach import openers


def row(avg, lost, worst):
    return {"avg": avg, "lost": lost, "worst": worst}


class Helpers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "t.json"

    def test_best_and_safest_differ_and_break_ties(self):
        rows = {"AAAAA": row(3.5, 5, 7), "BBBBB": row(3.6, 0, 5), "CCCCC": row(3.5, 2, 6), "DDDDD": row(3.6, 0, 6)}
        self.assertEqual(openers.pick_opener(rows, "best"), "CCCCC")      # same average as AAAAA, fewer lost
        self.assertEqual(openers.pick_opener(rows, "safest"), "BBBBB")    # same losses as DDDDD, fewer 6-guess games
        rows["EEEEE"] = {"avg": 3.7, "lost": 0, "worst": 6, "dist": {"3": 1000, "4": 1300, "5": 9}}
        rows["FFFFF"] = {"avg": 3.9, "lost": 0, "worst": 5, "dist": {"3": 1000, "4": 1000, "5": 309}}
        self.assertEqual(openers.pick_opener(rows, "safest"), "BBBBB")    # (no dist: a worst of 5 counts as no 6s)
        self.assertIsNone(openers.pick_opener({}, "best"))

    def test_a_word_without_details_can_win_on_average_but_is_not_judged_safest(self):
        rows = {"AAAAA": {"avg": 3.5}, "BBBBB": row(3.6, 3, 7), "CCCCC": row(3.7, 1, 6)}
        self.assertEqual(openers.pick_opener(rows, "best"), "AAAAA")
        self.assertEqual(openers.pick_opener(rows, "safest"), "CCCCC")
        self.assertEqual(openers.pick_opener({"AAAAA": {"avg": 3.5}, "BBBBB": {"avg": 3.4}}, "safest"), "BBBBB")   # no details at all: best average

    def test_table_run_prefers_the_default_settings_then_any_run_for_the_mode(self):
        mk = lambda **kw: {"hard_mode": True, "exact": True, "knowledge": "on", "averages": {"SALET": 3.4}, **kw}
        newest_off = mk(knowledge="off", date="b")
        older_on = mk(date="a")
        self.assertIs(openers.table_run([newest_off, older_on]), older_on)
        self.assertIs(openers.table_run([newest_off, mk(hard_mode=False)]), newest_off)       # only a non-default run: still better than nothing
        self.assertIsNone(openers.table_run([mk(hard_mode=False)]))
        self.assertIsNone(openers.table_run([]))

    def test_table_run_keeps_the_two_modes_apart(self):
        mk = lambda hard, **kw: {"hard_mode": hard, "exact": True, "knowledge": "on", "averages": {"SALET": 3.4}, **kw}
        hard, normal = mk(True, date="h"), mk(False, date="n")
        self.assertIs(openers.table_run([normal, hard], True), hard)
        self.assertIs(openers.table_run([normal, hard], False), normal)
        self.assertIsNone(openers.table_run([hard], False))

    def test_rows_from_run_adds_details_where_saved(self):
        run = {"averages": {"SALET": 3.47, "LANCE": 3.52}, "details": {"SALET": {"lost": 25, "worst": 8, "dist": {"3": 5}}}}
        rows = openers.rows_from_run(run)
        self.assertEqual(rows["SALET"], {"avg": 3.47, "lost": 25, "worst": 8, "dist": {"3": 5}})
        self.assertEqual(rows["LANCE"], {"avg": 3.52})
        self.assertEqual(openers.rows_from_run(None), {})


class SavedReplays(unittest.TestCase):
    """data/opener_replay.json: dated replays on the whole answer set the coach used, shown on a blank board."""

    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp()) / "opener_replay.json"

    def run_(self, **kw):
        base = {"date": "2026-11-15", "n_answers": 2995, "hard_mode": True, "mode": "exact", "knowledge": "on", "bot_list": True,
                "averages": {"SALET": 3.4717, "LANCE": 3.517}}
        base.update(kw)
        return base

    def test_round_trip_and_newest_first(self):
        openers.record_replay(self.run_(), self.tmp)
        openers.record_replay(self.run_(knowledge="off", date="2026-11-16"), self.tmp)
        runs = openers.load_replays(self.tmp)
        self.assertEqual([r["knowledge"] for r in runs], ["off", "on"])
        self.assertEqual(runs[1]["averages"], {"SALET": 3.4717, "LANCE": 3.517})
        self.assertTrue(runs[1]["exact"] and runs[1]["bot_list"] and runs[1]["hard_mode"])

    def test_a_run_with_the_same_settings_replaces_the_earlier_one(self):
        openers.record_replay(self.run_(date="2026-11-15"), self.tmp)
        openers.record_replay(self.run_(date="2026-11-20", averages={"SALET": 3.4}), self.tmp)
        runs = openers.load_replays(self.tmp)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["date"], "2026-11-20")

    def test_same_answer_count_merges_new_words_and_a_changed_count_replaces(self):
        openers.record_replay(self.run_(), self.tmp)
        self.assertEqual(openers.record_replay(self.run_(averages={"PEART": 3.5, "LANCE": 3.52}), self.tmp), "merged")
        runs = openers.load_replays(self.tmp)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["averages"], {"SALET": 3.4717, "LANCE": 3.52, "PEART": 3.5})
        self.assertEqual(openers.record_replay(self.run_(n_answers=3000, averages={"PEART": 3.5}), self.tmp), "added")
        runs = openers.load_replays(self.tmp)
        self.assertEqual(len(runs), 1)
        self.assertEqual(set(runs[0]["averages"]), {"PEART"})
        self.assertEqual(runs[0]["n_answers"], 3000)

    def test_a_normal_mode_run_is_kept_apart_from_the_hard_mode_run(self):
        openers.record_replay(self.run_(), self.tmp)
        how = openers.record_replay(self.run_(hard_mode=False, averages={"SALET": 3.36}), self.tmp)
        self.assertEqual(how, "added")
        runs = openers.load_replays(self.tmp)
        self.assertEqual([r["hard_mode"] for r in runs], [False, True])
        self.assertEqual(runs[1]["averages"]["SALET"], 3.4717)            # the Hard Mode figures are untouched
        self.assertEqual(openers.record_replay(self.run_(hard_mode=False, averages={"LANCE": 3.4}), self.tmp), "merged")
        self.assertEqual(set(openers.load_replays(self.tmp)[0]["averages"]), {"SALET", "LANCE"})

    def test_the_bot_list_state_makes_a_different_run(self):
        openers.record_replay(self.run_(bot_list=False), self.tmp)
        openers.record_replay(self.run_(bot_list=True), self.tmp)
        self.assertEqual(len(openers.load_replays(self.tmp)), 2)

    def test_missing_or_damaged_files_give_nothing(self):
        self.assertEqual(openers.load_replays(self.tmp), [])
        self.tmp.write_text("{not json", encoding="utf-8")
        self.assertEqual(openers.load_replays(self.tmp), [])
        self.tmp.write_text(json.dumps({"runs": "x"}), encoding="utf-8")
        self.assertEqual(openers.load_replays(self.tmp), [])

    def test_bad_entries_are_dropped(self):
        self.tmp.write_text(json.dumps({"runs": [
            self.run_(averages={"SALET": 3.4, "BAD": 3.4, "ROSES": "x", "STARE": True, "CRANE": 99}),
            self.run_(n_answers=0), self.run_(date=5), {"averages": 1}, "junk"]}), encoding="utf-8")
        runs = openers.load_replays(self.tmp)
        self.assertEqual(len(runs), 1)
        self.assertEqual(set(runs[0]["averages"]), {"SALET"})


class WinByTwo(unittest.TestCase):
    """The chance of finishing in two guesses or fewer, checked against a brute-force count on a tiny word list."""

    WORDS = ["crane", "slate", "trace", "grape", "plane", "crate", "irate"]

    def setUp(self):
        from wordle_coach.engine import WordleEngine
        self.eng = WordleEngine(self.WORDS, self.WORDS)

    def weights_for_engine_order(self, by_word):
        """The engine keeps its own answer order (sorted), and weights must line up with it, as the app's do."""
        return [by_word[w] for w in self.eng.answers]

    def brute(self, opener, weights):
        from wordle_coach.engine import score_guess
        groups = {}
        for w, wt in zip(self.eng.answers, weights):
            groups.setdefault(score_guess(opener, w), []).append(wt)
        return sum(max(g) for g in groups.values()) / sum(weights)

    def test_equal_weights_is_groups_over_answers(self):
        from wordle_coach.engine import score_guess
        out = openers.win_by_two(self.eng, ["crane", "slate"])
        for opener in ("crane", "slate"):
            groups = {score_guess(opener, w) for w in self.WORDS}
            self.assertAlmostEqual(out[opener.upper()], len(groups) / len(self.WORDS))

    def test_weights_change_the_answer_and_match_brute_force(self):
        weights = self.weights_for_engine_order(dict(zip(self.WORDS, [1.0, 0.2, 3.0, 0.5, 0.1, 2.0, 0.7])))
        out = openers.win_by_two(self.eng, ["trace", "irate", "plane"], weights)
        for opener in ("trace", "irate", "plane"):
            self.assertAlmostEqual(out[opener.upper()], self.brute(opener, weights))

    def test_a_word_that_splits_nothing_gives_only_the_top_answer(self):
        out = openers.win_by_two(self.eng, ["zzzzz"], self.weights_for_engine_order(dict(zip(self.WORDS, [1, 1, 1, 5, 1, 1, 1]))))
        self.assertAlmostEqual(out["ZZZZZ"], 5 / 11)


class ReplayDetails(unittest.TestCase):
    """Games lost, longest game and the guess-count breakdown saved with each replayed opener."""

    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "r.json"

    def run_of(self, avgs, details=None, n=100):
        r = {"date": "2026-11-16", "n_answers": n, "hard_mode": True, "mode": "exact", "knowledge": "on", "bot_list": True,
             "averages": avgs}
        if details is not None:
            r["details"] = details
        return r

    def test_details_from_steps(self):
        d = openers.details_from_steps({2: 3, 3: 50, 4: 40, 6: 4, 7: 2, 8: 1})
        self.assertEqual(d["lost"], 3)                 # needed more than 6 guesses
        self.assertEqual(d["worst"], 8)
        self.assertEqual(d["dist"], {"2": 3, "3": 50, "4": 40, "6": 4, "7": 2, "8": 1})
        self.assertEqual(sum(d["dist"].values()), 100)
        self.assertEqual(openers.details_from_steps({}), {"lost": 0, "worst": 0, "dist": {}})

    def test_details_are_saved_loaded_and_cleaned(self):
        det = {"salet": openers.details_from_steps({3: 60, 4: 40})}
        openers.record_replay(self.run_of({"salet": 3.4}, det), self.path)
        run = openers.load_replays(self.path)[0]
        self.assertEqual(run["details"]["SALET"], {"lost": 0, "worst": 4, "dist": {"3": 60, "4": 40}})

    def test_damaged_or_foreign_details_are_dropped(self):
        bad = {"salet": {"lost": "x", "worst": 4, "dist": {"3": 1}},          # lost is not a number
               "crane": {"lost": 0, "worst": 99, "dist": {"3": 1}},           # impossible longest game
               "slate": {"lost": 0, "worst": 4, "dist": "oops"},
               "least": {"lost": 0, "worst": 4, "dist": {"3": 100}},
               "zzzzz": {"lost": 0, "worst": 4, "dist": {"3": 100}}}          # not in the averages
        openers.record_replay(self.run_of({"salet": 3.4, "crane": 3.5, "slate": 3.4, "least": 3.4}, bad), self.path)
        self.assertEqual(list(openers.load_replays(self.path)[0]["details"]), ["LEAST"])

    def test_a_run_without_details_still_loads(self):
        openers.record_replay(self.run_of({"salet": 3.4}), self.path)
        self.assertEqual(openers.load_replays(self.path)[0]["details"], {})

    def test_merging_keeps_old_details_and_replaces_retested_ones(self):
        old = {"salet": openers.details_from_steps({3: 100}), "crane": openers.details_from_steps({4: 100})}
        openers.record_replay(self.run_of({"salet": 3.4, "crane": 3.5}, old), self.path)
        new = {"salet": openers.details_from_steps({4: 100})}                   # SALET played again, CRANE untouched
        self.assertEqual(openers.record_replay(self.run_of({"salet": 3.6, "least": 3.7}, new), self.path), "merged")
        det = openers.load_replays(self.path)[0]["details"]
        self.assertEqual(det["SALET"]["dist"], {"4": 100})                      # the new figures
        self.assertEqual(det["CRANE"]["dist"], {"4": 100})                      # kept
        self.assertNotIn("LEAST", det)                                          # tested without details
        # a word tested again WITHOUT details must not keep stale ones from an older run
        openers.record_replay(self.run_of({"crane": 3.55}), self.path)
        self.assertNotIn("CRANE", openers.load_replays(self.path)[0]["details"])


if __name__ == "__main__":
    unittest.main()
