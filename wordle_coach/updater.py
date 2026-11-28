"""updater.py - find out whether the word lists have changed, and update them.

Three independent jobs:

0. download_missing_lists()
   On the very first start, download the two word lists (data/answers.txt and data/guesses.txt) if they are missing.
   It checks they look right first, and only saves them if both are fine.

1. check_updates()/apply_updates()
   Compare our two lists against the public sources in SOURCES, show you the
   difference (words added / removed), and only change files when you say so.
   Old files are backed up first (data/backups/).

2. sync_nyt_past_answers()
   Ask the NYT for each PAST day's answer, so the coach can rule out words that
   have been used before (the NYT repeats some answers since Feb 2026, so this is a guide, not a rule). It deliberately never
   asks for today's answer or any later date, so it can't spoil your game.

All network access goes through fetch_text(), so the tests can swap in fake data.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from .words import DATA_DIR, parse_words, read_json, read_words

# Where each list is downloaded from. Edit these to point at a different source.
SOURCES = {
    "guesses": {
        "name": "tabatkins/wordle-list (GitHub)",
        "url": "https://raw.githubusercontent.com/tabatkins/wordle-list/main/words",
    },
    "answers": {
        "name": "3Blue1Brown possible_words (GitHub)",
        "url": "https://raw.githubusercontent.com/3b1b/videos/master/_2022/wordle/data/possible_words.txt",
    },
}

# The NYT publishes each day's solution as a small JSON file.
NYT_DAY_URL = "https://www.nytimes.com/svc/wordle/v2/{date}.json"
MAX_NOT_FOUND_RUN = 5          # this many "not found" days in a row means something is wrong, not that puzzles are missing
NYT_LAUNCH = date(2021, 6, 19)   # the first Wordle puzzle

USER_AGENT = "WordleCoach/1.0 (personal learning tool)"


def fetch_text(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _atomic_write(path: Path, text: str) -> None:
    """Write to a temporary file then swap it in, so a crash can't leave a half-written list.
    On Windows, OneDrive or antivirus can briefly hold the target open, so retry a few times."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(5):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.3)


def _prune_backups(backup_dir: Path, kind: str, keep: int = 10) -> None:
    """Keep only the newest few backups of each list."""
    for old in sorted(backup_dir.glob(f"{kind}-*.txt"))[:-keep]:
        old.unlink(missing_ok=True)


