"""Updater tests use fake downloads - nothing here touches the internet or your real data files."""
import itertools
import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import needlists  # noqa: F401  (downloads the word lists first if they are missing)
from wordle_coach import updater
from wordle_coach.words import load_lists, used_answers


def make_data(tmp: Path, answers, guesses):
    (tmp / "answers.txt").write_text("\n".join(answers) + "\n")
    (tmp / "guesses.txt").write_text("\n".join(guesses) + "\n")


class ListUpdates(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.answers = [f"{c}aaaa" for c in "bcdefghijklmnopqrstuvwxyz"]          # 25 words
        self.guesses = self.answers + ["zzzza", "zzzzb", "zzzzc"]
        make_data(self.dir, self.answers, self.guesses)

    def tearDown(self):
        self._tmp.cleanup()

    def fake(self, answers, guesses):
        def fetch(url):
            return "\n".join(guesses if "wordle-list" in url else answers)
        return fetch

    def test_no_change(self):
        summary, pending = updater.check_updates(self.fake(self.answers, self.guesses), self.dir)
        self.assertFalse(summary["has_changes"])
        self.assertEqual(pending, {})

    def test_detects_added_and_removed(self):
        new_answers = self.answers[1:] + ["qqqqq"]            # drop one, add one
        new_guesses = self.guesses[1:] + ["qqqqq"]
        summary, pending = updater.check_updates(self.fake(new_answers, new_guesses), self.dir)
        self.assertTrue(summary["has_changes"])
        self.assertEqual(summary["lists"]["answers"]["added"], ["qqqqq"])
        self.assertEqual(summary["lists"]["answers"]["removed"], [self.answers[0]])

    def test_apply_backs_up_and_writes(self):
        new_answers = self.answers + ["qqqqq"]
        summary, pending = updater.check_updates(self.fake(new_answers, self.guesses), self.dir)
        result = updater.apply_updates(pending, self.dir)
        self.assertIn("answers", result["applied"])
        self.assertEqual(len(list((self.dir / "backups").glob("answers-*.txt"))), 1)
        answers, guesses = load_lists(self.dir)
        self.assertIn("qqqqq", answers)
        self.assertIn("qqqqq", guesses)                       # every answer is also a valid guess
        self.assertEqual(json.loads((self.dir / "meta.json").read_text())["answers"]["count"], 26)

    def test_rejects_garbage_download(self):
        html = "<html>Rate limit exceeded</html>\n" * 40
        summary, pending = updater.check_updates(lambda url: html, self.dir)
        self.assertEqual(pending, {})
        self.assertTrue(all(v["error"] for v in summary["lists"].values()))

    def test_rejects_suspiciously_short_list(self):
        summary, pending = updater.check_updates(self.fake(self.answers[:5], self.guesses[:5]), self.dir)
        self.assertEqual(pending, {})
        self.assertTrue(summary["lists"]["answers"]["error"])

    def test_network_failure_is_reported_not_raised(self):
        def boom(url):
            raise OSError("no internet")
        summary, pending = updater.check_updates(boom, self.dir)
        self.assertEqual(pending, {})
        self.assertIn("no internet", summary["lists"]["answers"]["error"])


class FilesAndSafety(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        make_data(self.dir, ["cigar", "rebut"], ["cigar", "rebut", "aahed"])

    def tearDown(self):
        self._tmp.cleanup()

    def test_apply_writes_every_answer_into_guesses_txt(self):
        updater.apply_updates({"guesses": ["aahed", "cigar", "rebut"], "answers": ["cigar", "rebut", "qqqqq"]}, self.dir)
        written = (self.dir / "guesses.txt").read_text().split()
        self.assertIn("qqqqq", written)                       # read the file itself, not load_lists() (which would add it anyway)

    def test_only_newest_backups_are_kept(self):
        backups = self.dir / "backups"
        backups.mkdir()
        for i in range(15):
            (backups / f"answers-20260101-0000{i:02d}.txt").write_text("x")
        updater.apply_updates({"answers": ["cigar", "rebut", "qqqqq"]}, self.dir)
        left = sorted(p.name for p in backups.glob("answers-*.txt"))
        self.assertEqual(len(left), 10)
        self.assertNotIn("answers-20260101-000000.txt", left)

    def test_damaged_history_file_is_set_aside_not_overwritten(self):
        (self.dir / "nyt_past_answers.json").write_text("{ this is not json")
        updater.sync_nyt_past_answers(lambda url: '{"solution": "cigar"}', self.dir, today=date(2021, 6, 21), sleep=lambda s: None)
        self.assertTrue(list(self.dir.glob("nyt_past_answers.damaged-*.json")))
        self.assertEqual(updater.read_json(self.dir / "nyt_past_answers.json", {})["2021-06-19"], "cigar")

    def test_bom_and_blank_lines_and_crlf_are_tolerated(self):
        (self.dir / "answers.txt").write_bytes(b"\xef\xbb\xbfcigar\r\n\r\nrebut\r\n")
        answers, _ = load_lists(self.dir)
        self.assertEqual(answers, ["cigar", "rebut"])         # the first word must survive the BOM

    def test_bom_in_the_past_answers_file(self):
        (self.dir / "nyt_past_answers.json").write_bytes(b"\xef\xbb\xbf" + b'{"2021-06-19": "cigar"}')
        self.assertEqual(used_answers(self.dir), {"cigar"})

    def test_missing_data_file_gives_a_clear_message(self):
        (self.dir / "answers.txt").unlink()
        with self.assertRaises(FileNotFoundError) as ctx:
            load_lists(self.dir)
        self.assertIn("start it again", str(ctx.exception))


class NytHistory(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        make_data(self.dir, ["cigar", "rebut"], ["cigar", "rebut", "aahed"])
        self.requested = []

    def tearDown(self):
        self._tmp.cleanup()

    def fetch(self, url):
        self.requested.append(url)
        d = url.rsplit("/", 1)[1].removesuffix(".json")
        if d == "2021-06-21":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return json.dumps({"solution": "rebut" if d.endswith("20") else "cigar"})

    def test_never_asks_for_today_or_future(self):
        updater.sync_nyt_past_answers(self.fetch, self.dir, today=date(2021, 6, 24), sleep=lambda s: None)
        asked = [u.rsplit("/", 1)[1].removesuffix(".json") for u in self.requested]
        self.assertEqual(asked, ["2021-06-19", "2021-06-20", "2021-06-21", "2021-06-22", "2021-06-23"])

    def test_batches_and_resumes(self):
        r1 = updater.sync_nyt_past_answers(self.fetch, self.dir, today=date(2021, 6, 24), max_requests=2, sleep=lambda s: None)
        self.assertEqual((r1["fetched"], r1["remaining"]), (2, 3))
        r2 = updater.sync_nyt_past_answers(self.fetch, self.dir, today=date(2021, 6, 24), max_requests=10, sleep=lambda s: None)
        self.assertEqual((r2["fetched"], r2["remaining"]), (3, 0))
        self.assertEqual(len(self.requested), 5)               # nothing asked for twice, even the 404 day
        self.assertEqual(r2["total_known"], 4)                 # the 404 day has no answer

    def test_a_run_of_not_found_days_is_an_error_and_is_not_recorded(self):
        def gone(url):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        r = updater.sync_nyt_past_answers(gone, self.dir, today=date(2021, 7, 30), sleep=lambda s: None)
        self.assertIn("not found", r["error"])
        self.assertEqual(r["total_known"], 0)
        again = updater.sync_nyt_past_answers(self.fetch, self.dir, today=date(2021, 6, 22), sleep=lambda s: None)
        self.assertIsNone(again["error"])                     # nothing was marked "no puzzle", so those days are asked for again
        self.assertGreaterEqual(again["fetched"], 3)

    def test_stops_on_error_and_keeps_progress(self):
        def flaky(url):
            if url.endswith("2021-06-21.json"):
                raise urllib.error.HTTPError(url, 503, "Unavailable", {}, None)
            return self.fetch(url)
        r = updater.sync_nyt_past_answers(flaky, self.dir, today=date(2021, 6, 24), sleep=lambda s: None)
        self.assertEqual(r["fetched"], 2)
        self.assertIn("503", r["error"])

    def test_used_answers_excluded(self):
        updater.sync_nyt_past_answers(self.fetch, self.dir, today=date(2021, 6, 22), sleep=lambda s: None)
        self.assertEqual(used_answers(self.dir), {"cigar", "rebut"})
        answers, guesses = load_lists(self.dir, exclude_used=True)
        self.assertEqual(answers, [])
        answers, guesses = load_lists(self.dir, exclude_used=False)
        self.assertEqual(answers, ["cigar", "rebut"])

class FirstRunDownload(unittest.TestCase):
    """The two word lists are not shipped; the first run downloads whichever are missing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        letters = "abcdefghijklmnopqrstuvwxyz"
        triples = ["".join(t) for t in itertools.product(letters, repeat=3)]
        self.answers = [t + "xy" for t in triples[:1200]]
        self.extra = [t + "qr" for t in triples[:5200]]
        self.sources = {updater.SOURCES["answers"]["url"]: "\n".join(self.answers) + "\n",
                        updater.SOURCES["guesses"]["url"]: "\n".join(self.extra) + "\n"}
        self.asked = []

    def tearDown(self):
        self.tmp.cleanup()

    def fetch(self, url):
        self.asked.append(url)
        return self.sources[url]

    def test_downloads_both_lists_and_guesses_include_every_answer(self):
        r = updater.download_missing_lists(self.fetch, self.dir)
        self.assertEqual(r, {"downloaded": ["answers", "guesses"], "error": None})
        answers = set((self.dir / "answers.txt").read_text().split())
        guesses = set((self.dir / "guesses.txt").read_text().split())
        self.assertEqual(answers, set(self.answers))
        self.assertTrue(answers <= guesses)

    def test_nothing_is_downloaded_when_both_are_there(self):
        updater.download_missing_lists(self.fetch, self.dir)
        self.asked.clear()
        r = updater.download_missing_lists(self.fetch, self.dir)
        self.assertEqual(r, {"downloaded": [], "error": None})
        self.assertEqual(self.asked, [])

    def test_only_the_missing_list_is_downloaded_and_the_other_is_left_alone(self):
        updater.download_missing_lists(self.fetch, self.dir)
        (self.dir / "guesses.txt").unlink()
        mine = "hand edited\nabcde\n"
        (self.dir / "answers.txt").write_text(mine)
        r = updater.download_missing_lists(self.fetch, self.dir)
        self.assertEqual(r["downloaded"], ["guesses"])
        self.assertEqual((self.dir / "answers.txt").read_text(), mine)

    def test_no_internet_gives_a_plain_message_and_writes_nothing(self):
        def offline(url):
            raise urllib.error.URLError("no internet")
        r = updater.download_missing_lists(offline, self.dir)
        self.assertEqual(r["downloaded"], [])
        self.assertIn("Couldn't download the answers list", r["error"])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_download_that_is_not_a_word_list_is_not_saved(self):
        self.sources[updater.SOURCES["guesses"]["url"]] = "<html>Not found</html>\n" * 50
        r = updater.download_missing_lists(self.fetch, self.dir)
        self.assertIn("doesn't look like a word list", r["error"])
        self.assertFalse((self.dir / "answers.txt").exists())     # nothing saved, so no half-set is left behind
        self.assertFalse((self.dir / "guesses.txt").exists())


if __name__ == "__main__":
    unittest.main()
