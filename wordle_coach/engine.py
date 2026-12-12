"""engine.py - the solver "brain" of Wordle Coach.

Nothing in this file knows about web pages. It answers one question:
"Given the guesses made so far and the colours they produced, which next
guess is best, and how good is any other guess I might be considering?"

How it thinks (the short version)
---------------------------------
1. Every guess/answer pair produces a colour pattern (e.g. grey, yellow,
   grey, green, grey). There are 3**5 = 243 possible patterns.
2. We keep a list of CANDIDATES: the answers that would have produced exactly
   the colours you were shown.
3. For any possible next guess we ask: "if the answer is one of the candidates,
   how are the candidates spread across the 243 patterns?" A guess that spreads
   them evenly leaves fewer candidates whatever the colours turn out to be.
4. We measure that spread with ENTROPY (information, in bits). More bits = the
   guess tells you more on average.
5. Not every candidate is equally likely. A Prior gives each word a weight: answers the NYT
   has used before count for less, and words on no list ("new words") count for much less.
6. When few words are left, we also PLAY OUT the rest of the game for the best guesses and
   rank them by the average number of guesses to finish (see analyse and _expected_guesses).
7. Hard Mode only allows guesses that reuse every green and yellow clue.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import answerlike, familiarity

WORD_LEN = 5
GREY, YELLOW, GREEN = 0, 1, 2
MAX_SIM_N = 60   # play out the rest of the game only when this few candidates remain (keeps the page quick); with new words
                 # in play, the same number of candidates on the NYT's lists (see _rerank_mode)
LISTED_MARGIN = 0.15     # a word on the NYT's lists is preferred over a new word unless the new word scores this much better
ODDS_MAX_N = 90          # solve-odds are worked out by playing every remaining answer; skipped above this many
ODDS_MASS = 0.98         # ...and only the likeliest answers carrying this share of the weight are played
MAX_SIM_N_NEW = 30      # with new words among the candidates, play out *every* candidate only up to this many (each step costs more)
RERANK_N = 8            # how many of the best-scoring guesses are re-ordered by expected guesses (see analyse)
RERANK_REAL = 4         # ...plus this many of the best-scoring real guesses, if they are not already among them
RERANK_FAMILIAR = 4     # ...and this many of the most familiar fillers that tie with the best filler on information
EXTRA_KNOWN_MAX = 250  # include new words (outside every NYT list) only once this few known words fit the colours
EXTRA_MAX = 3000       # ...and only if this few of them fit (keeps the page quick)
BOT_LIST_SIZE = 3209   # how many possible solutions the NYT's WordleBot said it considered (as of November 2026)
# With the bot's own list loaded (data/nyt_bot_list.txt), answers outside every list become rare: of the 164 answers the NYT
# used after a June 2026 copy of that list, 2 were not on it (about 1.2%). Without the list, about 15% of 2026's answers were
# words outside the old answer list. (Small samples; see new_word_weight.)
NEW_SHARE_NO_LIST = 0.15
NEW_SHARE_WITH_LIST = 0.012
LIST_LOADED_FRACTION = 0.9      # the bot's list counts as loaded when our answers number at least this share of BOT_LIST_SIZE
# Of the valid words that are on none of our lists, the share that turned out to be real NYT answers, by how common the
# word is in everyday English (Zipf scale). Measured once against the NYT WordleBot's own list (40 of 668 words that fit
# one position): a small sample, so a rough guide, not a precise figure. Obscure strings like MOBIE almost never are.
# NOTE: not monotonic. The top band (the very commonest words) is lower than the band below it. Kept as originally set from
# the small sample above; revisit if more WordleBot positions are measured.
NEW_WORD_RATE = ((1.0, 0.007), (1.5, 0.04), (2.0, 0.06), (2.5, 0.12), (3.5, 0.30), (99.0, 0.15))
# How the official WordleBot (with "use knowledge of past solutions" on) discounts an answer used before: roughly nothing
# for the first ~500 days (1.37 years), then a straight climb back to a fresh word's weight by ~1,600 days (4.38 years).
# Fitted to the weights it showed for 22 used words in its screenshots (typical error under 1% of a fresh word's weight);
# an estimate, not a published figure. (An earlier fit, 1.5 to 4.0 years, ran up to 12% high for words used 3 to 4 years ago.)
USED_AGE_START = 500 / 365.25
USED_AGE_FULL = 1600 / 365.25
USED_AGE_FLOOR = 0.01


def age_weight(years: float) -> float:
    """Weight of an answer last used `years` ago, relative to a fresh answer (1.0)."""
    t = (years - USED_AGE_START) / (USED_AGE_FULL - USED_AGE_START)
    return min(1.0, max(USED_AGE_FLOOR, t))


FOREIGN_MARGIN = 1.5     # a word this much commoner in French/Spanish/Italian/German than in English is probably foreign
FOREIGN_FACTOR = 0.1     # ...and counts for a tenth as much (COMME, HOMME, POMME; not BOCCE, which is English too)

NEW_WORD_RATE_UNKNOWN = 0.06   # (used when the optional wordfreq package isn't installed)
N_PATTERNS = 3 ** WORD_LEN          # 243 different colour patterns
ALL_GREEN = N_PATTERNS - 1          # the pattern meaning "you got it"

_DIGIT_EMOJI = {GREY: "⬛", YELLOW: "\U0001f7e8", GREEN: "\U0001f7e9"}
_CHAR_TO_DIGIT = {
    "g": GREEN, "G": GREEN, "2": GREEN, "\U0001f7e9": GREEN,
    "y": YELLOW, "Y": YELLOW, "1": YELLOW, "\U0001f7e8": YELLOW,
    "-": GREY, ".": GREY, "_": GREY, "b": GREY, "B": GREY, "x": GREY, "X": GREY,
    "0": GREY, "⬛": GREY, "⬜": GREY,
}


# --------------------------------------------------------------------------
# Colour patterns
# --------------------------------------------------------------------------
# A pattern is stored as a single number 0..242 ("base 3": each position is
# 0 = grey, 1 = yellow, 2 = green). That makes patterns cheap to compare.

def encode(digits) -> int:
    """[2,0,1,0,0] -> a single pattern number."""
    return sum(d * 3 ** i for i, d in enumerate(digits))


def decode(code: int) -> list[int]:
    """A pattern number -> [d0, d1, d2, d3, d4] with 0/1/2 per position."""
    digits = []
    for _ in range(WORD_LEN):
        digits.append(code % 3)
        code //= 3
    return digits


def pattern_to_emoji(code: int) -> str:
    return "".join(_DIGIT_EMOJI[d] for d in decode(code))


def parse_pattern(text: str) -> int:
    """Turn what you type (e.g. 'g-y--', '2.1..', or coloured squares) into a pattern number."""
    cleaned = [c for c in text.strip() if not c.isspace() and c != "️"]
    try:
        digits = [_CHAR_TO_DIGIT[c] for c in cleaned]
    except KeyError as bad:
        raise ValueError(f"Don't understand the colour character {bad}. Use g (green), y (yellow), - (grey).") from None
    if len(digits) != WORD_LEN:
        raise ValueError(f"A pattern needs exactly {WORD_LEN} colours, got {len(digits)}.")
    return encode(digits)


def score_guess(guess: str, answer: str) -> int:
    """The reference implementation of Wordle's colouring rules, written for clarity.

    The tricky part is repeated letters. Greens are decided first. Each answer
    letter that is NOT matched by a green can then be "used up" by at most one
    yellow, working left to right.
    """
    digits = [GREY] * WORD_LEN
    unmatched = {}                      # answer letters not covered by a green
    for i in range(WORD_LEN):
        if guess[i] == answer[i]:
            digits[i] = GREEN
        else:
            unmatched[answer[i]] = unmatched.get(answer[i], 0) + 1
    for i in range(WORD_LEN):
        if digits[i] == GREEN:
            continue
        if unmatched.get(guess[i], 0) > 0:
            digits[i] = YELLOW
            unmatched[guess[i]] -= 1
    return encode(digits)


def _to_array(words: list[str]) -> np.ndarray:
    return np.array([[ord(c) - 97 for c in w] for w in words], dtype=np.int8).reshape(len(words), WORD_LEN)


def _pattern_matrix_by_answer(guesses: list[str], answers: list[str], G: "np.ndarray | None" = None) -> np.ndarray:
    """Same result as pattern_matrix, but loops over the (few) answers and handles all guesses at once.
    Much faster when there are only a handful of answers, e.g. a short list of remaining candidates."""
    G = _to_array(guesses) if G is None else G          # (callers that already hold the letters can pass them)
    A = _to_array(answers)
    n_guess = len(guesses)
    rows = np.arange(n_guess)
    out = np.zeros((n_guess, len(answers)), dtype=np.uint8)
    for ai in range(len(answers)):
        a = A[ai]
        green = G == a                                                   # (n_guess, 5)
        available = np.tile(np.bincount(a, minlength=26).astype(np.int8), (n_guess, 1))
        for pos in range(WORD_LEN):
            available[rows, G[:, pos]] -= green[:, pos].astype(np.int8)   # greens use up their letter
        code = np.zeros(n_guess, dtype=np.uint8)
        for pos in range(WORD_LEN):
            letter = G[:, pos]
            yellow = (~green[:, pos]) & (available[rows, letter] > 0)
            available[rows, letter] -= yellow.astype(np.int8)
            code += np.where(green[:, pos], 2, yellow.astype(np.uint8)).astype(np.uint8) * np.uint8(3 ** pos)
        out[:, ai] = code
    return out


def pattern_matrix(guesses: list[str], answers: list[str]) -> np.ndarray:
    """Pre-compute the colour pattern for EVERY guess against EVERY answer.

    Result shape: (len(guesses), len(answers)), each entry a pattern number.
    This does exactly what score_guess does, but for all answers at once using
    numpy so the whole table builds in a few seconds. (tests/ checks the two
    methods agree.)
    """
    if len(answers) * 8 < len(guesses):               # few answers: the other loop order is much quicker
        return _pattern_matrix_by_answer(guesses, answers)
    G = _to_array(guesses)
    A = _to_array(answers)
    n_ans = len(answers)
    rows = np.arange(n_ans)

    # How many of each letter does each answer contain?  (n_ans x 26)
    answer_counts = np.zeros((n_ans, 26), dtype=np.int8)
    for pos in range(WORD_LEN):
        answer_counts[rows, A[:, pos]] += 1

    out = np.zeros((len(guesses), n_ans), dtype=np.uint8)
    for gi in range(len(guesses)):
        g = G[gi]
        green = A == g                                   # (n_ans, 5) True where letters match
        available = answer_counts.copy()                 # letters still free to become yellow
        for pos in range(WORD_LEN):
            available[:, g[pos]] -= green[:, pos]        # greens use up their letter
        code = np.zeros(n_ans, dtype=np.uint8)
        for pos in range(WORD_LEN):
            letter = g[pos]
            yellow = (~green[:, pos]) & (available[:, letter] > 0)
            available[:, letter] -= yellow
            code += np.where(green[:, pos], 2, yellow.astype(np.uint8)).astype(np.uint8) * np.uint8(3 ** pos)
        out[gi] = code
    return out


# --------------------------------------------------------------------------
# Hard Mode rules
# --------------------------------------------------------------------------
# In the NYT game's Hard Mode every revealed hint must be used: green letters
# stay in their position, and yellow letters must appear somewhere in the next
# guess. Grey letters may still be reused. Note this is NOT the same as "the
# guess could be the answer" - a hard-mode-legal guess can still be impossible
# as an answer.

_ORDINALS = ["1st", "2nd", "3rd", "4th", "5th"]


def hard_mode_requirements(history):
    """From past (word, code) guesses work out the fixed greens and required letters."""
    greens: dict[int, str] = {}
    need: dict[str, int] = {}
    for word, code in history:
        seen: dict[str, int] = {}
        for pos, (ch, d) in enumerate(zip(word, decode(code))):
            if d == GREEN:
                greens[pos] = ch
            if d in (GREEN, YELLOW):
                seen[ch] = seen.get(ch, 0) + 1
        for ch, count in seen.items():
            need[ch] = max(need.get(ch, 0), count)
    return greens, need


def hard_mode_violation(history, word: str) -> str | None:
    """Return a plain-English reason this word breaks Hard Mode, or None if it's legal."""
    greens, need = hard_mode_requirements(history)
    for pos in sorted(greens):
        if word[pos] != greens[pos]:
            return f"the {_ORDINALS[pos]} letter must be {greens[pos].upper()} (you already found it in green)"
    for ch in sorted(need):
        if word.count(ch) < need[ch]:
            times = "" if need[ch] == 1 else f" {need[ch]} times"
            return f"it must contain {ch.upper()}{times} (you already know it is in the answer)"
    return None


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------