def _load_history(path: Path, data_dir: Path) -> dict:
    """Read the saved past answers. If the file is damaged, set it aside (don't overwrite it) and start fresh."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            return data
    except (ValueError, OSError):
        pass
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path.replace(data_dir / f"nyt_past_answers.damaged-{stamp}.json")
    return {}


# --------------------------------------------------------------------------
# 1. word list updates
# --------------------------------------------------------------------------

def diff_lists(local: list[str], remote: list[str]) -> dict:
    a, b = set(local), set(remote)
    return {"added": sorted(b - a), "removed": sorted(a - b)}


def check_updates(fetch=fetch_text, data_dir: Path = DATA_DIR):
    """Download the sources and compare them with the local files. Changes nothing on disk.

    Returns (summary, pending). `summary` is JSON-friendly for the web page;
    `pending` holds the full new lists, ready for apply_updates().
    """
    summary = {"checked_at": datetime.now().isoformat(timespec="seconds"), "lists": {}, "has_changes": False}
    pending: dict[str, list[str]] = {}
    for kind, src in SOURCES.items():
        entry = {"source": src["name"], "url": src["url"], "added": [], "removed": [], "error": None}
        local = read_words(data_dir / f"{kind}.txt")
        try:
            text = fetch(src["url"])
        except Exception as exc:                      # network trouble is normal; report it, don't crash
            entry["error"] = f"Couldn't download: {exc}"
            summary["lists"][kind] = entry
            continue
        remote = parse_words(text)
        non_blank = [ln for ln in text.splitlines() if ln.strip()]
        problem = None
        if not non_blank or len(remote) < 0.98 * len(non_blank):
            problem = "the download doesn't look like a word list"
        elif len(remote) < 0.8 * len(local):
            problem = f"it has only {len(remote):,} words versus {len(local):,} locally, which looks wrong"
        if problem:
            entry["error"] = f"Not trusting this download: {problem}."
        else:
            entry.update(diff_lists(local, remote))
            if entry["added"] or entry["removed"]:
                pending[kind] = remote
                summary["has_changes"] = True
        entry["local_count"], entry["remote_count"] = len(local), len(remote)
        summary["lists"][kind] = entry
    return summary, pending


def apply_updates(pending: dict[str, list[str]], data_dir: Path = DATA_DIR) -> dict:
    """Write the new lists (after backing up the old files) and record where they came from."""
    if not pending:
        return {"applied": [], "backup_dir": None}
    backup_dir = data_dir / "backups"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    meta = read_json(data_dir / "meta.json", {})
    applied = []
    for kind, words in pending.items():
        path = data_dir / f"{kind}.txt"
        if path.exists():
            (backup_dir / f"{kind}-{stamp}.txt").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            _prune_backups(backup_dir, kind)
        if kind == "guesses":                                    # guesses must always include every answer
            answers = set(pending.get("answers") or read_words(data_dir / "answers.txt"))
            words = sorted(set(words) | answers)
        _atomic_write(path, "\n".join(words) + "\n")
        meta[kind] = {"source": SOURCES[kind]["name"], "updated": datetime.now().isoformat(timespec="seconds"),
                      "count": len(words)}
        applied.append(kind)
    _atomic_write(data_dir / "meta.json", json.dumps(meta, indent=2))
    return {"applied": applied, "backup_dir": str(backup_dir)}


FIRST_RUN_MIN_WORDS = {"answers": 1000, "guesses": 5000}   # fewer than this means the download is wrong, not a real list


def download_missing_lists(fetch=fetch_text, data_dir: Path = DATA_DIR) -> dict:
    """First run: download any word list that is not in the data folder yet (answers.txt and guesses.txt).

    These two files are not shipped with the project; each person downloads them from the public sources in SOURCES.
    Lists that are already there are left alone. Returns {"downloaded": [...], "error": None or a plain message}.
    Nothing is written unless every missing list downloaded and looked right, so a failed first run leaves no half-set.
    """
    missing = [kind for kind in ("answers", "guesses") if not (data_dir / f"{kind}.txt").exists()]
    fresh: dict[str, list[str]] = {}
    for kind in missing:                                      # answers first: guesses must include every answer
        try:
            text = fetch(SOURCES[kind]["url"])
        except Exception as exc:                              # no internet is a normal thing to meet
            return {"downloaded": [], "error": f"Couldn't download the {kind} list from {SOURCES[kind]['name']}: {exc}"}
        words = parse_words(text)
        non_blank = [ln for ln in text.splitlines() if ln.strip()]
        if len(words) < FIRST_RUN_MIN_WORDS[kind] or len(words) < 0.98 * len(non_blank):
            return {"downloaded": [], "error": f"The {kind} list from {SOURCES[kind]['name']} doesn't look like a word list, "
                                               "so it was not saved."}
        fresh[kind] = words
    if fresh:
        data_dir.mkdir(exist_ok=True)
        apply_updates(fresh, data_dir)
    return {"downloaded": list(fresh), "error": None}


# --------------------------------------------------------------------------
# 2. NYT answers already used
# --------------------------------------------------------------------------

def sync_nyt_past_answers(fetch=fetch_text, data_dir: Path = DATA_DIR, today: date | None = None,
                          max_requests: int = 50, delay: float = 0.4, sleep=time.sleep) -> dict:
    """Fetch missing past-day answers (at most `max_requests` per call) into nyt_past_answers.json.

    Safe to run repeatedly: it only asks for dates it doesn't have yet, and never for
    today or the future.
    """
    path = data_dir / "nyt_past_answers.json"
    known: dict = _load_history(path, data_dir)
    last_day = (today or date.today()) - timedelta(days=1)       # yesterday at the latest
    missing = []
    d = NYT_LAUNCH
    while d <= last_day:
        if d.isoformat() not in known:
            missing.append(d)
        d += timedelta(days=1)

    fetched, error, not_found = 0, None, []
    for d in missing[:max_requests]:
        try:
            data = json.loads(fetch(NYT_DAY_URL.format(date=d.isoformat())))
            word = str(data["solution"]).strip().lower()
            if len(word) != 5 or not word.isalpha():
                raise ValueError(f"unexpected solution format for {d}")
            known[d.isoformat()] = word
            for nf in not_found:                                     # a real answer followed, so those days really had no puzzle
                known[nf] = None                                     # (null = don't ask again)
            not_found = []
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                not_found.append(d.isoformat())
                if len(not_found) >= MAX_NOT_FOUND_RUN:              # likely a changed web address or a block, not missing puzzles
                    error = (f"The NYT answered 'not found' for {MAX_NOT_FOUND_RUN} days in a row, so its web address may have "
                             "changed. Nothing was recorded for those days.")
                    break
            else:
                error = f"The NYT site answered HTTP {exc.code}."
                break
        except Exception as exc:
            error = f"Couldn't fetch/understand the NYT data: {exc}"
            break
        fetched += 1
        sleep(delay)

    if error is None:
        for nf in not_found:                                         # a short run of 404s at the very end: no puzzle those days
            known[nf] = None
    _atomic_write(path, json.dumps(dict(sorted(known.items())), indent=0))
    if fetched:
        meta = read_json(data_dir / "meta.json", {})
        meta["nyt_history"] = {"updated": datetime.now().isoformat(timespec="seconds"),
                               "count": sum(1 for v in known.values() if v)}
        _atomic_write(data_dir / "meta.json", json.dumps(meta, indent=2))
    return {"fetched": fetched, "remaining": len(missing) - fetched,
            "total_known": sum(1 for v in known.values() if v), "error": error}
