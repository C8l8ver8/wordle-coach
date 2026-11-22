"""words.py - loading the word lists.

data/answers.txt           - words that can be the secret answer (downloaded on the first run)
data/guesses.txt           - every word the game accepts as a guess, includes all answers (downloaded on the first run)
data/bot_solutions.txt     - extra real answers read off the official WordleBot (treated as possible answers)
data/nyt_bot_list.txt      - (optional) the answer list the official WordleBot works from (about 3,000 words), one per line.
                             Words on it that the NYT lists we hold lack are treated as possible answers (see README).
data/nyt_past_answers.json - (optional) {date: answer} the NYT has already used.
                             Since Feb 2026 the NYT reuses old answers, so these are "used before"
                             (possible, but less likely), not impossible.
data/meta.json             - where each list came from and when it was last updated
data/opener_replay.json    - (optional) saved starting-word replays, read by openers.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def read_words(path: Path) -> list[str]:
    """One word per line; keeps only clean 5-letter a-z words."""
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing. Close Wordle Coach and start it again: it downloads the word lists whenever they are missing (needs internet).")
    return parse_words(path.read_text(encoding="utf-8-sig"))      # utf-8-sig quietly drops a Notepad "BOM" if present


def parse_words(text: str) -> list[str]:
    words = set()
    for line in text.splitlines():
        w = line.strip().lower()
        if len(w) == 5 and w.isascii() and w.isalpha():
            words.add(w)
    return sorted(words)


def read_json(path: Path, default):
    """Read a JSON file, or give `default` if it is missing, damaged or can't be opened.
    Windows, OneDrive or antivirus can briefly lock a file, so a locked file is tried a few times first."""
    for attempt in range(4):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except PermissionError:
            if attempt == 3:
                return default
            time.sleep(0.15)
        except (OSError, ValueError):        # missing, unreadable or not valid JSON
            return default
    return default


def past_answers(data_dir: Path = DATA_DIR) -> dict[str, str]:
    """{day: answer} from the optional history file. Only clean 5-letter words are kept (so a hand-edited "Moxie " still
    works), and a file that is not a {day: word} object is ignored. Days with no puzzle (null) are left out."""
    raw = read_json(data_dir / "nyt_past_answers.json", {})
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for day, w in raw.items():
        if isinstance(day, str) and isinstance(w, str):
            w = w.strip().lower()
            if len(w) == 5 and w.isascii() and w.isalpha():
                out[day] = w
    return out


def used_answers(data_dir: Path = DATA_DIR) -> set[str]:
    """Answers the NYT has already used (from the optional history file)."""
    return set(past_answers(data_dir).values())


def used_dates(data_dir: Path = DATA_DIR) -> dict[str, str]:
    """Each used answer's most recent date (YYYY-MM-DD), from the optional history file."""
    out: dict[str, str] = {}
    for day, w in past_answers(data_dir).items():
        if w not in out or day > out[w]:
            out[w] = day
    return out


def bot_solutions(data_dir: Path = DATA_DIR) -> set[str]:
    """Words seen in the official WordleBot's solution list (data/bot_solutions.txt, optional)."""
    path = data_dir / "bot_solutions.txt"
    return set(parse_words(path.read_text(encoding="utf-8-sig"))) if path.exists() else set()


def bot_list(data_dir: Path = DATA_DIR) -> set[str]:
    """The WordleBot's own answer list (data/nyt_bot_list.txt, optional)."""
    path = data_dir / "nyt_bot_list.txt"
    return set(parse_words(path.read_text(encoding="utf-8-sig"))) if path.exists() else set()


def load_lists(data_dir: Path = DATA_DIR, exclude_used: bool = False, include_past: bool = True) -> tuple[list[str], list[str]]:
    """Return (answers, guesses).

    Past NYT answers that are not in the original answer list (the NYT now uses newer words too) are added to the
    answers, since they are known real answers. With exclude_used, every already-used NYT answer is dropped.
    `include_past=False` gives the original lists only (used for the opener tests)."""
    answers = set(read_words(data_dir / "answers.txt"))
    guesses = set(read_words(data_dir / "guesses.txt"))
    used = used_answers(data_dir) if include_past else set()
    answers |= used
    if include_past:
        answers |= bot_solutions(data_dir)      # real answers the bot knows about but the NYT lists we hold lack
        answers |= bot_list(data_dir)           # ...and every other word on the bot's own list (if that file is present)
    guesses |= answers                         # anything that was ever an answer is a valid guess
    if exclude_used:
        answers -= used
    return sorted(answers), sorted(guesses)