LONG_SHOT_CHANCE = 0.001   # a "possible answer" below this chance counts as a filler (shown as one in the table and explanations)
TIE_MARGIN = 0.02   # a filler must save this many guesses on average before the coach prefers it to a real guess


def band_rate(word: str) -> float:
    """How often unlisted words like this one are on the NYT's list: from how familiar the word is (and whether it looks foreign)."""
    z = familiarity.zipf(word)
    if z is None:
        return NEW_WORD_RATE_UNKNOWN
    rate = NEW_WORD_RATE[-1][1]
    for limit, r in NEW_WORD_RATE:
        if z < limit:
            rate = r
            break
    if familiarity.foreign_margin(word) >= FOREIGN_MARGIN:
        rate *= FOREIGN_FACTOR
    return rate


@dataclass(frozen=True)
class Prior:
    """How likely each kind of word is, relative to a fresh answer-list word (weight 1).

    - `used`/`weight`: answers the NYT has used before. It has reused old answers since Feb 2026 (roughly 1 day in
      10), so a used word is possible but much less likely than a fresh one.
    - `other`: how likely a word on the NYT's list but not on ours is, relative to a fresh word, if it is on the list at
      all. The NYT also uses brand-new words (about 1 day in 7 in 2026, e.g. MOXIE). Most valid words are not on its
      list, so each word's weight is scaled by NEW_WORD_RATE (familiar-sounding words are far likelier to be on it than
      strings like MOBIE). 0 switches new words off."""
    used: frozenset
    weight: float
    other: float = 0.0
    by_word: tuple = ()        # ((word, weight), ...) - a used word's own weight (from how long ago it was used)
    rates: dict = field(default=None, compare=False, hash=False, repr=False)   # {unlisted word: multiplier} from answerlike
    _map: dict = field(default=None, compare=False, hash=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "_map", dict(self.by_word))

    def of(self, word: str) -> float:
        if word in self._map:
            return self._map[word]
        return self.weight if word in self.used else 1.0

    def of_other(self, word: str) -> float:
        """Weight of a word on no NYT list: `other` times how often unlisted words like it turned out to be answers
        (from how familiar it is, band_rate), nudged up or down by how answer-like it looks (answerlike)."""
        r = band_rate(word)
        if self.rates:
            r *= self.rates.get(word, 1.0)
        return self.other * r


