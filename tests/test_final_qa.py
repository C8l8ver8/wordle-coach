"""Tests for the fixes made in the final review: file encodings, damaged lists, page structure and the retry logic's wiring."""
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


class ExcludeFileEncodings(unittest.TestCase):
    def read(self, raw: bytes) -> set:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "random_exclude.txt"
            p.write_bytes(raw)
            return R.excluded_words(p)

    def test_plain_utf8(self):
        self.assertEqual(self.read(b"crane\nSLATE # a note\n# whole line\n\n"), {"crane", "slate"})

    def test_utf8_with_a_hidden_marker_keeps_its_first_word(self):
        self.assertEqual(self.read("﻿crane\nslate\n".encode("utf-8")), {"crane", "slate"})

    def test_utf16_as_saved_by_powershell_or_notepad(self):
        self.assertEqual(self.read("crane\r\nslate\r\n".encode("utf-16")), {"crane", "slate"})
        self.assertEqual(self.read("crane\r\nslate\r\n".encode("utf-16-be")), set())      # no marker: not guessed at, just ignored

    def test_bytes_that_are_not_text_do_not_crash(self):
        self.assertEqual(self.read(b"\xff\xfd\x00 crane\n\x80\x81\n"), set())


class DamagedLists(unittest.TestCase):
    def test_a_cut_short_guess_list_is_reported_in_plain_words(self):
        answers = [f"a{c}{d}ee" for c in "abcdefghijklmnopqrstuvwxyz" for d in "abcdefghijklmnopqrstuvwxyz"][:1500]
        webapp._engines.clear()
        try:
            with mock.patch.object(webapp, "load_lists", return_value=(answers, answers)):
                with self.assertRaises(ValueError) as cm:
                    webapp.get_engine(False)
            self.assertIn("guesses.txt", str(cm.exception))
        finally:
            webapp._engines.clear()


class LettersNote(unittest.TestCase):
    def test_the_note_comes_back_when_the_coach_widens_its_search(self):
        # AAHED is a valid guess but not on any answer list, so the answers pool alone cannot fit it
        r = CLIENT.post("/api/letters", json={"history": [{"word": "aahed", "pattern": "ggggg"}], "new_words": False}).get_json()
        self.assertIn("note", r)
        self.assertGreaterEqual(r["n"], 1)

    def test_a_normal_game_has_an_empty_note(self):
        r = CLIENT.post("/api/letters", json={"history": []}).get_json()
        self.assertEqual(r["note"], "")


class PageStructure(unittest.TestCase):
    def html(self):
        return CLIENT.get("/").get_data(as_text=True)

    def test_every_card_sits_inside_a_landmark(self):
        h = self.html()
        self.assertEqual(h.count("<main>"), 1)
        self.assertIn('<section class="lower" aria-label="Detailed advice">', h)
        self.assertIn('<section class="lower" aria-label="Word lists">', h)
        self.assertNotIn('<div class="lower">', h)

    def test_the_wide_table_scrolls_on_its_own(self):
        self.assertIn('<div class="tablewrap"><table id="topTable"></table></div>', self.html())
        self.assertIn(".tablewrap { overflow-x: auto; }", CLIENT.get("/static/style.css").get_data(as_text=True))

    def test_the_green_letter_chips_are_dark_enough_for_white_text(self):
        css = CLIENT.get("/static/style.css").get_data(as_text=True)
        self.assertIn("background: #3b7a36", css)
        self.assertNotIn(".lchip[data-s=\"2\"], td.lcell[data-s=\"2\"] { background: var(--green)", css)

    def test_sortable_headings_hold_real_buttons(self):
        js = CLIENT.get("/static/app.js").get_data(as_text=True)
        self.assertIn('el("button", "sortbtn", c.label)', js)
        self.assertNotIn('th.setAttribute("role", "button")', js)
        self.assertIn('th.setAttribute("aria-sort"', js)

    def test_the_hint_no_longer_points_at_a_card_that_may_be_hidden(self):
        self.assertNotIn("the Best next guess card above explains it", self.html())


class RetryWiring(unittest.TestCase):
    def js(self):
        return CLIENT.get("/static/app.js").get_data(as_text=True)

    def test_a_played_word_is_saved_before_it_is_sent(self):
        js = self.js()
        a = js.index("async function sendPlayed")
        self.assertLess(js.index("setPendingPlayed(p.concat(word))", a), js.index('await api("/api/random_opener_played"', a))

    def test_a_refused_word_is_dropped_and_the_tickbox_is_respected(self):
        js = self.js()
        self.assertIn("e.status >= 400 && e.status < 500", js)
        self.assertIn('if (!$("randomRemember").checked) { setPendingPlayed([]); return; }', js)
        self.assertIn("err.status = res.status", js)

    def test_letters_card_shows_a_working_message_and_the_note(self):
        js = self.js()
        self.assertIn("Working out the letters", js)
        self.assertIn('el("p", "notice", d.note)', js)

    def test_a_near_certain_share_is_not_shown_as_a_sure_thing(self):
        js = self.js()
        self.assertIn("const SURE = 1 - 1e-9;", js)
        self.assertIn("Math.min(99, Math.round(p))", js)


if __name__ == "__main__":
    unittest.main()
