"""selfplay.py - let the solver play Wordle against itself to check how good it is.

Run from the project folder:
    python -m wordle_coach.selfplay            # 300 random answers, normal mode
    python -m wordle_coach.selfplay --hard     # Hard Mode
    python -m wordle_coach.selfplay --all      # every answer (slower)
    python -m wordle_coach.selfplay --start salet
    python -m wordle_coach.selfplay --refine   # also play out the rest of the game when few words remain (slower)

It counts every answer as equally likely (the page can weigh used-before words instead), so its figures may not match the page's.
"""
from __future__ import annotations

import argparse
import random
import time
from collections import Counter

from .engine import ALL_GREEN, WordleEngine, score_guess
from .words import load_lists


def play(engine: WordleEngine, answer: str, start: str | None = None, hard_mode: bool = False, max_turns: int = 10,
         refine: bool = False):
    """Play one game; return the number of guesses used."""
    history = []
    for turn in range(1, max_turns + 1):
        if turn == 1 and start:
            guess = start
        else:
            guess = engine.analyse(history, hard_mode=hard_mode, top=1, refine=refine).best.word
        code = score_guess(guess, answer)
        if code == ALL_GREEN:
            return turn
        history.append((guess, code))
    return max_turns + 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hard", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--refine", action="store_true", help="also play out the rest of the game to order the guesses when few words remain (slower)")
    ap.add_argument("--start", default=None)
    ap.add_argument("--n", type=int, default=300)
    args = ap.parse_args()

    answers, guesses = load_lists()
    engine = WordleEngine(answers, guesses)
    pool = engine.answers if args.all else random.Random(7).sample(engine.answers, args.n)
    t = time.time()
    results = [play(engine, a, args.start, args.hard, refine=args.refine) for a in pool]
    dist = Counter(results)
    print(f"games={len(results)}  mode={'hard' if args.hard else 'normal'}  start={args.start or 'best'}  refine={args.refine}  "
          f"avg={sum(results) / len(results):.3f}  worst={max(results)}  time={time.time() - t:.1f}s")
    for k in sorted(dist):
        print(f"  {k} guesses: {dist[k]}")


if __name__ == "__main__":
    main()