def make_prior(used, weight: float, answers=None, other: float = 0.0, by_word=None, rates=None) -> "Prior | None":
    """A Prior, or None when it would change nothing (no used-before effect and no new words).

    `by_word` ({word: weight}) gives used words their own weights (see age_weight); words missing from it use `weight`."""
    ans = None if answers is None else set(answers)
    used = frozenset(used if ans is None else (w for w in used if w in ans))
    other = max(float(other), 0.0)
    own = tuple(sorted((w, float(x)) for w, x in (by_word or {}).items() if w in used))
    changes = any(x < 1 for _, x in own)
    if (not used or (weight >= 1 and not changes)) and other <= 0:
        return None
    return Prior(used, max(float(weight), 1e-6) if (used and weight < 1) else 1.0, other, own if changes else (), rates)


@dataclass(frozen=True)
class GuessStats:
    word: str
    entropy: float             # expected information gained, in bits
    expected_remaining: float  # average number of candidates left after this guess
    worst_case: int            # candidates left in the unluckiest outcome
    p_win: float               # chance this very guess is correct (1/n if all candidates are equally likely)
    is_candidate: bool         # could this word be the answer?
    score: float               # information score = entropy + p_win (the order may differ once the rest of the game is simulated)
    rank: int                  # position by information score (1 = highest); 0 if not a legal guess (Hard Mode).
                               # The coach's pick can sit lower when few words are left and the guesses are
                               # ordered by expected guesses to finish instead (see analyse).
    legal: bool


@dataclass
class Analysis:
    history: list
    hard_mode: bool
    pool: str                  # "answers" or "all" - which word list the candidates came from
    candidates: list[str]
    n: int
    bits_remaining: float
    top: list[GuessStats]
    best: GuessStats | None
    legal_count: int
    contradiction: bool        # True if no word fits the colours (a colour was probably mis-entered)
    note: str = ""
    options: dict = field(default_factory=dict)   # best real guess vs best filler, and their expected guesses (see _options)
    weighted: bool = False     # True when used-before answers were given less weight (see Prior)
    n_known: int = 0           # how many candidates come from the NYT's lists (the rest are new words, see Prior)


@dataclass
class _Computed:
    cand_words: list[str]
    sub: np.ndarray            # patterns: every guess vs each candidate
    is_cand: np.ndarray        # bool per guess word
    entropy: np.ndarray
    exp_rem: np.ndarray
    worst: np.ndarray
    pool: str
    note: str = ""
    wvec: "np.ndarray | None" = None   # likelihood weight of each candidate (None = all equal)
    cand_gi: "np.ndarray | None" = None  # index in self.guesses of each candidate
    n_known: int = 0                     # candidates from the NYT's lists; any others are new words


