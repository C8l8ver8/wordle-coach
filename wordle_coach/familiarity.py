"""familiarity.py - how common is a word in everyday English?

Uses the optional `wordfreq` package, which scores words on the "Zipf" scale:
about 7 is a word like "the", 4 is a fairly everyday word, 1 is very rare.
If wordfreq isn't installed everything still works, you just don't get the labels.

Note: familiarity is a hint for humans, NOT a probability. The answer list was already
hand-picked from familiar words, so inside it the labels only separate "very everyday" from
"a bit literary".
"""
from __future__ import annotations

from functools import lru_cache

try:
    from wordfreq import zipf_frequency as _zipf_frequency
except Exception:                       # not installed (or failed to load): labels are simply switched off
    _zipf_frequency = None

AVAILABLE = _zipf_frequency is not None

COMMON_MIN = 4.0       # Zipf score at or above this -> "common"
FAIRLY_MIN = 3.0       # at or above this -> "fairly common"; below -> "less common"


@lru_cache(maxsize=None)
def zipf(word: str) -> float | None:
    """Zipf frequency of an English word, or None if wordfreq isn't available."""
    if _zipf_frequency is None:
        return None
    return float(_zipf_frequency(word.lower(), "en"))


FOREIGN_LANGS = ("fr", "es", "it", "de")


@lru_cache(maxsize=None)
def foreign_margin(word: str) -> float:
    """How much more common the word is in French, Spanish, Italian or German than in English (0 if wordfreq is missing).

    A big gap (COMME, HOMME, POMME, REINE) means it is almost certainly a foreign word that is merely a valid guess,
    not an English word the NYT would choose as an answer."""
    if _zipf_frequency is None:
        return 0.0
    en = _zipf_frequency(word.lower(), "en")
    return max(0.0, max(_zipf_frequency(word.lower(), lang) for lang in FOREIGN_LANGS) - en)


def band(z: float | None) -> str | None:
    if z is None:
        return None
    if z <= 0:
        return "very rare"                  # not in wordfreq's list at all
    if z >= COMMON_MIN:
        return "common"
    if z >= FAIRLY_MIN:
        return "fairly common"
    return "less common"
