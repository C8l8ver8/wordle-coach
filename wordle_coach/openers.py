"""openers.py - the saved whole-answer-set replays that rank opening words, plus the helpers that read them.

The replays themselves are made by tools/opener_replay.py (see its docstring) and saved in data/opener_replay.json. Each
saved run records the date, how many answers were played, the settings, and for every opener the average guesses (answers
weighted as the coach weights them) and, as plain counts of answers, the games lost (more than 6 guesses), the longest
game and the breakdown of guesses used. This module reads them, picks the opening word from them, and works out the chance
of winning by guess 2.
"Safest" = fewest lost games (needing more than 6 guesses), then fewest games needing 6, then the lowest average.
The table is a guide, not a proof: it assumes the coach's own play.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .engine import WordleEngine, pattern_matrix

REPLAY_PATH = Path(__file__).resolve().parent.parent / "data" / "opener_replay.json"      # optional, written by tools/opener_replay.py --record
MAX_RUNS = 6


def load_replays(path: Path | None = None) -> list[dict]:
    """Saved whole-answer-set replays (newest first), or [] when the file is missing or damaged. Each run records the
    date, how many answers were played, the settings, and each opener's average guesses (see tools/opener_replay.py)."""
    try:
        t = json.loads((path or REPLAY_PATH).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    runs = t.get("runs") if isinstance(t, dict) else None
    good = []
    for r in runs if isinstance(runs, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("averages"), dict):
            continue
        n, avgs = r.get("n_answers"), {}
        for w, v in r["averages"].items():
            if isinstance(w, str) and len(w) == 5 and isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= v <= 10:
                avgs[w.upper()] = float(v)
        if avgs and isinstance(n, int) and not isinstance(n, bool) and n > 0 and isinstance(r.get("date"), str):
            good.append({"date": r["date"], "n_answers": n, "averages": avgs, "details": _clean_details(r.get("details"), set(avgs)),
                         "hard_mode": r.get("hard_mode") is not False,
                         "knowledge": "off" if r.get("knowledge") == "off" else "on", "exact": r.get("mode") != "info",
                         "bot_list": bool(r.get("bot_list"))})
    return good


def record_replay(run: dict, path: Path | None = None) -> str:
    """Add a run at the front of the replay file. An earlier run with the same settings and bot-list state is replaced,
    unless it covered the same number of answers: then the new words are merged into it (a word tested again takes the
    new figure). Returns "merged" or "added"."""
    path = path or REPLAY_PATH
    keys = ("hard_mode", "knowledge", "mode", "bot_list")
    same = lambda r: all(r.get(k) == run.get(k) for k in keys)
    old = _raw_runs(path)
    merged = False
    for r in old:
        if same(r) and r.get("n_answers") == run.get("n_answers") and isinstance(r.get("averages"), dict):
            fresh = {str(w).lower() for w in run["averages"]}
            # a word tested again takes its new details too; an older word keeps the details it had
            details = {str(w).lower(): d for w, d in (r.get("details") or {}).items() if str(w).lower() not in fresh}
            details.update({str(w).lower(): d for w, d in (run.get("details") or {}).items()})
            run = {**run, "averages": {**{str(w).lower(): v for w, v in r["averages"].items()},
                                       **{str(w).lower(): v for w, v in run["averages"].items()}}}
            if details:
                run["details"] = details
            merged = True
            break
    runs = [r for r in old if not same(r)]
    path.write_text(json.dumps({"version": 1, "runs": ([run] + runs)[:MAX_RUNS]}, indent=1), encoding="utf-8")
    return "merged" if merged else "added"


def details_from_steps(steps_count: dict) -> dict:
    """{lost, worst, dist} for one opener from {guesses needed: number of answers}: "lost" = needed more than 6 guesses,
    "worst" = the longest game, "dist" = the whole breakdown (keys are text, as in the JSON file)."""
    counts = {int(k): int(v) for k, v in steps_count.items() if int(v) > 0}
    return {"lost": sum(v for k, v in counts.items() if k > 6), "worst": max(counts) if counts else 0,
            "dist": {str(k): counts[k] for k in sorted(counts)}}


def _clean_details(raw, words) -> dict:
    """The saved per-opener details (lost, worst, dist) for the words in `words`, dropping anything damaged."""
    good = {}
    if not isinstance(raw, dict):
        return good
    for w, d in raw.items():
        word = str(w).upper()
        if word not in words or not isinstance(d, dict):
            continue
        lost, worst, dist = d.get("lost"), d.get("worst"), d.get("dist")
        ints = lambda x: isinstance(x, int) and not isinstance(x, bool) and x >= 0
        if not (ints(lost) and ints(worst) and 1 <= worst <= 12 and isinstance(dist, dict)):
            continue
        try:
            clean = {str(int(k)): int(v) for k, v in dist.items() if int(v) >= 0}
        except (TypeError, ValueError):
            continue
        if clean:
            good[word] = {"lost": lost, "worst": worst, "dist": clean}
    return good


def _raw_runs(path: Path) -> list[dict]:
    try:
        t = json.loads(path.read_text(encoding="utf-8-sig"))
        return [r for r in t.get("runs", []) if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def win_by_two(engine: WordleEngine, words, weights=None) -> dict:
    """{WORD: chance of finishing in two guesses or fewer} for each opening word.

    After the opener the answers fall into colour groups; the best second guess is the most likely answer in the group, so
    that group contributes its top answer's weight (the all-green group is the opener itself). The chance is the sum of
    those top weights divided by the total. With every answer equally likely it is just the number of different colour
    patterns the opener can produce, divided by the number of answers. `weights` lines up with engine.answers."""
    answers = list(engine.answers)
    w = np.ones(len(answers)) if weights is None else np.asarray(weights, dtype=float)
    total = float(w.sum())
    out = {}
    for word in words:
        row = pattern_matrix([word.lower()], answers)[0]
        order = np.argsort(row, kind="stable")
        codes, ww = row[order], w[order]
        starts = np.r_[0, np.flatnonzero(np.diff(codes)) + 1]
        out[word.upper()] = float(np.maximum.reduceat(ww, starts).sum() / total) if total > 0 else 0.0
    return out


def table_run(runs: list[dict], hard: bool = True) -> dict | None:
    """The saved run that feeds the opener table and the opening-word choice for one mode: the newest run for that mode made
    with the app's default settings (exact play, "used before" knowledge on), or else the newest run for that mode. Runs
    arrive newest first. None when that mode has no run."""
    mine = [r for r in runs if bool(r.get("hard_mode")) == bool(hard)]
    for r in mine:
        if r.get("exact") and r.get("knowledge") == "on":
            return r
    return mine[0] if mine else None


def rows_from_run(run: dict | None) -> dict:
    """{WORD: {avg, lost, worst, dist}} for a saved run. A word saved before the details were kept has its average only."""
    if not run:
        return {}
    rows = {}
    for w, avg in run["averages"].items():
        rows[w] = {"avg": avg, **run.get("details", {}).get(w, {})}
    return rows


def _tail(r: dict) -> int:
    """How many games needed 6 guesses or more (counting a lost game too)."""
    dist = r.get("dist")
    if isinstance(dist, dict):
        try:
            return sum(int(v) for k, v in dist.items() if int(k) >= 6)
        except (TypeError, ValueError):
            pass
    return 1 if r["worst"] >= 6 else 0


def pick_opener(rows: dict, goal: str) -> str | None:
    """goal 'best' = lowest average guesses; 'safest' = fewest lost games, then fewest games needing 6+ guesses,
    then lowest average (only words whose details were saved can be judged; with none, the best average is used)."""
    if not rows:
        return None
    if goal == "safest":
        judged = {w: r for w, r in rows.items() if "lost" in r and "worst" in r}
        if judged:
            return min(judged, key=lambda w: (judged[w]["lost"], _tail(judged[w]), judged[w]["avg"], w))
    return min(rows, key=lambda w: (rows[w]["avg"], rows[w].get("lost", 0), rows[w].get("worst", 0), w))