class WordleEngine:
    CHUNK = 1500   # how many guesses to score at once (keeps memory small)

    def __init__(self, answers: list[str], guesses: list[str]):
        self.answers = sorted(set(answers))
        self.guesses = sorted(set(guesses) | set(self.answers))
        self.guess_index = {w: i for i, w in enumerate(self.guesses)}
        self.answer_index = {w: i for i, w in enumerate(self.answers)}
        self.M = pattern_matrix(self.guesses, self.answers)
        self._ans_to_guess = np.array([self.guess_index[w] for w in self.answers])
        self._is_listed = np.zeros(len(self.guesses), dtype=bool)      # which guesses are on the answer list
        self._is_listed[self._ans_to_guess] = True
        letters = _to_array(self.guesses)
        self._letters = letters
        counts = np.zeros((len(self.guesses), 26), dtype=np.int8)
        rows = np.arange(len(self.guesses))
        for pos in range(WORD_LEN):
            counts[rows, letters[:, pos]] += 1
        self._letter_counts = counts
        self._cache: dict = {}
        self._new_rates = None
        self._answer_set = frozenset(self.answers)
        self._xcache: dict = {}
        self._rowcache: dict = {}
        self._sim_memos: dict = {}

    # ---------------------------------------------------------------- input
    def normalise_history(self, history):
        """Accept [(word, 'g-y--'), ...] or [(word, 17), ...]; return [(word, code)]."""
        clean = []
        for word, pattern in history:
            w = word.strip().lower()
            if len(w) != WORD_LEN or not w.isalpha():
                raise ValueError(f"'{word}' isn't a {WORD_LEN}-letter word.")
            if w not in self.guess_index:
                raise ValueError(f"'{w.upper()}' isn't in my word list, so I can't use it. (It may not be a valid Wordle guess.)")
            code = pattern if isinstance(pattern, int) else parse_pattern(pattern)
            clean.append((w, code))
        return clean

    # ----------------------------------------------------------- candidates
    def legal_guesses(self, history, hard_mode: bool) -> list[str]:
        """Every word you may play next (all valid guesses, or only those Hard Mode allows)."""
        if not hard_mode:
            return list(self.guesses)
        mask = self._legal_mask(self.normalise_history(history))
        return [w for w, ok in zip(self.guesses, mask) if ok]

    def _legal_mask(self, history) -> np.ndarray:
        """Which guesses are allowed in Hard Mode given the history."""
        greens, need = hard_mode_requirements(history)
        mask = np.ones(len(self.guesses), dtype=bool)
        for pos, ch in greens.items():
            mask &= self._letters[:, pos] == ord(ch) - 97
        for ch, count in need.items():
            mask &= self._letter_counts[:, ord(ch) - 97] >= count
        return mask

    def _row(self, word: str) -> np.ndarray:
        """Colour pattern `word` gives against every guess word, remembered for next time."""
        row = self._rowcache.get(word)
        if row is None:
            row = pattern_matrix([word], self.guesses)[0]
            if len(self._rowcache) >= 3000:
                self._rowcache.pop(next(iter(self._rowcache)))
            self._rowcache[word] = row
        return row

    def _patterns_vs(self, words: list[str]) -> np.ndarray:
        """Colour patterns of every guess against each of `words` (reuses the stored letters of the guess list)."""
        if len(words) * 8 < len(self.guesses):
            return _pattern_matrix_by_answer(self.guesses, words, self._letters)
        return pattern_matrix(self.guesses, words)

    def new_word_rates(self) -> dict:
        """{unlisted valid word: multiplier} from how answer-like each looks (answerlike), gently applied on top of the
        familiarity band rate: between half and double. {} if wordfreq is missing."""
        if self._new_rates is None:
            raw = answerlike.unlisted_rates(self.answers, self.guesses)
            self._new_rates = {w: min(2.0, max(0.5, r ** 0.5)) for w, r in raw.items()}
        return self._new_rates

    @property
    def bot_list_loaded(self) -> bool:
        """True when our answers already cover (nearly) the whole WordleBot list, i.e. data/nyt_bot_list.txt is in use."""
        return len(self.answers) >= LIST_LOADED_FRACTION * BOT_LIST_SIZE

    def new_word_weight(self, used, new_share: float | None = None, fresh_share: float = 0.75) -> float:
        """How likely a new word is, relative to a fresh answer-list word, given that it is on the NYT's list.

        Without the bot's list, about 15% of this year's NYT answers were words outside the old list and about 75% were
        fresh old-list words (the rest repeats). The NYT's list holds about BOT_LIST_SIZE words, so roughly BOT_LIST_SIZE
        minus ours are new words still to come. Spreading each share over its words gives the ratio:
        (new_share / fresh_share) x (fresh words) / (new words). A rough estimate, not an NYT figure.

        When our answers already cover the bot's list (data/nyt_bot_list.txt is loaded), words outside every list are
        rare, so new_share is NEW_SHARE_WITH_LIST instead (the leftover "new" words are then mostly the bot's
        past-tense forms and the occasional word the NYT adds later)."""
        if new_share is None:
            new_share = NEW_SHARE_WITH_LIST if self.bot_list_loaded else NEW_SHARE_NO_LIST
        key = ("nw", len(used), new_share, fresh_share)
        if key not in self._xcache:
            fresh = max(sum(1 for w in self.answers if w not in used), 1)
            new_pool = max(BOT_LIST_SIZE - len(self.answers), 150)
            self._xcache[key] = (new_share / fresh_share) * fresh / new_pool
        return self._xcache[key]

    def _new_word_fits(self, history) -> list[str]:
        """Valid guess words that fit every colour but are on no NYT list (not in the answer list).

        Each step only has to filter the previous step's list by the newest guess, which keeps this quick."""
        key = tuple(history)
        if key not in self._xcache:
            hw, code = history[-1]
            if len(history) == 1:
                keep = self._row(hw) == code
                keep[self._ans_to_guess] = False
                found = [self.guesses[i] for i in np.nonzero(keep)[0]]
            else:
                parent = self._new_word_fits(history[:-1])
                found = [w for w, c in zip(parent, pattern_matrix([hw], parent)[0]) if c == code] if parent else []
            self._xcache[key] = found
            while len(self._xcache) > 400:
                self._xcache.pop(next(iter(self._xcache)))
        return self._xcache[key]

    def _compute(self, history, pool: str, prior: "Prior | None" = None) -> _Computed:
        key = (tuple(history), pool, prior)
        if key in self._cache:
            return self._cache[key]

        note = ""
        cand_words: list[str] = []
        sub = None
        is_cand = np.zeros(len(self.guesses), dtype=bool)
        used_pool = "answers"
        wvec = None
        cand_gi = None
        n_known = 0

        if pool == "answers":
            keep = np.ones(len(self.answers), dtype=bool)
            for word, code in history:
                keep &= self.M[self.guess_index[word]] == code
            idx = np.nonzero(keep)[0]
            if len(idx):
                cand_words = [self.answers[i] for i in idx]
                sub = self.M if len(idx) == len(self.answers) else self.M[:, idx]
                cand_gi = self._ans_to_guess[idx]
                is_cand[cand_gi] = True
                if prior is not None:
                    w = np.array([prior.of(x) for x in cand_words])
                    if not np.all(w == w[0]):            # all equal -> same as unweighted, keep the fast path
                        wvec = w
                n_known = len(cand_words)
                if prior is not None and prior.other > 0 and history and n_known <= EXTRA_KNOWN_MAX:
                    extras = self._new_word_fits(history)
                    if 0 < len(extras) <= EXTRA_MAX:
                        base = np.array([prior.of(x) for x in cand_words])
                        wvec = np.concatenate([base, [prior.of_other(x) for x in extras]])
                        sub = np.hstack([sub, self._patterns_vs(extras)])
                        cand_words = cand_words + extras
                        cand_gi = np.concatenate([cand_gi, [self.guess_index[x] for x in extras]])
                        is_cand[cand_gi] = True

        if sub is None:
            # Either the user asked for the full list, or no answer in my (possibly
            # out-of-date) answer list fits the colours. Search every valid guess word.
            used_pool = "all"
            keep_all = np.ones(len(self.guesses), dtype=bool)
            for hw, code in history:
                keep_all &= self._row(hw) == code
            cand_words = [self.guesses[i] for i in np.nonzero(keep_all)[0]]
            if pool == "answers" and cand_words:
                if prior is not None and prior.other > 0:
                    note = ("None of the words on the NYT's lists fit those colours, so I'm looking at other valid words - the "
                            "NYT sometimes uses brand-new ones (like MOXIE). Familiar-looking words count for more. The word "
                            "lists may also be out of date - try 'Check for word list updates'.")
                else:
                    note = ("None of the words in my answer list fit those colours, so I widened the search to every "
                            "valid guess word. The answer list may be out of date - try 'Check for word list updates'.")
            if cand_words:
                sub = self._patterns_vs(cand_words)
                cand_gi = np.array([self.guess_index[w] for w in cand_words])
                is_cand[cand_gi] = True
                if pool == "answers" and prior is not None and prior.other > 0:
                    # nothing on the NYT's lists fits: prefer real-looking words to strings like MOBIE
                    w = np.array([prior.of_other(x) for x in cand_words])
                    if not np.all(w == w[0]):
                        wvec = w
            else:
                sub = np.zeros((len(self.guesses), 0), dtype=np.uint8)

        entropy, exp_rem, worst = self._stats(sub, wvec)
        comp = _Computed(cand_words, sub, is_cand, entropy, exp_rem, worst, used_pool, note, wvec, cand_gi,
                         n_known if used_pool == "answers" else 0)
        if len(self._cache) >= 6:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = comp
        return comp

    def _stats(self, sub: np.ndarray, wvec: "np.ndarray | None" = None):
        """For each guess: entropy, expected remaining candidates, worst-case group size.

        With `wvec` (likelihood weights) the entropy and the expectation use each candidate's weight; group
        sizes are still counted in words."""
        n_guess, n = sub.shape
        entropy = np.zeros(n_guess)
        exp_rem = np.zeros(n_guess)
        worst = np.zeros(n_guess, dtype=np.int64)
        if n == 0:
            return entropy, exp_rem, worst
        total = float(wvec.sum()) if wvec is not None else float(n)
        for start in range(0, n_guess, self.CHUNK):
            block = sub[start:start + self.CHUNK].astype(np.int32)
            r = block.shape[0]
            block += (np.arange(r, dtype=np.int32) * N_PATTERNS)[:, None]
            # counts[g, p] = how many candidates give guess g the pattern p
            counts = np.bincount(block.ravel(), minlength=r * N_PATTERNS).reshape(r, N_PATTERNS)
            if wvec is None:
                mass = counts.astype(np.float64)
            else:   # mass[g, p] = total likelihood weight of those candidates
                mass = np.bincount(block.ravel(), weights=np.tile(wvec, r), minlength=r * N_PATTERNS).reshape(r, N_PATTERNS)
            p = mass / total
            with np.errstate(divide="ignore", invalid="ignore"):
                plogp = np.where(mass > 0, p * np.log2(p), 0.0)
            entropy[start:start + r] = -plogp.sum(axis=1) + 0.0      # "+ 0.0" turns -0.0 into 0.0
            exp_rem[start:start + r] = (p * counts).sum(axis=1)       # = sum(size^2)/n when all are equally likely
            worst[start:start + r] = counts.max(axis=1)
        return entropy, exp_rem, worst

    # ------------------------------------------------------------- analysis
    def _ranking(self, comp: _Computed, history, hard_mode: bool):
        n = len(comp.cand_words)
        legal = self._legal_mask(history) if hard_mode else np.ones(len(self.guesses), dtype=bool)
        p_win = np.zeros(len(self.guesses))
        if n:
            p_win[comp.cand_gi] = (1.0 / n) if comp.wvec is None else comp.wvec / comp.wvec.sum()
        score = np.round(comp.entropy + p_win, 9)
        masked = np.where(legal, score, -np.inf)
        # best score first; ties -> possible answers first, then alphabetical
        order = np.lexsort((np.arange(len(self.guesses)), -comp.is_cand.astype(int), -masked))
        rank = np.zeros(len(self.guesses), dtype=np.int64)
        rank[order] = np.arange(1, len(self.guesses) + 1)
        rank[~legal] = 0
        return legal, p_win, score, order, rank

    def _make_stats(self, gi: int, comp, legal, p_win, score, rank) -> GuessStats:
        return GuessStats(
            word=self.guesses[gi], entropy=float(comp.entropy[gi]),
            expected_remaining=float(comp.exp_rem[gi]), worst_case=int(comp.worst[gi]),
            p_win=float(p_win[gi]), is_candidate=bool(comp.is_cand[gi]),
            score=float(score[gi]), rank=int(rank[gi]), legal=bool(legal[gi]))

    def analyse(self, history, hard_mode: bool = False, pool: str = "answers", top: int = 10,
                refine: bool = True, real_only: bool = False, prior: "Prior | None" = None) -> Analysis:
        """Rank the next guesses.

        With `refine` on and few candidates left (see MAX_SIM_N and _rerank_mode), the coach also
        plays out the rest of the game for the RERANK_N best-scoring guesses (plus the best real
        guesses, a few familiar fillers that tie, and the best real guess and filler) and orders
        them by how many guesses they need on average, like the official WordleBot; the headline
        is the first of them. With many candidates left the information score decides. Guesses
        Hard Mode does not allow are never moved above legal ones, and a word already played is
        not offered.

        With `real_only` on, the headline and the top list are limited to words that could be the
        answer (the real-guess-vs-filler panel still shows both).

        With a `prior`, answers the NYT has used before count for less (see Prior) in the entropy, the win
        chance and the simulation.
        """
        history = self.normalise_history(history)
        top = max(1, top)
        comp = self._compute(history, pool, prior)
        n = len(comp.cand_words)
        if n == 0:
            return Analysis(history, hard_mode, comp.pool, [], 0, 0.0, [], None, 0, True,
                            "No word fits those colours. Double-check the colours you entered for each guess.")
        legal, p_win, score, order, rank = self._ranking(comp, history, hard_mode)
        n_legal = int(legal.sum())
        shown = legal & comp.is_cand if real_only else None
        # Take a few more than will be shown: when the rest of the game can be simulated, the list is re-ordered below.
        take = max(top, RERANK_N) if refine else top
        played = {self.guess_index[w] for w, _ in history}      # a word you already played tells you nothing new
        if shown is not None and shown.any():
            picks = [int(gi) for gi in order if shown[gi]][:take]
        else:
            picks = []
            for gi in order:
                gi = int(gi)
                if gi not in played or comp.is_cand[gi]:      # (a played word that is still a candidate was the answer)
                    picks.append(gi)
                    if len(picks) == take:
                        break
        rerank = self._rerank_mode(comp, refine)
        if shown is None and rerank:   # also weigh the best few real guesses, however the information score ranks them
            more = []
            for gi in order:
                gi = int(gi)
                # (when only listed words are played out, a "real guess" is a candidate that is on the NYT lists)
                if (legal[gi] and comp.is_cand[gi] and gi not in picks
                        and (rerank != "known" or self.guesses[gi] in self._answer_set)):
                    more.append(gi)
                    if len(more) == RERANK_REAL:
                        break
            picks += more
            # Many fillers can split the words in exactly the same way; which one is shown should not be an accident of the
            # alphabet. Add the most familiar of the fillers that tie with the best-scoring one, so they can be compared.
            f0 = next((gi for gi in picks if not comp.is_cand[gi] and legal[gi]), None)
            if f0 is not None:
                tied = [int(gi) for gi in order[:2000] if legal[gi] and not comp.is_cand[gi] and int(gi) not in played
                        and abs(score[gi] - score[f0]) < 1e-9 and int(gi) not in picks]
                tied.sort(key=lambda gi: -(familiarity.zipf(self.guesses[gi]) or 0.0))
                picks += tied[:RERANK_FAMILIAR]
        stats = [self._make_stats(gi, comp, legal, p_win, score, rank) for gi in picks]
        # The simulation is skipped when candidates came from the full word list (too slow, and those words are unlikely anyway).
        options = self._options(comp, history, legal, p_win, score, rank, hard_mode, pool,
                                simulate=refine and comp.pool == "answers", prior=prior)
        mode = self._rerank_mode(comp, refine)
        if mode:
            # With few words left, order the guesses by how many guesses they need to finish on average (what the
            # official WordleBot does), not by the information score. A real guess gets TIE_MARGIN of benefit of the doubt.
            known_only = mode == "known"
            memo = self._sim_memo(hard_mode, pool, prior)
            for k in ("guess", "filler"):
                if options[k] and not (real_only and shown.any() and k == "filler") and all(options[k].word != t.word for t in stats):
                    stats.append(options[k])
            full = options["expected"] or {}        # (the panel's own two figures, when they were worked out)
            need = {s.word: full[s.word] if (s.word in full and not known_only) else
                    (self._expected_guesses(history, s.word, hard_mode, pool, memo, prior, known_only) if s.legal else 99.0)
                    for s in stats}
            # Within each kind, equal expected guesses (to the hundredth of a guess, as the WordleBot shows them) are ordered with
            # the more familiar word first. Between the kinds, a real guess wins unless a filler saves MORE than TIE_MARGIN
            # guesses (compared unrounded, so rounding cannot blur the margin).
            def kind_order(group):
                return sorted(group, key=lambda s: (not s.legal, round(need[s.word], 2),
                                                    -(familiarity.zipf(s.word) or 0.0), -s.score, s.word))
            # (When only the NYT-listed words are played out, a word on no list counts as a filler: the figures treat it as one.
            # With "real guesses only" it is still a real guess, since the player asked for words that could be the answer.)
            listed_real = any(s.is_candidate and s.legal and s.word in self._answer_set for s in stats)

            # (A long shot, a possible answer under a 1 in 1,000 chance, is a filler here too, so it gets no benefit of the doubt;
            # unless nothing with a genuine chance is in the list, or the player asked for real guesses only.)
            any_chance = any(s.is_candidate and s.legal and s.p_win >= LONG_SHOT_CHANCE for s in stats)

            def is_real(s):
                return (s.is_candidate and (real_only or not known_only or not listed_real or s.word in self._answer_set)
                        and (real_only or not any_chance or s.p_win >= LONG_SHOT_CHANCE))
            reals = kind_order([s for s in stats if is_real(s)])
            fillers = kind_order([s for s in stats if not is_real(s)])
            stats = []
            while reals or fillers:
                take_real = bool(reals) and (not fillers or need[reals[0].word] <= need[fillers[0].word] + TIE_MARGIN + 1e-9)
                stats.append((reals if take_real else fillers).pop(0))
            # the panel's "real guess" and "filler" are the best of each kind by the same measure, so the headline is one of them
            g = next((s for s in stats if is_real(s)), None)
            f = next((s for s in stats if not is_real(s)), None)
            # A long shot (a possible answer under a 1 in 1,000 chance) is a filler for the panel: pair the best word with a
            # genuine chance against the best filler, long shots included. (Only the panel's labels change, not the order.)
            if g and g.p_win < LONG_SHOT_CHANCE and not real_only:
                g2 = next((s for s in stats if is_real(s) and s.p_win >= LONG_SHOT_CHANCE), None)
                if g2:
                    g = g2
                    f = next((s for s in stats if s is not g and (not is_real(s) or s.p_win < LONG_SHOT_CHANCE)), f)
            if g and options["guess"]:
                options["guess"] = g
                if options["filler"] and options["filler"].word == g.word:     # (a long shot can be both: pick another filler)
                    m = legal & (~comp.is_cand | (p_win < LONG_SHOT_CHANCE))
                    for w, _ in history:
                        m[self.guess_index[w]] = False
                    m[self.guess_index[g.word]] = False
                    fi = self._best_where(m, rank)
                    options["filler"] = self._make_stats(fi, comp, legal, p_win, score, rank) if fi is not None else None
                    options["expected"] = None
                if real_only and shown.any():    # (no filler is listed then; the panel still follows the headline's real guess)
                    options["expected_known"] = None
                    fw = options["filler"].word if options["filler"] else None
                    options["expected"] = ({w: self._expected_guesses(history, w, hard_mode, pool, memo, prior)
                                            for w in (g.word, fw) if w} if fw and n <= self._sim_limit(comp) else None)
            if g and f and options["guess"] and options["filler"]:
                options["guess"], options["filler"] = g, f
                if known_only:       # the figures the ordering used (only the words on the NYT lists are played)
                    options["expected_known"] = {g.word: need[g.word], f.word: need[f.word]}
                if n <= self._sim_limit(comp):      # the panel's figures count every possible answer, new words included
                    options["expected"] = {w: (need[w] if not known_only else
                                               self._expected_guesses(history, w, hard_mode, pool, memo, prior))
                                           for w in (g.word, f.word)}
        # A filler that splits nothing (0 bits) is not a guess at all: with one word left, only that word is listed.
        stats = [s for s in stats if s.is_candidate or s.entropy > 1e-9] or stats
        if hard_mode:      # a word Hard Mode does not allow is never suggested, even when few legal words are left to fill the list
            stats = [s for s in stats if s.legal] or stats
        stats = stats[:top]
        if stats and not mode and stats[0].is_candidate and stats[0].word not in self._answer_set:
            # the best guess is a new word (on no NYT list): a listed word that scores nearly as well is the safer pick
            # (not when the order came from playing the game out, which has already weighed the listed words)
            for gi in order[:300]:
                gi = int(gi)
                w = self.guesses[gi]
                if not (legal[gi] and comp.is_cand[gi] and w in self._answer_set):
                    continue
                if score[gi] >= stats[0].score - LISTED_MARGIN:
                    pick = self._make_stats(gi, comp, legal, p_win, score, rank)
                    stats = ([pick] + [x for x in stats if x.word != pick.word])[:top]
                    old_g = options["guess"]
                    if old_g is not None and old_g.is_candidate and old_g.word != pick.word:
                        options["guess"] = pick
                        if options["expected"]:       # the panel's real guess changed: refresh its figure
                            keep = {w: v for w, v in options["expected"].items() if w != old_g.word}
                            keep[pick.word] = self._expected_guesses(history, pick.word, hard_mode, pool,
                                                                     self._sim_memo(hard_mode, pool, prior), prior)
                            options["expected"] = keep
                        if options.get("expected_known"):
                            options["expected_known"] = {**{w: v for w, v in options["expected_known"].items() if w != old_g.word},
                                                         pick.word: self._expected_guesses(history, pick.word, hard_mode, pool,
                                                                                           self._sim_memo(hard_mode, pool, prior), prior, True)}
                break
        if comp.wvec is None:
            bits = math.log2(n)
        else:
            pw = comp.wvec / comp.wvec.sum()
            bits = float(-(pw * np.log2(pw)).sum())
        return Analysis(history, hard_mode, comp.pool, comp.cand_words, n, bits,
                        stats, stats[0] if stats else None, n_legal, False, comp.note, options,
                        weighted=comp.wvec is not None, n_known=comp.n_known)

    def compare(self, history, word: str, hard_mode: bool = False, pool: str = "answers",
                prior: "Prior | None" = None) -> dict:
        """Score the user's own guess against the coach's recommendation."""
        history = self.normalise_history(history)
        word = word.strip().lower()
        if len(word) != WORD_LEN or not word.isalpha():
            raise ValueError(f"'{word}' isn't a {WORD_LEN}-letter word.")
        if word not in self.guess_index:
            raise ValueError(f"'{word.upper()}' isn't in my word list, so it may not be a valid Wordle guess.")
        comp = self._compute(history, pool, prior)
        if not comp.cand_words:
            raise ValueError("No word fits those colours. Double-check the colours you entered.")
        an = self.analyse(history, hard_mode, pool, top=1, prior=prior)
        legal, p_win, score, order, rank = self._ranking(comp, history, hard_mode)
        mine = self._make_stats(self.guess_index[word], comp, legal, p_win, score, rank)
        best = an.best
        n = len(comp.cand_words)
        expected = None
        mode = self._rerank_mode(comp, True)       # the same measure that ordered the coach's pick (all answers, or listed ones only)
        if mode and mine.legal:
            memo = self._sim_memo(hard_mode, pool, prior)
            known_only = mode == "known"
            expected = {mine.word: self._expected_guesses(history, mine.word, hard_mode, pool, memo, prior, known_only)}
            if best.word not in expected:
                expected[best.word] = self._expected_guesses(history, best.word, hard_mode, pool, memo, prior, known_only)
        return {
            "mine": mine, "best": best, "n": n, "candidates": comp.cand_words,
            "n_legal": int(legal.sum()), "expected": expected, "expected_known": mode == "known",
            "violation": hard_mode_violation(history, word) if hard_mode else None,
            "gap_bits": max(0.0, best.score - mine.score),
            "weighted": comp.wvec is not None,
        }

    def word_stats(self, history, word: str, hard_mode: bool = False, pool: str = "answers",
                   prior: "Prior | None" = None) -> GuessStats:
        """The numbers for one particular guess word (used to explain any word picked from the top list)."""
        history = self.normalise_history(history)
        word = word.strip().lower()
        if word not in self.guess_index:
            raise ValueError(f"'{word.upper()}' isn't in my word list.")
        comp = self._compute(history, pool, prior)
        if not comp.cand_words:
            raise ValueError("No word fits those colours.")
        legal, p_win, score, _order, rank = self._ranking(comp, history, hard_mode)
        return self._make_stats(self.guess_index[word], comp, legal, p_win, score, rank)

    def candidate_source(self, history, pool: str = "answers") -> str:
        """"answers" if some word from the answer list fits the colours, else "all" (the search was widened)."""
        return self._compute(self.normalise_history(history), pool).pool

    # ------------------------------------------------- real guess vs filler
    @staticmethod
    def _best_where(mask: np.ndarray, rank: np.ndarray):
        idx = np.nonzero(mask)[0]
        return int(idx[np.argmin(rank[idx])]) if len(idx) else None

    def _rerank_mode(self, comp, refine: bool) -> "str | None":
        """How the top guesses can be ordered by expected guesses: "full" (play out every possible answer), "known" (play only
        the answers on the NYT's lists, like the WordleBot, when new words are also in play), or None (too many words left)."""
        n = len(comp.cand_words)
        if not refine or comp.pool != "answers" or n < 2:
            return None
        if 2 <= comp.n_known < n and comp.n_known <= MAX_SIM_N:
            return "known"
        return "full" if n <= self._sim_limit(comp) else None

    @staticmethod
    def _sim_limit(comp) -> int:
        return MAX_SIM_N if comp.n_known == len(comp.cand_words) else MAX_SIM_N_NEW

    def _options(self, comp, history, legal, p_win, score, rank, hard_mode, pool, simulate=True, prior=None) -> dict:
        """The best legal word that could be the answer ("guess") and the best that could not ("filler")."""
        # the "real guess" is the best word with a genuine chance of being the answer; a long shot (under a 1 in 1,000 chance)
        # is a filler for all practical purposes, so it is only the "real guess" when nothing else could be the answer
        g_i = self._best_where(legal & comp.is_cand & (p_win >= LONG_SHOT_CHANCE), rank)
        if g_i is None:
            g_i = self._best_where(legal & comp.is_cand, rank)
        if g_i is not None and not self._is_listed[g_i]:
            # same rule as the headline pick: a listed word that scores nearly as well beats a new word
            l_i = self._best_where(legal & comp.is_cand & self._is_listed, rank)
            if l_i is not None and score[l_i] >= score[g_i] - LISTED_MARGIN:
                g_i = l_i
        unplayed = np.ones(len(self.guesses), dtype=bool)
        for w, _ in history:
            unplayed[self.guess_index[w]] = False
        # a long shot (a possible answer with under a 1 in 1,000 chance) is a filler for all practical purposes, as in the table
        fill_pool = legal & unplayed & (~comp.is_cand | (p_win < LONG_SHOT_CHANCE))
        if g_i is not None:
            fill_pool[g_i] = False
        f_i = self._best_where(fill_pool, rank)
        guess = self._make_stats(g_i, comp, legal, p_win, score, rank) if g_i is not None else None
        filler = self._make_stats(f_i, comp, legal, p_win, score, rank) if f_i is not None else None
        expected = None
        if simulate and guess and filler and 2 <= len(comp.cand_words) <= self._sim_limit(comp):
            memo = self._sim_memo(hard_mode, pool, prior)
            expected = {guess.word: self._expected_guesses(history, guess.word, hard_mode, pool, memo, prior),
                        filler.word: self._expected_guesses(history, filler.word, hard_mode, pool, memo, prior)}
        return {"guess": guess, "filler": filler, "expected": expected, "expected_known": None}

    def _sim_memo(self, hard_mode: bool, pool: str, prior) -> dict:
        """The remembered advice for simulated positions, shared between requests (a position's advice does not depend on
        which earlier request first reached it)."""
        key = (hard_mode, pool, prior)
        if key not in self._sim_memos:
            if len(self._sim_memos) >= 4:
                self._sim_memos.pop(next(iter(self._sim_memos)))
            self._sim_memos[key] = {}
        memo = self._sim_memos[key]
        if len(memo) > 40000:
            memo.clear()
        return memo

    def _next_word(self, history, hard_mode, pool, memo, prior=None) -> str:
        """The coach's usual advice for a position (used when simulating the rest of a game)."""
        words = None
        key = ("h", tuple(history))
        if pool == "answers":
            keep = np.ones(len(self.answers), dtype=bool)
            for w, code in history:
                keep &= self.M[self.guess_index[w]] == code
            idx = np.nonzero(keep)[0]
            if len(idx):
                words = [self.answers[i] for i in idx]
                key = ("a", idx.tobytes()) if not (hard_mode or (prior is not None and prior.other > 0)) else ("a", idx.tobytes(), tuple(history))
        if key in memo:
            return memo[key]
        if words is not None and len(words) <= 2:
            choice = max(words, key=prior.of) if prior else words[0]   # one or two words left: guess the likelier one
        else:
            choice = self.analyse(history, hard_mode, pool, top=1, refine=False, prior=prior).best.word
        memo[key] = choice
        return choice

    def _expected_guesses(self, history, first_word: str, hard_mode: bool, pool: str, memo: dict,
                          prior: "Prior | None" = None, known_only: bool = False) -> float:
        """Average guesses needed to finish (counting `first_word`), if you follow the coach's advice after the first
        guess. Each remaining candidate counts by its likelihood (all equal unless a `prior` is given).

        With `known_only`, only the answers on the NYT's lists are played (like the official WordleBot, which ignores new
        words); that is much quicker when many new words fit."""
        comp = self._compute(history, pool, prior)
        cands = comp.cand_words
        weights = comp.wvec if comp.wvec is not None else np.ones(len(cands))
        if known_only and 0 < comp.n_known < len(cands):
            cands, weights = cands[:comp.n_known], weights[:comp.n_known]
        total = 0.0
        for answer, weight in zip(cands, weights):
            h = list(history)
            word, steps = first_word, 0
            while steps < 12:
                steps += 1
                code = score_guess(word, answer)
                if code == ALL_GREEN:
                    break
                h.append((word, code))
                word = self._next_word(h, hard_mode, pool, memo, prior)
            total += steps * weight
        return float(total / weights.sum())

    def solve_odds(self, history, first_word: str, hard_mode: bool = False, pool: str = "answers",
                   prior: "Prior | None" = None, last_turn: int = 6) -> dict | None:
        """Chances of finishing by each guess if you play `first_word` now and then follow the coach's advice.

        Returns {"turn": the guess number `first_word` would be, "by": {guess number: cumulative chance}, "lost": chance
        of needing more than `last_turn` guesses, "coverage": share of the likelihood actually played}, or None when
        too many words are left (ODDS_MAX_N) or none fit. Answers are weighted by the prior; the unlikeliest are skipped
        (ODDS_MASS), so with new words in play the numbers are estimates."""
        history = self.normalise_history(history)
        if len(history) >= last_turn:
            return None                       # no guesses left, so there is nothing to forecast
        comp = self._compute(history, pool, prior)
        cands = comp.cand_words
        if not cands or len(cands) > ODDS_MAX_N:
            return None
        weights = np.asarray(comp.wvec if comp.wvec is not None else np.ones(len(cands)), dtype=float)
        order = np.argsort(-weights, kind="stable")
        cum = np.cumsum(weights[order]) / weights.sum()
        keep = order[: int(np.searchsorted(cum, ODDS_MASS)) + 1]
        memo = self._sim_memo(hard_mode, pool, prior)
        turn0 = len(history) + 1
        done = {t: 0.0 for t in range(turn0, last_turn + 1)}
        lost = 0.0
        played = float(weights[keep].sum())
        for i in keep:
            answer, wt = cands[i], float(weights[i])
            h = list(history)
            word, guess_no = first_word, turn0 - 1
            solved_at = None
            while guess_no < last_turn:
                guess_no += 1
                code = score_guess(word, answer)
                if code == ALL_GREEN:
                    solved_at = guess_no
                    break
                h.append((word, code))
                word = self._next_word(h, hard_mode, pool, memo, prior)
            if solved_at is None:
                lost += wt
            else:
                for t in range(solved_at, last_turn + 1):
                    done[t] += wt
        return {"turn": turn0, "by": {t: v / played for t, v in done.items()}, "lost": lost / played,
                "coverage": played / float(weights.sum())}

    def suggest_fixes(self, history, limit: int = 3, examples: int = 4) -> list[dict]:
        """When no word fits the colours: the single-tile changes that would make some word fit.

        A mis-clicked tile is the usual cause, so this tries changing one tile at a time (newest guess first) and
        reports the changes that leave words, with words from the NYT's lists ranked ahead of other valid words.
        Each is {guess: index, word, position: 0-4, letter, was, now ('g'/'y'/'-'), count, examples}."""
        history = self.normalise_history(history)
        sym = {GREY: "-", YELLOW: "y", GREEN: "g"}
        listed = np.zeros(len(self.guesses), dtype=bool)
        listed[[self.guess_index[w] for w in self.answers]] = True
        rows = [self._row(w) for w, _ in history]
        found = []
        for gi in range(len(history)):
            others = np.ones(len(self.guesses), dtype=bool)
            for k, (_w, code) in enumerate(history):
                if k != gi:
                    others &= rows[k] == code
            if not others.any():
                continue
            word, code = history[gi]
            digits = decode(code)
            for pos in range(WORD_LEN):
                for now in (GREY, YELLOW, GREEN):
                    if now == digits[pos]:
                        continue
                    trial = list(digits)
                    trial[pos] = now
                    fit = others & (rows[gi] == encode(trial))
                    count = int(fit.sum())
                    if not count:
                        continue
                    idx = np.nonzero(fit)[0]
                    known = [self.guesses[i] for i in idx if listed[i]]
                    pool = known or [self.guesses[i] for i in idx]
                    pool.sort(key=lambda x: (-(familiarity.zipf(x) or 0.0), x))
                    found.append({"guess": gi, "word": word, "position": pos, "letter": word[pos],
                                  "was": sym[digits[pos]], "now": sym[now], "count": count,
                                  "listed": len(known), "examples": pool[:examples]})
        found.sort(key=lambda f: (-(f["listed"] > 0), -f["guess"], -f["listed"], -f["count"], f["position"]))
        return found[:limit]

    def letter_shares(self, history, pool: str = "answers", prior: "Prior | None" = None, per_position: int = 8) -> dict:
        """How common each letter is among the words that still fit the colours (for the "Letters left" card).

        It uses the same words and the same likelihood weights as the coach's advice. A letter counts once per word, however
        many times the word repeats it. Returns:
          n          how many words still fit (0 if the colours contradict each other)
          letters    [{letter, share}] for every letter that appears in at least one fitting word, most common first
          positions  five lists (one per place in the word) of the `per_position` most common letters for that place
          found      {letter: 2 or 1}: green (2) or yellow (1) somewhere in your guesses, so the page can colour it
          note       a plain-language note when the coach had to look beyond its usual words (same as the advice shows)
        A share is the fraction (0 to 1) of the likelihood weight of the fitting words that holds the letter."""
        history = self.normalise_history(history)
        found: dict[str, int] = {}
        for word, code in history:
            for ch, d in zip(word, decode(code)):
                if d > found.get(ch, 0):
                    found[ch] = d
        comp = self._compute(history, pool, prior)
        words = comp.cand_words
        if not words:
            return {"n": 0, "letters": [], "positions": [[] for _ in range(WORD_LEN)], "found": found, "note": comp.note or ""}
        w = np.asarray(comp.wvec, dtype=float) if comp.wvec is not None else np.ones(len(words))
        total = float(w.sum())
        grid = np.array([[ord(ch) - 97 for ch in x] for x in words])             # one row per word, one column per place
        present = np.zeros((len(words), 26), dtype=bool)
        for place in range(WORD_LEN):
            present[np.arange(len(words)), grid[:, place]] = True
        share = np.minimum((present * w[:, None]).sum(axis=0) / total, 1.0)
        order = sorted((i for i in range(26) if share[i] > 0), key=lambda i: (-share[i], i))
        positions = []
        for place in range(WORD_LEN):
            by = np.minimum(np.bincount(grid[:, place], weights=w, minlength=26) / total, 1.0)
            top = sorted((i for i in range(26) if by[i] > 0), key=lambda i: (-by[i], i))[:per_position]
            positions.append([{"letter": chr(97 + i), "share": float(by[i])} for i in top])
        return {"n": len(words), "letters": [{"letter": chr(97 + i), "share": float(share[i])} for i in order],
                "positions": positions, "found": found, "note": comp.note or ""}

    def outcome_groups(self, history, word: str, pool: str = "answers", limit: int = 6, examples: int = 80):
        """How a guess would split the listed candidates: [{pattern, emoji, count, examples}, ...]."""
        history = self.normalise_history(history)
        comp = self._compute(history, pool)
        row = comp.sub[self.guess_index[word.strip().lower()]]
        groups = []
        for code in np.unique(row):
            members = [comp.cand_words[i] for i in np.nonzero(row == code)[0]]
            groups.append({"code": int(code), "emoji": pattern_to_emoji(int(code)),
                           "count": len(members), "examples": members[:examples]})
        groups.sort(key=lambda g: (-g["count"], g["code"]))
        # `total` counts only the words this split covers: listed words, since unlisted "new" words are not in the pool.
        return {"groups": groups[:limit], "total_groups": len(groups), "total": sum(g["count"] for g in groups)}
