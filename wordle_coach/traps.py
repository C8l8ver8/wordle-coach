"""traps.py - spot "word traps" and explain how to get out of them.

A trap is a family of remaining answers that differ in only one letter position, such as EIGHT FIGHT LIGHT MIGHT NIGHT
RIGHT SIGHT TIGHT (the `_IGHT` family). Once the other four letters are known, guessing the family one word at a time can
use up every guess you have left. The way out is a word that tests several of the varying letters at once, which Hard Mode
often forbids, because every guess there must keep the letters already found.

Only words on the NYT lists are counted (a new word on no list is far less likely to be the answer, so it should not set
off a warning). Nothing here changes which word the coach recommends; it only explains the risk.
"""
from __future__ import annotations

from collections import defaultdict

from . import familiarity

SLOT_NAMES = ("first", "second", "third", "fourth", "fifth")
MIN_FAMILY = 3            # fewer words than this is not a trap
SHOW_FROM = 4             # a family this big can be flagged (see find_trap)
MAX_WORDS_SHOWN = 10


def find_trap(words: list[str], guesses_left: int) -> dict | None:
    """The biggest family of `words` (five-letter, lower case) that differ in one position, if it is worth a warning.

    Worth a warning when the family is at least half of the words left and either has `SHOW_FROM` or more words or is as large
    as the number of guesses left (so there is no spare guess to try them one at a time). A family that is only a small part
    of the words left is not flagged: the coach's ordinary advice already steers away from walking into it. Returns None
    otherwise."""
    if guesses_left < 1 or len(words) < MIN_FAMILY:
        return None
    families: dict[tuple[int, str], list[str]] = defaultdict(list)
    for w in words:
        for slot in range(5):
            families[(slot, w[:slot] + "_" + w[slot + 1:])].append(w)
    (slot, pattern), fam = min(families.items(), key=lambda kv: (-len(kv[1]), kv[0][0], kv[0][1]))     # biggest; ties: earliest slot, then alphabetical
    k = len(fam)
    if k < MIN_FAMILY:
        return None
    if k * 2 < len(words) or not (k >= SHOW_FROM or k >= guesses_left):
        return None
    fam = sorted(fam)
    letters = sorted(w[slot] for w in fam)
    shared = set(pattern) - {"_"}
    return {"pattern": pattern, "slot": slot, "words": fam, "letters": letters,
            "testable": [l for l in letters if l not in shared],      # a letter that is also in the shared part (T in _IGHT) tells you nothing
            "size": k, "left": len(words), "guesses_left": guesses_left,
            "level": "danger" if k >= guesses_left else "watch"}


def _join(items, last="and") -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {last} " + items[-1]


def describe(trap: dict, pick: str, hard_mode: bool, guesses: list[str], candidates=()) -> dict:
    """The wording for a trap. `pick` is the word the coach recommends, `guesses` the words you may legally play now (leave out
    ones already played) and `candidates` the words that could still be the answer."""
    letters = set(trap["testable"])
    k, left = trap["size"], trap["guesses_left"]
    pattern = trap["pattern"].upper()
    words = [w.upper() for w in trap["words"]]
    shown = words[:MAX_WORDS_SHOWN] + (["…"] if len(words) > MAX_WORDS_SHOWN else [])
    slot = SLOT_NAMES[trap["slot"]]

    def tested(word: str) -> list[str]:
        return sorted(letters & set(word.lower()))

    pick_tested = tested(pick)
    best_word, best_tested = pick, pick_tested
    best_key = (len(pick_tested), 1e9)          # the coach's own pick wins a tie
    for g in guesses:
        t = tested(g)
        key = (len(t), familiarity.zipf(g) or 0.0)     # most letters tested; then the more familiar word
        if key > best_key:
            best_word, best_tested, best_key = g, t, key

    names = _join(l.upper() for l in trap["letters"])
    which = f"All {k}" if trap["left"] == k else f"{k} of the {trap['left']}"
    lines = [f"{which} likely answers ({', '.join(shown)}) differ only in their {slot} letter ({names}). "
             f"Guessing them one at a time could take up to {k} guesses, and you have {left} left."
             + (" You could run out." if k >= left else "")]
    if len(pick_tested) >= 2:
        lines.append(f"The way out: {pick.upper()} tests {len(pick_tested)} of those letters at once "
                     f"({_join(l.upper() for l in pick_tested)}), so the coach's pick already works against the trap.")
    elif len(best_tested) >= 2:
        lines.append(f"The way out is a word that tests several of those letters at once. {best_word.upper()} tests "
                     f"{len(best_tested)} of them ({_join(l.upper() for l in best_tested)}) "
                     f"{'and could also be the answer' if best_word in set(candidates) else 'but cannot be the answer'}; "
                     f"try \"Check my own guess\" to compare it with {pick.upper()}.")
    elif hard_mode:
        lines.append("In Hard Mode every guess must keep the letters you have found, so each guess can test only one of those "
                     f"letters. The best you can do is {pick.upper()}.")
    tip = (f"To avoid this next time: when {pattern} is taking shape, play a word that contains several of "
           f"{_join(l.upper() for l in trap['testable'][:6])} before you lock in the rest." if trap["testable"] else "")
    return {"title": f"Word trap: {pattern}", "level": trap["level"], "pattern": pattern, "words": words,
            "lines": lines, "tip": tip}
