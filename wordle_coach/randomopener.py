"""A random starting word, for players who want a challenge instead of the best opener.

How it works, in plain terms:

1. THE POOL. Either the possible answers, or every valid guess. Words listed in data/random_exclude.txt (one per line,
   optional) are never offered.
2. A FAIR DRAW. Each word that is allowed has exactly the same chance, 1 in N, where N is how many words are allowed.
   The draw uses the operating system's own random source (secrets.SystemRandom). Its choice() redraws instead of
   wrapping with "modulo", so no word gets even a tiny extra chance.
3. A COOLDOWN. The coach remembers the last 365 starting words you actually played (data/random_openers.json) and does
   not offer them again, so at least 365 other starting words must be played before a word can be offered again. One list covers both pools: the
   answers are part of the valid guesses, so a word played from one pool also rests in the other. Switching the
   setting off ignores the list and records nothing.
4. ASKING IS FREE. Asking for a word does not use it up. A word counts as played only when the page reports that
   you entered it as your first guess (see mark_played).

The history file is only ever a list of words. A missing, damaged or hand-edited file is treated as an empty list.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from pathlib import Path

from .updater import _atomic_write
from .words import DATA_DIR, read_json

COOLDOWN = 365                                    # starting words kept out of the draw after you play them
HISTORY_FILE = DATA_DIR / "random_openers.json"
EXCLUDE_FILE = DATA_DIR / "random_exclude.txt"
_WORD = re.compile(r"^[a-z]{5}$")
_lock = threading.Lock()
_rng = secrets.SystemRandom()                     # the operating system's random numbers, not a seeded generator


def _clean(words) -> list[str]:
    """Keep only five-letter lower-case words, in order, each once (the newest copy wins)."""
    out: list[str] = []
    for w in words if isinstance(words, list) else []:
        if isinstance(w, str):
            w = w.strip().lower()
            if _WORD.match(w):
                if w in out:
                    out.remove(w)
                out.append(w)
    return out


def load_recent(path: Path | None = None) -> list[str]:
    """The starting words you played most recently, oldest first, at most COOLDOWN of them."""
    data = read_json(path or HISTORY_FILE, {})
    recent = _clean(data.get("recent") if isinstance(data, dict) else None)
    return recent[-COOLDOWN:]


def excluded_words(path: Path | None = None) -> set[str]:
    """Words you never want offered (data/random_exclude.txt; blank lines and lines starting with # are ignored)."""
    try:
        raw = (path or EXCLUDE_FILE).read_bytes()
    except OSError:
        return set()
    # Notepad and PowerShell can save as UTF-16, or as UTF-8 with a hidden marker at the start: read all of those.
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    out = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if _WORD.match(line):
            out.add(line)
    return out


def draw(pool: list[str], recent: list[str], excluded: set[str] = frozenset(), avoid: str | None = None, rng=None) -> dict:
    """One word drawn fairly from the pool, leaving out excluded words and the last COOLDOWN played words.

    `avoid` is the word already on show, so asking again gives a different one. Returns a dict with the word and how
    many words were in the pool, resting (played recently) and available. If every word were resting (not possible
    with the real lists, which hold thousands of words) the list of recent words is ignored rather than failing."""
    rng = rng or _rng
    allowed = [w for w in pool if w not in excluded]
    resting = set(recent[-COOLDOWN:]) & set(allowed)
    eligible = [w for w in allowed if w not in resting]
    ignored = False
    if not eligible:
        eligible, ignored = allowed, True
    if not eligible:
        raise ValueError("There are no words to choose from.")
    choices = [w for w in eligible if w != avoid] or eligible       # (only one word left: it has to be that one)
    return {"word": rng.choice(choices), "pool_size": len(allowed), "resting": 0 if ignored else len(resting),
            "available": len(eligible), "ignored_rest": ignored}


def mark_played(word: str, path: Path | None = None) -> list[str]:
    """Record a starting word as played: it joins the end of the list, and the list keeps the newest COOLDOWN words."""
    word = word.strip().lower()
    if not _WORD.match(word):
        raise ValueError("That is not a five-letter word.")
    path = path or HISTORY_FILE
    with _lock:
        recent = _clean(load_recent(path) + [word])[-COOLDOWN:]
        path.parent.mkdir(exist_ok=True)
        _atomic_write(path, json.dumps({"version": 1, "recent": recent}, indent=1) + "\n")
    return recent
