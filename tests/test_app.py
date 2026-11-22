"""Tests for the Flask API. Updaters are faked, so nothing touches the network or your data files."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
import app as webapp
from slowmark import slow

CLIENT = webapp.app.test_client()
IGHT = [{"word": "light", "pattern": "-gggg"}]


def post(path, body=None):
    r = CLIENT.post(path, json={} if body is None else body)
    return r.status_code, r.get_json()


class Pages(unittest.TestCase):
    def test_page_and_static_files(self):
        for path in ("/", "/static/app.js", "/static/style.css"):
            with CLIENT.get(path) as response:
                self.assertEqual(response.status_code, 200, path)

    def test_status(self):
        data = CLIENT.get("/api/status").get_json()
        self.assertGreater(data["answers"], 2000)        # (not an exact count: "Apply" on a list update changes it)
        self.assertGreater(data["guesses"], data["answers"])


class Analyse(unittest.TestCase):
    def test_opening(self):
        code, d = post("/api/analyse", {"history": [], "opener": "information"})
        self.assertEqual(code, 200)
        self.assertEqual(d["n"], CLIENT.get("/api/status").get_json()["answers"])
        self.assertEqual(d["likelihood"]["counts"]["likely"], d["n"])
        self.assertIsNotNone(d["options"])
        self.assertIsNone(d["options"]["expected"])
        self.assertTrue(d["explain"]["simple"] and d["explain"]["technical"])

    def test_small_position_has_expected_guesses(self):
        code, d = post("/api/analyse", {"history": IGHT, "new_words": False})
        self.assertEqual(code, 200)
        self.assertEqual(d["n"], 8)
        self.assertEqual(d["options"]["explain"]["pick"], "filler")
        self.assertEqual(set(d["options"]["expected"]), {d["options"]["guess"]["word"], d["options"]["filler"]["word"]})
        self.assertEqual(d["best"]["word"], d["options"]["best"])

    def test_single_word_left_has_no_options_panel(self):
        answer = webapp.get_engine(False).answers[100]
        history = []
        for _ in range(6):
            code, d = post("/api/analyse", {"history": history})
            self.assertEqual(code, 200)
            if d["n"] == 1:
                self.assertIsNone(d["options"])
                return
            from wordle_coach.engine import score_guess
            guess = d["best"]["word"].lower()
            pattern = "".join("-yg"[(score_guess(guess, answer) // 3 ** i) % 3] for i in range(5))
            history.append({"word": guess, "pattern": pattern})
        self.fail("never isolated the answer")

    def test_errors_are_400_with_a_message(self):
        for body in ({"history": [{"word": "zzzzz", "pattern": "-----"}]},
                     {"history": [{"word": "slate", "pattern": "gg"}]},
                     {"history": [{"word": "sl", "pattern": "-----"}]}):
            code, d = post("/api/analyse", body)
            self.assertEqual(code, 400, body)
            self.assertTrue(d["error"])

    def test_contradiction_is_reported(self):
        code, d = post("/api/analyse", {"history": [{"word": "slate", "pattern": "ggggg"}, {"word": "crane", "pattern": "ggggg"}]})
        self.assertEqual(code, 200)
        self.assertTrue(d["contradiction"])

    def test_hard_mode_flag(self):
        code, d = post("/api/analyse", {"history": IGHT, "hard_mode": True})
        self.assertEqual(code, 200)
        self.assertTrue(d["best"]["word"].endswith("IGHT"))


class Protection(unittest.TestCase):
    def test_non_json_posts_are_refused(self):
        r = CLIENT.post("/api/words/check", data="{}", headers={"Content-Type": "text/plain"})
        self.assertEqual(r.status_code, 415)
        self.assertEqual(CLIENT.post("/api/analyse", data="x=1", headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code, 415)

    def test_foreign_host_names_are_refused(self):
        self.assertEqual(CLIENT.get("/api/status", headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(CLIENT.get("/api/status", headers={"Host": "localhost:5000"}).status_code, 200)

    def test_bad_request_bodies_get_400_not_500(self):
        for body in ([], "x", {"history": "nope"}, {"history": [{"word": 5, "pattern": "-----"}]},
                     {"history": [{"word": "slate", "pattern": None}]}, {"history": [{"word": "slate", "pattern": 243}]},
                     {"history": [], "pool": [1]}, {"history": [], "top": "many"}, {"history": [{"word": "slate", "pattern": "-----"}] * 13}):
            self.assertEqual(post("/api/analyse", body)[0], 400, body)
        self.assertEqual(post("/api/compare", {"history": [], "word": 5})[0], 400)
        self.assertEqual(post("/api/compare", {"history": []})[0], 400)

    def test_padded_words_and_extreme_top_are_fine(self):
        self.assertEqual(post("/api/compare", {"history": [], "word": " Slate "})[0], 200)
        code, d = post("/api/analyse", {"history": [], "top": 0})
        self.assertEqual((code, len(d["top"])), (200, 1))
        code, d = post("/api/analyse", {"history": [], "top": 10**6})
        self.assertEqual((code, len(d["top"])), (200, 50))


class UsedWeight(unittest.TestCase):
    def test_validation(self):
        for bad in (2, -0.1, "x", True, None, [1]):
            self.assertEqual(post("/api/analyse", {"history": [], "used_weight": bad})[0], 400, bad)
        for good in (0, 0.1, 1, 1.0):
            self.assertEqual(post("/api/analyse", {"history": [], "used_weight": good})[0], 200, good)

    def test_weighting_rule_out_and_equal_with_fake_history(self):
        from unittest import mock
        used = set(webapp.get_engine(False).answers[:300])
        with mock.patch.object(webapp, "used_answers", return_value=used):
            code, less = post("/api/analyse", {"history": [], "used_weight": 0.1})
            _, same = post("/api/analyse", {"history": [], "used_weight": 1})
            _, gone = post("/api/analyse", {"history": [], "used_weight": 0})
            _, gone2 = post("/api/analyse", {"history": [], "exclude_used": True})
        self.assertEqual(code, 200)
        self.assertTrue(less["weighted"])
        self.assertFalse(same["weighted"])
        self.assertEqual(less["n"], same["n"])                         # less likely, not removed
        self.assertFalse(gone["weighted"])                             # rule-out uses the engine without those words
        self.assertEqual(gone["n"], gone2["n"])
        webapp._engines.pop(True, None)                                # (that engine was built from the real, empty history)
        self.assertNotEqual(less["bits_remaining"], same["bits_remaining"])
        self.assertIn("less weight", " ".join(less["explain"]["technical"]))

    def test_without_past_answers_nothing_changes(self):
        from unittest import mock
        with mock.patch.object(webapp, "used_answers", return_value=set()):
            _, d = post("/api/analyse", {"history": [], "used_weight": 0.1})
        self.assertFalse(d["weighted"])


def solo_position():
    """A history after which exactly one answer is left, and that answer."""
    from wordle_coach.engine import score_guess
    from wordle_coach.words import load_lists
    eng = webapp.get_engine(False)
    answer = load_lists(include_past=False)[0][400]       # a word from the original NYT list (stable as extra words are added)
    history = []
    for _ in range(6):
        an = eng.analyse(history)
        if an.n == 1:
            return history, answer
        word = an.best.word
        history.append((word, score_guess(word, answer)))
    raise AssertionError("did not isolate the answer")


def api_history(history):
    return [{"word": w, "pattern": "".join("-yg"[(c // 3 ** i) % 3] for i in range(5))} for w, c in history]


class RuleOutFallback(unittest.TestCase):
    def test_a_used_answer_is_still_found_in_rule_out_mode(self):
        from unittest import mock
        from wordle_coach.engine import WordleEngine
        history, answer = solo_position()
        full = webapp.get_engine(False)
        trimmed = WordleEngine([a for a in full.answers if a != answer], full.guesses)
        engines = {False: full, True: trimmed}
        with mock.patch.object(webapp, "get_engine", lambda exclude: engines[bool(exclude)]), \
             mock.patch.object(webapp, "used_answers", return_value={answer}):
            code, d = post("/api/analyse", {"history": api_history(history), "used_weight": 0})
            code2, c = post("/api/compare", {"history": api_history(history), "word": answer, "used_weight": 0})
        self.assertEqual(code, 200)
        self.assertEqual(d["pool_used"], "answers")                       # not widened to the whole dictionary
        self.assertEqual(d["best"]["word"], answer.upper())
        self.assertIn("used before", d["note"])
        self.assertNotIn("out of date", d["note"])
        self.assertEqual(code2, 200)
        self.assertIn("used before", c["note"])


class FocusWord(unittest.TestCase):
    def test_explaining_a_word_from_the_top_list(self):
        code, base = post("/api/analyse", {"history": [], "top": 10})
        pick = base["best"]["word"]
        other = base["top"][3]["word"]
        code, d = post("/api/analyse", {"history": [], "top": 10, "focus": other.lower()})
        self.assertEqual(code, 200)
        self.assertEqual(d["focus"]["stats"]["word"], other)
        self.assertEqual(d["focus"]["pick"], pick)
        self.assertEqual(d["best"]["word"], pick)                          # the coach's pick itself is unchanged
        self.assertIn(other, " ".join(d["explain"]["technical"]) + " ".join(d["explain"]["simple"]))
        self.assertNotEqual(d["explain"], base["explain"])
        self.assertEqual(d["outcomes"]["total_groups"], post("/api/compare", {"history": [], "word": other})[1]["outcomes"]["total_groups"])

    @slow
    def test_focus_on_the_pick_unknown_or_illegal_words_is_ignored(self):
        _, base = post("/api/analyse", {"history": [], "top": 5})
        self.assertIsNone(post("/api/analyse", {"history": [], "focus": base["best"]["word"]})[1]["focus"])
        self.assertIsNone(post("/api/analyse", {"history": [], "focus": "qqqqq"})[1]["focus"])
        self.assertIsNone(post("/api/analyse", {"history": [], "focus": ""})[1]["focus"])
        self.assertEqual(post("/api/analyse", {"history": [], "focus": 5})[0], 400)
        hist = [{"word": "slate", "pattern": "g----"}]
        self.assertIsNone(post("/api/analyse", {"history": hist, "hard_mode": True, "focus": "crony"})[1]["focus"])   # must start with S
        self.assertIsNotNone(post("/api/analyse", {"history": hist, "hard_mode": False, "focus": "crony"})[1]["focus"])

    def test_top_size_and_huge_numbers(self):
        self.assertEqual(len(post("/api/analyse", {"history": [], "top": 50})[1]["top"]), 50)
        r = CLIENT.post("/api/analyse", data='{"history": [], "top": 1e999}', headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 400)


class RealOnly(unittest.TestCase):
    def test_api_flag(self):
        code, d = post("/api/analyse", {"history": [], "real_only": True})
        self.assertEqual(code, 200)
        self.assertTrue(all(t["is_candidate"] for t in d["top"]))
        self.assertTrue(d["best"]["is_candidate"])
        code, d = post("/api/analyse", {"history": []})
        self.assertFalse(d["best"]["is_candidate"])


class Compare(unittest.TestCase):
    def test_compare_small_position(self):
        code, d = post("/api/compare", {"history": IGHT, "word": "night"})
        self.assertEqual(code, 200)
        self.assertIn("NIGHT", d["expected"])
        self.assertTrue(d["explain"]["verdict"])

    def test_compare_opening_has_no_expected(self):
        code, d = post("/api/compare", {"history": [], "word": "tarps"})
        self.assertEqual(code, 200)
        self.assertIsNone(d["expected"])

    def test_hard_mode_violation_reported(self):
        code, d = post("/api/compare", {"history": [{"word": "crane", "pattern": "g-y--"}], "word": "slate", "hard_mode": True})
        self.assertEqual(code, 200)
        self.assertIn("1st letter must be C", d["violation"])

    def test_unknown_word_400(self):
        self.assertEqual(post("/api/compare", {"history": [], "word": "qqqqq"})[0], 400)


class WordListEndpoints(unittest.TestCase):
    def setUp(self):
        self._saved = (webapp.updater.check_updates, webapp.updater.apply_updates, webapp.updater.sync_nyt_past_answers)

    def tearDown(self):
        webapp.updater.check_updates, webapp.updater.apply_updates, webapp.updater.sync_nyt_past_answers = self._saved
        webapp._pending_update = {}

    def test_check_then_apply_uses_pending_lists(self):
        calls = {}
        webapp.updater.check_updates = lambda: ({"has_changes": True, "lists": {}}, {"answers": ["crane"]})
        webapp.updater.apply_updates = lambda pending: calls.setdefault("pending", pending) and {"applied": ["answers"]}
        self.assertEqual(post("/api/words/check")[1]["has_changes"], True)
        code, d = post("/api/words/apply")
        self.assertEqual(d["applied"], ["answers"])
        self.assertEqual(calls["pending"], {"answers": ["crane"]})
        self.assertEqual(webapp._pending_update, {})

    def test_nyt_sync_passes_result_through(self):
        webapp.updater.sync_nyt_past_answers = lambda max_requests: {"fetched": 0, "remaining": 5, "total_known": 0, "error": "offline"}
        code, d = post("/api/words/nyt-sync")
        self.assertEqual(d["error"], "offline")


class TopRowsShowPastAnswers(unittest.TestCase):
    def test_each_top_row_says_where_the_word_stands_with_the_nyt(self):
        code, d = post("/api/analyse", {"history": [], "opener": "information"})
        self.assertEqual(code, 200)
        for row in d["top"]:
            self.assertIn(row["status"], ("used", "listed", "bot", "new"))
            self.assertIn("last_used", row)
            self.assertIn("p_win", row)
            if row["status"] == "used":
                self.assertRegex(row["last_used"], r"^\d{4}-\d{2}-\d{2}$")


if __name__ == "__main__":
    unittest.main()


class TestedOpener(unittest.TestCase):
    """The opening word and the tested-openers table come from the saved Hard Mode replay (data/opener_replay.json)."""

    def setUp(self):
        n = len(webapp.get_engine(False).answers)
        det = lambda lost, worst: {"lost": lost, "worst": worst, "dist": {"3": 100, "4": 50}}
        self.run = {"date": "2026-11-17", "n_answers": n, "hard_mode": True, "knowledge": "on", "exact": True, "bot_list": True,
                    "averages": {"TARPS": 3.56, "TARSE": 3.54, "RAISE": 3.59},
                    "details": {"TARPS": det(2, 7), "TARSE": det(8, 7), "RAISE": det(15, 8)}}
        self.runs = [self.run]
        self._orig = webapp.load_replays
        webapp.load_replays = lambda *a, **k: self.runs

    def tearDown(self):
        webapp.load_replays = self._orig

    def test_best_average_is_the_default_on_a_blank_board(self):
        code, d = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertEqual((code, d["best"]["word"]), (200, "TARSE"))
        self.assertEqual(d["tested_opener"]["word"], "TARSE")
        self.assertTrue(any("Opening word chosen by testing" in x for x in d["explain"]["simple"]))
        self.assertIn("lost 8 of them", " ".join(d["explain"]["simple"]))
        self.assertIsNone(d["options"])               # the real-guess-or-filler panel would contradict the headline

    def test_safest_picks_fewest_losses(self):
        code, d = post("/api/analyse", {"history": [], "hard_mode": True, "opener": "safest"})
        self.assertEqual(d["best"]["word"], "TARPS")
        self.assertIn("fewest lost games", " ".join(d["explain"]["simple"]))

    def test_normal_mode_uses_the_best_hard_mode_average_and_says_so(self):
        for opener in ("tested", "safest"):
            _, d = post("/api/analyse", {"history": [], "hard_mode": False, "opener": opener})
            self.assertEqual(d["best"]["word"], "TARSE")
            self.assertIn("No normal-mode test has been saved", " ".join(d["explain"]["simple"]))

    def _add_normal_run(self):
        det = lambda lost, worst: {"lost": lost, "worst": worst, "dist": {"3": 120, "4": 30}}
        normal = {**self.run, "hard_mode": False, "averages": {"TARPS": 3.40, "TARSE": 3.45, "RAISE": 3.38},
                  "details": {"TARPS": det(0, 6), "TARSE": det(4, 7), "RAISE": det(9, 7)}}
        self.runs.append(normal)                      # older than the Hard Mode run in the list, as when it was recorded first
        return normal

    def test_a_saved_normal_mode_run_is_used_when_hard_mode_is_off(self):
        self._add_normal_run()
        for opener, word in (("tested", "RAISE"), ("safest", "TARPS")):
            _, d = post("/api/analyse", {"history": [], "hard_mode": False, "opener": opener})
            self.assertEqual(d["best"]["word"], word)
            info = d["tested_opener"]
            self.assertFalse(info["fallback"])
            text = " ".join(d["explain"]["simple"])
            self.assertIn("in normal mode", text)
            self.assertNotIn("No normal-mode test", text)
        _, d = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertEqual(d["best"]["word"], "TARSE")                # Hard Mode still reads its own run
        self.assertIn("in Hard Mode", " ".join(d["explain"]["simple"]))

    def test_the_table_follows_the_hard_mode_setting(self):
        self._add_normal_run()
        _, hard = post("/api/openers", {"hard_mode": True})
        _, normal = post("/api/openers", {"hard_mode": False})
        self.assertEqual((hard["run_hard"], hard["fallback"], hard["best"]), (True, False, "TARSE"))
        self.assertEqual((normal["run_hard"], normal["fallback"], normal["best"], normal["safest"]), (False, False, "RAISE", "TARPS"))
        self.assertEqual([r["word"] for r in normal["rows"]], ["RAISE", "TARPS", "TARSE"])

    def test_normal_mode_without_a_normal_run_shows_the_hard_table_flagged(self):
        _, d = post("/api/openers", {"hard_mode": False})
        self.assertEqual((d["run_hard"], d["fallback"]), (True, True))

    def test_hard_mode_with_only_a_normal_run_has_no_table(self):
        self.runs[:] = [{**self.run, "hard_mode": False}]
        _, d = post("/api/openers", {"hard_mode": True})
        self.assertFalse(d["available"])
        _, d = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertNotIn("tested_opener", d)

    def test_words_saved_without_details_still_give_a_best_average_opener(self):
        del self.run["details"]
        _, d = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertEqual(d["best"]["word"], "TARSE")
        self.assertNotIn("lost", " ".join(d["explain"]["simple"]))
        _, d = post("/api/analyse", {"history": [], "hard_mode": True, "opener": "safest"})
        self.assertEqual(d["best"]["word"], "TARSE")           # nothing to judge by: falls back to the best average

    def test_information_choice_ignores_the_replay(self):
        _, d = post("/api/analyse", {"history": [], "hard_mode": True, "opener": "information"})
        self.assertNotIn("tested_opener", d)
        self.assertIsNotNone(d["options"])

    def test_not_used_once_a_guess_is_in(self):
        _, d = post("/api/analyse", {"history": IGHT, "hard_mode": True})
        self.assertNotIn("tested_opener", d)

    def test_no_saved_replay_keeps_the_information_pick(self):
        self.runs.clear()
        _, d = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertNotIn("tested_opener", d)

    def test_a_replay_from_an_older_answer_count_still_picks_the_opener(self):
        self.run["n_answers"] -= 5
        _, d = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertEqual(d["tested_opener"]["word"], "TARSE")

    def test_real_guesses_only_skips_a_filler_opener(self):
        _, d = post("/api/analyse", {"history": [], "hard_mode": True, "opener": "safest", "real_only": True})
        self.assertNotIn("tested_opener", d)          # TARPS cannot be the answer, so the information pick is kept
        self.assertNotEqual(d["best"]["word"], "TARPS")

    def test_clicked_top_word_still_works_with_a_tested_headline(self):
        _, d = post("/api/analyse", {"history": [], "hard_mode": True, "focus": "raise"})
        self.assertEqual(d["focus"]["pick"], "TARSE")
        self.assertEqual(d["focus"]["stats"]["word"], "RAISE")

    def test_bad_opener_setting_is_rejected(self):
        code, d = post("/api/analyse", {"history": [], "opener": "fastest"})
        self.assertEqual(code, 400)

    def test_openers_endpoint_is_one_table_with_every_column(self):
        code, d = post("/api/openers", {"hard_mode": True})
        self.assertTrue(d["available"])
        self.assertEqual((d["best"], d["safest"], d["fallback"]), ("TARSE", "TARPS", False))
        self.assertEqual([r["word"] for r in d["rows"]], ["TARSE", "TARPS", "RAISE"])
        first = d["rows"][0]
        self.assertEqual((first["lost"], first["worst"], first["gap"]), (8, 7, 0))
        self.assertEqual(first["dist"], {"3": 100, "4": 50})
        self.assertAlmostEqual(d["rows"][1]["gap"], 0.02, places=6)
        for key in ("win2", "win2_equal"):
            self.assertTrue(0 < first[key] < 1)
        self.assertEqual((d["date"], d["bot_list"], d["exact"]), ("2026-11-17", True, True))

    def test_normal_mode_shows_the_same_hard_mode_table_with_a_note_flag(self):
        _, d = post("/api/openers", {"hard_mode": False})
        self.assertTrue(d["available"] and d["fallback"])
        self.assertEqual(d["best"], "TARSE")

    def test_endpoint_hidden_without_a_replay_or_for_any_word_pool(self):
        _, d = post("/api/openers", {"hard_mode": True, "pool": "all"})
        self.assertFalse(d["available"])
        self.runs.clear()
        _, d = post("/api/openers", {"hard_mode": True})
        self.assertFalse(d["available"])

    def test_an_older_answer_count_still_shows_win_by_two_and_says_how_many_answers(self):
        n = self.run["n_answers"]
        self.run["n_answers"] = n - 7
        _, d = post("/api/openers", {"hard_mode": True})
        self.assertEqual((d["n"], d["win2_n"]), (n - 7, n))
        self.assertTrue(all(isinstance(r["win2"], float) for r in d["rows"]))

    def test_older_words_without_details_show_blank_lost_and_longest(self):
        del self.run["details"]["RAISE"]
        _, d = post("/api/openers", {"hard_mode": True})
        raise_ = [r for r in d["rows"] if r["word"] == "RAISE"][0]
        self.assertEqual((raise_["lost"], raise_["worst"], raise_["dist"]), (None, None, None))


class NewWords(unittest.TestCase):
    """Words on no NYT list (e.g. MOXIE) count as possible but unlikely answers once the colours narrow things down."""

    def test_new_words_are_added_and_can_be_switched_off(self):
        _, on = post("/api/analyse", {"history": IGHT})
        _, off = post("/api/analyse", {"history": IGHT, "new_words": False})
        self.assertEqual(off["n"], 8)
        self.assertGreater(on["n"], off["n"])
        self.assertEqual(on["n_known"], 8)
        self.assertTrue(any("new words" in line for line in on["explain"]["simple"]))
        self.assertFalse(any("new words" in line for line in off["explain"]["simple"]))

    def test_the_moxie_game(self):
        game = [{"word": "salet", "pattern": "---y-"}, {"word": "drone", "pattern": "--y-g"},
                {"word": "coupe", "pattern": "-g--g"}]
        _, d = post("/api/analyse", {"history": game, "hard_mode": True})
        words = [e["word"] for tier in d["likelihood"]["groups"].values() for e in tier]
        self.assertIn("MOXIE", words)
        _, d = post("/api/analyse", {"history": game + [{"word": "movie", "pattern": "gg-gg"}], "hard_mode": True})
        self.assertEqual(d["best"]["word"], "MOXIE")             # not MOBIE, which is no real word

    def test_wide_pool_ignores_the_setting(self):
        _, a = post("/api/analyse", {"history": IGHT, "pool": "all"})
        _, b = post("/api/analyse", {"history": IGHT, "pool": "all", "new_words": False})
        self.assertEqual(a["n"], b["n"])


class ObviousWin(unittest.TestCase):
    def test_no_filler_comparison_when_the_best_guess_is_very_likely_the_answer(self):
        _, d = post("/api/analyse", {"history": [{"word": "salet", "pattern": "xxxyx"}, {"word": "drone", "pattern": "xxyxg"},
                                                  {"word": "coupe", "pattern": "xgxxg"}, {"word": "movie", "pattern": "ggxgg"}],
                                     "hard_mode": True, "used_weight": 0.1, "used_by_age": True})
        self.assertIsNone(d["options"])                 # only a handful of words left and one is the clear favourite
        _, e = post("/api/analyse", {"history": [{"word": "salet", "pattern": "xxxyx"}], "hard_mode": True})
        self.assertIsNotNone(e["options"])              # a wide-open position still compares real guess and filler


class OddsInResponse(unittest.TestCase):
    def test_odds_appear_once_few_words_are_left(self):
        game = [{"word": "salet", "pattern": "xxxyx"}, {"word": "drone", "pattern": "xxyxg"}, {"word": "coupe", "pattern": "xgxxg"}]
        _, d = post("/api/analyse", {"history": game, "hard_mode": True, "used_weight": 0.1, "used_by_age": True})
        self.assertIsNotNone(d["odds"])
        self.assertEqual(d["odds"]["turn"], 4)
        self.assertIn("4", d["odds"]["by"])
        _, early = post("/api/analyse", {"history": [], "hard_mode": True})
        self.assertIsNone(early["odds"])

    def test_the_new_word_wording_reads_properly(self):
        game = [{"word": "salet", "pattern": "xxxyx"}]
        _, d = post("/api/analyse", {"history": game, "hard_mode": True, "used_weight": 0.1, "used_by_age": True})
        lines = " ".join(d["explain"]["simple"])
        self.assertIn("are new words, meaning they are not on any NYT list", lines)


class MisclickedColour(unittest.TestCase):
    GAME = [{"word": "salet", "pattern": "---y-"}, {"word": "drone", "pattern": "--y-g"},
            {"word": "voice", "pattern": "-gy-g"}, {"word": "homie", "pattern": "-gyyg"}]

    def test_a_single_wrong_tile_is_found_and_offered_as_a_fix(self):
        code, d = post("/api/analyse", {"history": self.GAME, "hard_mode": True})
        self.assertEqual(code, 200)
        self.assertTrue(d["contradiction"])
        fixes = d["fixes"]
        self.assertTrue(fixes)
        top = fixes[0]                                     # the real answer was MOXIE: the I in HOMIE should be green
        self.assertEqual((top["guess"], top["position"], top["was"], top["now"]), (3, 3, "y", "g"))
        self.assertIn("MOXIE", top["examples"])

    def test_no_fixes_when_the_colours_are_fine(self):
        _, d = post("/api/analyse", {"history": self.GAME[:3], "hard_mode": True})
        self.assertFalse(d["contradiction"])
        self.assertIsNone(d["fixes"])


class WordProfile(unittest.TestCase):
    def test_the_suggested_word_comes_with_how_common_it_is_and_its_nyt_status(self):
        _, d = post("/api/analyse", {"history": [{"word": "salet", "pattern": "xxxyx"}], "hard_mode": True})
        pr = d["profile"]
        self.assertIn(pr["status"], ("listed", "used", "new", "bot"))
        self.assertIn("zipf", pr)
        self.assertIn("last_used", pr)


class BotSolutionWords(unittest.TestCase):
    def test_words_seen_in_the_bots_list_count_as_possible_answers(self):
        from wordle_coach import words as W
        answers, guesses = W.load_lists()
        for w in ("rangy", "fakir", "cadre"):
            self.assertIn(w, answers)
            self.assertIn(w, guesses)
        self.assertNotIn("raced", W.bot_solutions())

    def test_the_original_lists_for_opener_tests_are_unchanged(self):
        from wordle_coach import words as W
        answers, _ = W.load_lists(include_past=False)
        self.assertNotIn("rangy", answers)


class NewWordSentence(unittest.TestCase):
    def test_a_single_new_word_reads_correctly(self):
        _, d = post("/api/analyse", {"history": [{"word": "tarps", "pattern": "-gy--"}, {"word": "rayon", "pattern": "ggy-y"}], "hard_mode": True})
        first = d["explain"]["simple"][0]
        self.assertIn("is a new word, meaning it is not on any NYT list", first)
        self.assertNotIn("are new words", first)


class PlayoutCheck(unittest.TestCase):
    """The on-request "Check by play-out" feature (slow, so these tests keep the word list tiny)."""
    HISTORY = [{"word": "salet", "pattern": "-y---"}]

    def test_offered_only_when_the_table_is_ordered_by_information(self):
        blank = post("/api/analyse", {"history": []})[1]
        self.assertFalse(blank["playout_available"])
        early = post("/api/analyse", {"history": self.HISTORY})[1]
        self.assertTrue(early["playout_available"])
        late = post("/api/analyse", {"history": [{"word": "light", "pattern": "-gggg"}]})[1]
        self.assertFalse(late["playout_available"])

    def test_needs_a_guess_first(self):
        code, d = post("/api/playout", {"history": []})
        self.assertEqual(code, 400)
        self.assertIn("first guess", d["error"])

    def test_small_position_says_it_is_already_ranked(self):
        code, d = post("/api/playout", {"history": [{"word": "light", "pattern": "-gggg"}]})
        self.assertEqual(code, 200)
        self.assertTrue(d["already"])

    def test_ranks_words_by_average_guesses(self):
        old = webapp.PLAYOUT_WORDS
        webapp.PLAYOUT_WORDS = 3
        try:
            code, d = post("/api/playout", {"history": self.HISTORY})
        finally:
            webapp.PLAYOUT_WORDS = old
        self.assertEqual(code, 200)
        self.assertEqual(d["checked"], 3)
        exp = [r["expected"] for r in d["rows"]]
        self.assertEqual(exp, sorted(exp))
        self.assertEqual(d["best"], d["rows"][0]["word"])
        self.assertGreaterEqual(d["gain"], 0)
        self.assertIn(d["info_pick"], [r["word"] for r in d["rows"]])

    def test_play_out_engine_follows_the_engine_that_answered(self):
        source = webapp.get_engine(False)
        first = webapp._playout_engine(source)
        self.assertIs(first, webapp._playout_engine(source))          # kept between checks
        self.assertEqual(first.answers, source.answers)                # same word lists, so the two always agree
        other = webapp.WordleEngine(source.answers[:50], source.guesses)
        self.assertIsNot(first, webapp._playout_engine(other))        # a changed engine gets its own fresh copy

    def test_only_one_check_runs_at_a_time(self):
        self.assertTrue(webapp._po_lock.acquire(blocking=False))
        try:
            code, d = post("/api/playout", {"history": self.HISTORY})
        finally:
            webapp._po_lock.release()
        self.assertEqual(code, 409)
        self.assertIn("still running", d["error"])


class DamagedOrMissingData(unittest.TestCase):
    """Problems with the data files give a clear message instead of a crash."""

    def _post_with(self, **patches):
        from unittest import mock
        with mock.patch.dict(webapp._engines, clear=True), mock.patch.object(webapp, "load_lists", **patches):
            return post("/api/analyse", {"history": []})

    def test_an_empty_answer_list_is_reported(self):
        code, d = self._post_with(return_value=([], ["crane", "slate"]))
        self.assertEqual(code, 400)
        self.assertIn("looks damaged", d["error"])

    def test_a_missing_data_file_is_reported(self):
        code, d = self._post_with(side_effect=FileNotFoundError("data/answers.txt is missing."))
        self.assertEqual(code, 500)
        self.assertIn("missing", d["error"])


class ReadingHistoryFiles(unittest.TestCase):
    def test_odd_history_files_are_cleaned_or_ignored(self):
        import json, tempfile
        from wordle_coach import words
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "nyt_past_answers.json"
            path.write_text(json.dumps({"2026-01-01": " Moxie ", "2026-01-02": "toolong", "2026-01-03": None, "2026-01-04": 7,
                                         "2026-01-05": "crane"}), encoding="utf-8")
            self.assertEqual(words.past_answers(folder), {"2026-01-01": "moxie", "2026-01-05": "crane"})
            self.assertEqual(words.used_answers(folder), {"moxie", "crane"})
            path.write_text("[1, 2]", encoding="utf-8")              # valid JSON, but not a {day: word} object
            self.assertEqual(words.used_answers(folder), set())
            self.assertEqual(words.read_json(folder, "fallback"), "fallback")      # a folder can't be read as a file


class SharedConstants(unittest.TestCase):
    """The page's own copies of a few numbers must match the ones the server uses."""

    def test_page_and_server_agree(self):
        import re
        from wordle_coach.engine import LONG_SHOT_CHANCE
        js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
        self.assertEqual(float(re.search(r"const LONG_SHOT = ([0-9.]+);", js).group(1)), LONG_SHOT_CHANCE)
        self.assertEqual(int(re.search(r"const MAX_GUESSES = (\d+);", js).group(1)), webapp.MAX_GUESSES)


class VerdictLimits(unittest.TestCase):
    def test_a_gap_in_bits_is_judged_more_strictly_than_the_same_gap_in_guesses(self):
        from wordle_coach.explain import GRADE_LIMITS_BITS, _grade
        self.assertEqual(_grade(0.3)[1], "ok")                          # 0.3 of a guess: reasonable
        self.assertEqual(_grade(0.3, GRADE_LIMITS_BITS)[1], "weak")     # 0.3 of a bit: well behind
        self.assertEqual(_grade(0.0, GRADE_LIMITS_BITS)[1], "great")
