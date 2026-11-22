"""answerlike.py - how much does a word *look like* a Wordle answer?

The NYT's answer list is hand-picked: it leaves out most plurals and past tenses, rare words, names and foreign words.
So among the valid guess words that are on no list, some look much more like an answer than others (MOXIE, EBOOK,
CHEWY against OZZIE, COMME, HENRY). This fits a small logistic regression on the words we know -
answers versus every other valid guess - using features such as how common the word is, how foreign it looks, its
ending and its letters. The score is only used to rank *unlisted* words against each other.

Held-out check (see README): trained without the 78 newer NYT answers that are not on the original list, it ranks them
well above chance (AUC about 0.91, against about 0.83 for plain familiarity). It cannot tell MOXIE from OZZIE for
certain - nothing here can - so the result is a weight, never a yes/no.
"""
from __future__ import annotations

import numpy as np

from . import familiarity

LETTERS = "abcdefghijklmnopqrstuvwxyz"
RARE = "jqxzkvwy"
L2 = 3.0
MAX_ODDS_RATIO = 12.0       # no word counts for more than this many times the average unlisted word (and no less than 1/this)


def features(word: str) -> list[float]:
    z = familiarity.zipf(word)
    z = 0.0 if z is None else z
    fm = min(familiarity.foreign_margin(word), 4.0)
    f = [z, z * z / 10, fm, float(fm >= 1.5), float(z < 1.5), float(1.5 <= z < 2.5), float(2.5 <= z < 3.5), float(z >= 3.5)]
    f += [float(word[-1] == c) for c in LETTERS]
    f += [float(word[0] == c) for c in LETTERS]
    f += [float(word.endswith("ed")), float(word[-1] == "s" and word[-2] != "s"), float(word.endswith("er")),
          float(word.endswith("ly")), float(word.endswith("ie")), float(word[-1] == "e")]
    f += [float(sum(c in "aeiou" for c in word)), float(len(set(word))), float(5 - len(set(word)))]
    f += [float(c in word) for c in RARE]
    return f


def _fit(X: np.ndarray, y: np.ndarray, iters: int = 25) -> np.ndarray:
    """Ridge-regularised logistic regression by Newton's method. Returns weights (last one is the bias)."""
    Xb = np.hstack([X, np.ones((len(X), 1))])
    w = np.zeros(Xb.shape[1])
    reg = np.eye(len(w)) * L2
    reg[-1, -1] = 0.0
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-np.clip(Xb @ w, -30, 30)))
        grad = Xb.T @ (p - y) + reg @ w
        hess = (Xb * (p * (1 - p))[:, None]).T @ Xb + reg + np.eye(len(w)) * 1e-9
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-6:
            break
    return w


def answer_scores(answers, guesses) -> dict[str, float]:
    """Log-odds that each valid guess word 'looks like' an answer (higher = more answer-like). {} without wordfreq."""
    if not familiarity.AVAILABLE:
        return {}
    words = sorted(set(guesses))
    ans = set(answers)
    X = np.array([features(w) for w in words])
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = (X - mu) / sd
    y = np.array([1.0 if w in ans else 0.0 for w in words])
    w = _fit(Z, y)
    s = Z @ w[:-1] + w[-1]
    return dict(zip(words, s.tolist()))


def unlisted_rates(answers, guesses) -> dict[str, float]:
    """Relative weight of every *unlisted* valid word (mean 1.0 across them), from how answer-like it looks.

    The Prior multiplies this by its overall new-word weight (how likely a new word is at all)."""
    scores = answer_scores(answers, guesses)
    if not scores:
        return {}
    ans = set(answers)
    unlisted = [w for w in scores if w not in ans]
    odds = np.exp(np.array([scores[w] for w in unlisted]))
    odds = odds / odds.mean()
    odds = np.clip(odds, 1.0 / MAX_ODDS_RATIO, MAX_ODDS_RATIO)
    odds = odds / odds.mean()
    return dict(zip(unlisted, odds.tolist()))
