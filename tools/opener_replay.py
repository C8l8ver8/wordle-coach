r"""Replay whole games to compare opening words, using every CPU core.

For each opening word and each possible answer, play the game out the way the coach would (Hard Mode) and average the
number of guesses. Answers are weighted by how likely the coach thinks they are (the same weights the app uses), so the
result matches what you see in the app.

Run it from the project folder (the one holding app.py), with the coach's own Python so NumPy is available:

    .venv\Scripts\python.exe tools\opener_replay.py salet slate least lance stale

(plain `python` works too if NumPy is installed for it; Flask is not needed).

Options:
    --mode exact|info   exact (default): once few words are left, play by average guesses to finish, as the app does.
                        info: pick every later guess by information only (much faster, slightly less accurate).
    --knowledge on|off  on (default): answers the NYT used before count for less, new words allowed (the app's default
                        settings). off: every answer counts the same and new words are ignored (like the bot with
                        "Use knowledge of past solutions" turned off).
    --date YYYY-MM-DD   count how long ago each answer was used from this day (default: today). A run that goes past midnight
                        would otherwise move on by a day between batches, so give every batch the same date.
    --normal            play normal mode (any guess allowed) instead of Hard Mode, for comparing with the WordleBot, which scores
                        normal play. A recorded normal-mode run is kept separately: the coach uses it when Hard Mode is unticked.
    --workers N         processes to use (default: all cores).
    --step K            use every K-th answer only (a sample; default 1 = all answers). Same sample for every word, so
                        the comparison between openers stays fair.
    --out FILE          also save the results as JSON.
    --record            add this run to data/opener_replay.json, which the coach shows on a blank board as "Tested starting
                        words" (the Hard Mode run and the normal-mode run are kept apart). Use it on a full run (no --step). A later run with the same settings and the same number of
                        answers is merged in (new words added, a repeated word takes the new figure); if the number of
                        answers has changed, it replaces the earlier run.
                        Each word's games lost, longest game and guess-count breakdown are saved with it.

How long it takes: in exact mode, about 12 to 15 minutes per word for the full answer list, however many cores you have
(the cores let several words run at once: 43 words took about 9 hours on 16 cores). Info mode is about 10 times faster. Progress is printed as each piece finishes.
Nothing here changes the coach or its data; it only reads them.
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_state = {}


def _setup(mode, knowledge, hard=True, today=None):
    """Build the engine, the weights and the memo once per process."""
    if _state:
        return _state
    try:
        import numpy as np
    except ImportError:
        sys.exit("NumPy is missing. Run this with the coach's own Python instead:  .venv\\Scripts\\python.exe tools\\opener_replay.py ...")
    from datetime import date
    from wordle_coach.engine import ALL_GREEN, WordleEngine, age_weight, make_prior, score_guess
    from wordle_coach.words import load_lists, used_answers, used_dates

    answers, guesses = load_lists(exclude_used=False)
    eng = WordleEngine(answers, guesses)
    # The same weights the app uses by default ("count as less likely", new words allowed, older answers count for more).
    if knowledge == "on":
        today, own = (date.fromisoformat(today) if today else date.today()), {}
        for w, day in used_dates().items():
            try:
                own[w] = age_weight((today - date.fromisoformat(day)).days / 365.25)
            except ValueError:
                pass
        prior = make_prior(used_answers(), 0.1, eng.answers, eng.new_word_weight(used_answers()), own, eng.new_word_rates())
    else:
        prior = make_prior(used_answers(), 1.0, eng.answers, 0.0, None, None)
    comp = eng._compute([], "answers", prior)
    weights = comp.wvec if comp.wvec is not None else np.ones(len(comp.cand_words))
    _state.update(np=np, eng=eng, prior=prior, cands=comp.cand_words, weights=weights, score_guess=score_guess,
                  green=ALL_GREEN, memo=eng._sim_memo(hard, "answers", prior), mode=mode, hard=hard)
    return _state


def _next_word(st, history):
    np, eng, prior, memo = st["np"], st["eng"], st["prior"], st["memo"]
    key = (st["mode"], tuple(history))
    if key in memo:
        return memo[key]
    keep = np.ones(len(eng.answers), dtype=bool)
    for w, code in history:
        keep &= eng.M[eng.guess_index[w]] == code
    idx = np.nonzero(keep)[0]
    if len(idx) <= 2:      # one or two words left: guess the likelier one
        words = [eng.answers[i] for i in idx]
        choice = max(words, key=prior.of) if prior and words else (words[0] if words else eng.answers[0])
    else:
        choice = eng.analyse(history, st["hard"], "answers", top=1, refine=(st["mode"] == "exact"), prior=prior).best.word
    memo[key] = choice
    return choice


def _piece(job):
    """Play one opener against one slice of the answers; return (word, slice, weighted guesses, weight, answers, seconds,
    {guesses needed: answers})."""
    word, k, workers, step, mode, knowledge, hard, today = job
    st = _setup(mode, knowledge, hard, today)
    t = time.time()
    cands, weights = st["cands"], st["weights"]
    sample = [i for i in range(len(cands)) if i % step == 0]
    mine = sample[k::workers]
    total = weight_sum = 0.0
    steps_count = {}                                   # {guesses needed: number of answers}
    for i in mine:
        answer, wt = cands[i], float(weights[i])
        history, guess, steps = [], word, 0
        while steps < 12:
            steps += 1
            code = st["score_guess"](guess, answer)
            if code == st["green"]:
                break
            history.append((guess, code))
            guess = _next_word(st, history)
        total += steps * wt
        weight_sum += wt
        steps_count[steps] = steps_count.get(steps, 0) + 1
    return word, k, total, weight_sum, len(mine), time.time() - t, steps_count


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("words", nargs="+", help="opening words to test")
    ap.add_argument("--mode", choices=["exact", "info"], default="exact")
    ap.add_argument("--knowledge", choices=["on", "off"], default="on")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--out")
    ap.add_argument("--date", help="the day to count 'used before' ages from, as YYYY-MM-DD (default: today). Give every batch of a long run the same date.")
    ap.add_argument("--normal", action="store_true", help="play normal mode instead of Hard Mode (any guess allowed)")
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    words = [w.lower() for w in a.words]
    for w in words:
        if len(w) != 5 or not w.isalpha():
            sys.exit(f"'{w}' is not a 5-letter word.")
    workers = max(1, a.workers)
    # One piece per (word, slice). Pieces of the same word in one process share a memo, so the order is by slice first:
    # each process then keeps its own slice of answers for every word in turn.
    hard = not a.normal
    today = a.date or date.today().isoformat()
    jobs = [(w, k, workers, max(1, a.step), a.mode, a.knowledge, hard, today) for k in range(workers) for w in words]
    from wordle_coach.words import load_lists
    n_answers = len(load_lists(exclude_used=False)[0])
    step = max(1, a.step)
    cores = max(1, min(workers, os.cpu_count() or 1))
    rounds = -(-len(jobs) // cores)
    est = rounds * (15 if a.mode == "exact" else 2) / step
    print(f"{len(words)} words x {workers} workers, {'NORMAL mode' if a.normal else 'Hard Mode'}, mode={a.mode}, knowledge={a.knowledge}, step={a.step}", flush=True)
    print(f"Playing {-(-n_answers // step):,} of the {n_answers:,} answers the coach counts (compare this number with earlier runs).", flush=True)
    print(f"Rough guide: about {max(1, round(est))} minutes. Nothing prints until a piece finishes (about {15 if a.mode == 'exact' else 2}"
          f" minutes each in this mode), so a quiet window with every core busy is normal.", flush=True)
    totals = {w: [0.0, 0.0, 0] for w in words}
    steps_all = {w: {} for w in words}
    t0 = time.time()
    with mp.Pool(workers, maxtasksperchild=None) as pool:
        results_iter = pool.imap_unordered(_piece, jobs, chunksize=1)
        for _ in jobs:
            while True:
                try:
                    word, k, total, wsum, n, secs, steps_count = results_iter.next(timeout=120)
                    break
                except mp.TimeoutError:
                    print(f"  ... still working, {(time.time() - t0) / 60:.0f} minutes so far", flush=True)
            t = totals[word]
            t[0] += total
            t[1] += wsum
            t[2] += n
            for g, c in steps_count.items():
                steps_all[word][g] = steps_all[word].get(g, 0) + c
            print(f"  {word.upper()} slice {k + 1}/{workers} done ({n} answers, {secs:.0f}s, {time.time() - t0:.0f}s elapsed)",
                  flush=True)
    print("\nAverage guesses (lower is better):")
    results = {w: totals[w][0] / totals[w][1] for w in words if totals[w][1]}
    from wordle_coach.openers import details_from_steps
    details = {w: details_from_steps(steps_all[w]) for w in results}
    for w, v in sorted(results.items(), key=lambda kv: kv[1]):
        print(f"  {w.upper():6s} {v:.4f}   ({totals[w][2]} answers; lost {details[w]['lost']}, longest game {details[w]['worst']})")
    if a.record:
        if a.step != 1:
            print("Not recorded: --record needs a full run (leave out --step).")
        else:
            from wordle_coach.openers import record_replay
            from wordle_coach.words import bot_list
            n = max(totals[w][2] for w in results) if results else 0
            how = record_replay({"date": today, "n_answers": n, "hard_mode": hard, "mode": a.mode,
                           "knowledge": a.knowledge, "bot_list": bool(bot_list()),
                           "averages": {w: round(v, 4) for w, v in results.items()}, "details": details})
            print("Merged into the saved run in data/opener_replay.json (same settings and answer count)." if how == "merged"
                  else "Recorded in data/opener_replay.json (shown in the coach on a blank board).")
    if a.out:
        Path(a.out).write_text(json.dumps({"settings": vars(a), "average_guesses": results, "details": details}, indent=2))
        print(f"Saved to {a.out}")


if __name__ == "__main__":
    mp.freeze_support()
    main()
