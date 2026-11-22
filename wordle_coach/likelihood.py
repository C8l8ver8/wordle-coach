"""likelihood.py - sort the remaining candidate words into likely / used before / unlikely.

likely    - in the answer list and not yet used by the NYT. This is where real answers come from.
used      - the NYT has used it before (needs the "past NYT answers" download). Since Feb 2026 the NYT reuses
            old answers, so it is possible but less likely than a fresh word.
unlikely  - a valid word on no NYT list (new words, e.g. MOXIE). The NYT now uses brand-new words too, so these
            are possible but each is far less likely than a listed word. They appear once the colours leave few
            listed words, if the lists have no match, or if you chose "treat any valid word as a possible answer".

Inside "likely", words carry a familiarity label (common / fairly common / less common) when the
optional wordfreq package is installed. That is a hint for humans, not a probability.
"""
from __future__ import annotations

from . import familiarity

TIERS = ("likely", "used", "unlikely")


def tier_of(word: str, base_answers: set[str], used: set[str]) -> str:
    if word in used:
        return "used"
    return "likely" if word in base_answers else "unlikely"


def group_candidates(words: list[str], base_answers: set[str], used: set[str], limit: int = 400) -> dict:
    """Return counts and (up to `limit` per tier) word entries, most familiar first."""
    groups: dict[str, list[dict]] = {t: [] for t in TIERS}
    for w in words:
        z = familiarity.zipf(w)
        groups[tier_of(w, base_answers, used)].append(
            {"word": w.upper(), "zipf": None if z is None else round(z, 1), "band": familiarity.band(z)})
    for entries in groups.values():
        entries.sort(key=lambda e: (-(e["zipf"] if e["zipf"] is not None else -1.0), e["word"]))
    return {
        "counts": {t: len(groups[t]) for t in TIERS},
        "groups": {t: groups[t][:limit] for t in TIERS},
        "familiarity_available": familiarity.AVAILABLE,
    }
