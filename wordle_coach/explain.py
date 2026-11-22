"""explain.py - turns the engine's numbers into plain-English teaching text.

Every explanation comes in two layers:
  * "simple"    - a few short sentences, no jargon
  * "technical" - the maths behind it (bits, expected remaining, etc.)
"""
from __future__ import annotations

import math

from .engine import GREEN, GREY, LISTED_MARGIN, LONG_SHOT_CHANCE, TIE_MARGIN, YELLOW, decode


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def letter_knowledge(history):
    """What the colours so far tell us about each letter.

    Returns three sets: letters seen green, letters seen yellow, and letters that
    were only ever grey (ruled out - apart from repeat-letter quirks).
    """
    green, yellow, grey_only = set(), set(), set()
    for word, code in history:
        for ch, d in zip(word, decode(code)):
            if d == GREEN:
                green.add(ch)
            elif d == YELLOW:
                yellow.add(ch)
    for word, code in history:
        for ch, d in zip(word, decode(code)):
            if d == GREY and ch not in green and ch not in yellow:
                grey_only.add(ch)
    return green, yellow, grey_only


def tested_letters(history) -> set[str]:
    return {ch for word, _ in history for ch in word}


def share_with_letter(cands: list[str], ch: str) -> float:
    return sum(ch in w for w in cands) / len(cands) if cands else 0.0


def _letter_phrase(letters, cands) -> str:
    parts = [f"{c.upper()} ({share_with_letter(cands, c):.0%})" for c in letters]
    return ", ".join(parts)


def _join(items) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


# --------------------------------------------------------------------------
OBVIOUS_WIN = 0.5               # at or above this chance of winning the 'Real guess or filler?' card is hidden: just go for the win
DOMINANT_CHANCE = 0.99          # one word this likely is 'almost certainly the answer'
LONG_SHOT = LONG_SHOT_CHANCE      # below this chance a "possible answer" is treated as a filler: it is played for information only


def is_long_shot(stats) -> bool:
    """A word that is technically a possible answer (usually a new word) but has under a 1 in 1,000 chance of being it."""
    return bool(stats.is_candidate and stats.p_win < LONG_SHOT)


def _chance(p: float, fallback_n: int) -> str:
    """"about 91%" for likely words, "about 1 in 40" for long shots, "under 1 in 1,000" for very long ones."""
    if p and p < LONG_SHOT:
        return "under 1 in 1,000"
    if not p:
        return f"about 1 in {fallback_n}"
    if p >= 0.5:
        return f"about {p:.0%}"
    return f"about 1 in {max(1, round(1 / p))}"


def explain_suggestion(analysis, stats, history, real_only: bool = False) -> dict:
    """Why is `stats.word` a good next guess?"""
    cands = analysis.candidates
    n = analysis.n
    word = stats.word
    simple: list[str] = []
    technical: list[str] = []

    # --- where we are
    if not history:
        simple.append(f"Nothing is known yet, so all {n:,} possible answers are still in play. "
                      "The best opening guess is the one whose colours would split them into the most even groups.")
    elif n == 1:
        simple.append(f"Only one word fits all your clues: {cands[0].upper()}. Play it!")
    elif n > 1 and stats.is_candidate and stats.p_win >= DOMINANT_CHANCE:
        others = [c for c in cands if c != word]
        listed = ", ".join(c.upper() for c in others) if len(others) <= 8 else f"{len(others):,} others"
        why = (" not on any NYT list, so each is counted as far less likely; together they have under a 1% chance."
               if getattr(analysis, "n_known", n) == 1 else " very unlikely; together they have under a 1% chance.")
        simple.append(f"{word.upper()} is almost certainly the answer (over 99%). The other {len(others):,} "
                      f"word{'s' if len(others) != 1 else ''} that still fit ({listed}) {'are' if len(others) != 1 else 'is'}{why}")
    elif n <= 8:
        line = f"Only {n} answers are left: {', '.join(c.upper() for c in cands)}."
        if any(not s.is_candidate or s.p_win < LONG_SHOT_CHANCE for s in analysis.top[:10]):      # the table lists some fillers too
            line += (" The Top guesses table below also lists words that can't be the answer (marked Filler), "
                     "because playing one can sometimes tell you more.")
        simple.append(line)
    else:
        simple.append(f"{n:,} possible answers are left.")

    if n > 1:
        # --- what the guess tests
        green, yellow, grey_only = letter_knowledge(history)
        tested = tested_letters(history)
        unique = list(dict.fromkeys(word))
        new = [c for c in unique if c not in tested]
        if new:
            shown = sorted(new, key=lambda c: -share_with_letter(cands, c))
            line = (f"{word.upper()} tests {_plural(len(new), 'new letter')} - "
                    f"{_letter_phrase(shown, cands)}, where the % is how many of the remaining answers contain that letter.")
            if not history:
                line += (" Letters that appear in about half the answers are the most useful to test, because the result "
                         "(in the word or not) is the least predictable.")
            simple.append(line)
        reused = [c for c in unique if c in yellow or c in green]
        if reused:
            simple.append(f"It reuses {_join(c.upper() for c in reused)} (already found) to help pin down where "
                          f"{'it sits' if len(reused) == 1 else 'they sit'}.")
        wasted = [c for c in unique if c in grey_only]
        if wasted:
            simple.append(f"It includes {_join(c.upper() for c in wasted)}, already ruled out. That can still pay off when it "
                          "helps separate look-alike words, or when Hard Mode leaves few legal choices.")

        # --- what to expect
        if stats.worst_case <= 1:
            simple.append("Whatever colours come back, you'll be left with a single word.")
        else:
            simple.append(f"Whatever colours come back, you'd typically be left with about {stats.expected_remaining:.1f} possible "
                          f"answers (worst case {stats.worst_case}).")

        # --- real guess or filler?
        opts = analysis.options or {}
        g, f, exp = opts.get("guess"), opts.get("filler"), opts.get("expected")
        panel = explain_options(analysis, real_only) if g and f and stats.word in (g.word, f.word) else None
        close = bool(panel and panel.get("close"))     # the 'Real guess or filler?' card calls it too close to call
        if close and stats.word == f.word:
            simple.append("This is a filler: it can't be the answer, but it is played purely for the information it gives.")
            simple.append(f"The best real guess, {g.word.upper()}, is about as good here (it could win right now, but typically leaves "
                          f"more words), so this is too close to call. See 'Real guess or filler?' below.")
        elif close:
            simple.append(f"This is a real guess: it could be the answer ({_chance(stats.p_win, n)} chance of winning right now) "
                          "and it also splits the remaining words well.")
            simple.append(f"A filler such as {f.word.upper()} is about as good here (it can't win, but typically leaves fewer words), "
                          "so this is too close to call. See 'Real guess or filler?' below.")
        elif stats.is_candidate and not is_long_shot(stats):
            simple.append(f"This is a real guess: it could be the answer ({_chance(stats.p_win, n)} chance of winning right now) "
                          "and it also splits the remaining words well.")
            fig = opts.get("expected_known") or exp      # the figures the ordering used, when they differ
            if f and fig and f.word in fig and stats.word in fig and stats.p_win < OBVIOUS_WIN:    # the card is hidden above this
                better = fig[stats.word] <= fig[f.word] + TIE_MARGIN
                simple.append(f"A filler such as {f.word.upper()} can't win now, and would finish in about "
                              f"{fig[f.word]:.2f} guesses on average versus {fig[stats.word]:.2f} here"
                              + (", so the real guess is the better choice." if better else
                                 ", but the real guess could win right away, so the coach still leans to it."))
        else:
            if stats.is_candidate:
                simple.append(f"This is effectively a filler: {stats.word.upper()} is technically a possible answer, but the chance "
                              f"it is the answer is {_chance(stats.p_win, n)}, so it is played for the information it gives, "
                              "to split the remaining words so the next guess is far more certain.")
            else:
                simple.append("This is a filler: it can't be the answer, but it is played purely for the information it gives, "
                              "to split the remaining words so the next guess is far more certain.")
            if g and is_long_shot(g):
                simple.append(f"The best word that could still be the answer would be {g.word.upper()} ({g.entropy:.2f} bits), but "
                              f"its chance is {_chance(g.p_win, n)}, so it is really a filler too; learning the most is worth more.")
            elif g and exp and g.word in exp and stats.word in exp:
                simple.append(f"The best real guess, {g.word.upper()}, could win outright, but would finish in about "
                              f"{exp[g.word]:.2f} guesses on average versus {exp[stats.word]:.2f} for this filler.")
            elif g:
                simple.append(f"The best real guess would be {g.word.upper()} ({g.entropy:.2f} bits), but with this many words "
                              "left, learning the most is worth more than a long-shot win.")

    # --- technical layer
    if n >= 1:
        if analysis.weighted:
            technical.append(f"Candidates: n = {n:,} words. Words the NYT has used before are given less weight (they can come back, "
                             f"but are less likely than fresh ones), so about {analysis.bits_remaining:.2f} bits are still to discover "
                             f"(it would be log2({n:,}) = {math.log2(n):.2f} if every word were equally likely).")
        else:
            technical.append(f"Candidates: n = {n:,}, so there are log2({n:,}) = {analysis.bits_remaining:.2f} bits still to discover.")
    if n > 1:
        technical.append(f"Expected information: {stats.entropy:.2f} bits. On average this cuts the candidates by a factor of "
                         f"2^{stats.entropy:.2f} = {2 ** stats.entropy:.1f}.")
        technical.append("Entropy H = -sum(p x log2 p) over the colour patterns the candidates could produce, where p is the "
                         "share of candidates giving each pattern. A guess that spreads candidates evenly has the highest H.")
        technical.append(("Expected remaining candidates = sum over groups of (chance of that group x its size) = "
                          if analysis.weighted else "Expected remaining candidates = sum(group size^2) / n = ")
                         + f"{stats.expected_remaining:.2f}. "
                         f"Largest single group (worst case): {stats.worst_case}.")
        technical.append(f"Information score = entropy + win chance = {stats.entropy:.3f} + {stats.p_win:.3f} = {stats.score:.3f}. "
                         "The win-chance term adds at most 1 to the score and is usually tiny, so it barely matters while many words remain and matters more as the list shrinks.")
        if stats.rank:
            technical.append(f"Information rank: #{stats.rank} of {analysis.legal_count:,} legal guesses (the coach's pick can sit lower "
                             "when few words are left and the guesses are ordered by expected guesses to finish instead).")
    opts = analysis.options or {}
    if opts.get("expected"):
        pairs = ", ".join(f"{w.upper()} {v:.2f}" for w, v in opts["expected"].items())
        technical.append(f"Simulated guesses to finish: {pairs} (the best real guess and the best filler). The coach plays out the rest "
                         "of the game, " + ("counting each word by its likelihood" if analysis.weighted else "assuming every remaining word is equally likely")
                         + " and that you follow its advice afterwards. With few words left it does this for several of its best "
                         "guesses and orders them by this figure.")
    elif opts.get("expected_known"):
        pairs = ", ".join(f"{w.upper()} {v:.2f}" for w, v in opts["expected_known"].items())
        technical.append(f"Simulated guesses to finish, counting only the words on the NYT lists: {pairs} (the best real guess and the "
                         "best filler). As the official WordleBot does, the coach ignores new words when it plays out the game; it "
                         "does this for several of its best guesses and orders them by this figure.")
    if analysis.hard_mode:
        technical.append("Hard Mode is on: only guesses that reuse every green and yellow clue were considered.")
    if analysis.pool == "all":
        technical.append("Candidates came from the full valid-guess list, not just the original answer list.")
    return {"simple": simple, "technical": technical}


# --------------------------------------------------------------------------
_VERDICTS = [
    ("Essentially as good as the coach's pick - a tie for practical purposes", "great"),
    ("A very good guess, only slightly behind the coach's pick", "good"),
    ("A reasonable guess, but noticeably weaker than the coach's pick", "ok"),
    ("A weak guess for this position, well behind the coach's pick", "weak"),
]


# How far behind the coach's pick a guess can be, for the first three verdicts. The two units are not alike: half a guess is a
# big gap, but half a bit means 40% more words are left, which is much worse. So each unit has its own limits.
GRADE_LIMITS_GUESSES = (0.03, 0.2, 0.5)
GRADE_LIMITS_BITS = (0.03, 0.1, 0.25)


def _grade(diff: float, limits: tuple = GRADE_LIMITS_GUESSES) -> tuple[str, str]:
    """Pick a verdict from how much worse than the coach's pick a guess is (in guesses by default, or in bits)."""
    for limit, verdict in zip(limits, _VERDICTS):
        if diff <= limit:
            return verdict
    return _VERDICTS[3]


def explain_comparison(result: dict, history) -> dict:
    """Compare the user's own guess with the coach's pick."""
    mine, best = result["mine"], result["best"]
    gap = result["gap_bits"]
    n = result["n"]
    cands = result.get("candidates") or []
    expected = result.get("expected")
    has_sim = bool(expected) and mine.word in expected and best.word in expected
    same = mine.word == best.word
    simple: list[str] = []
    technical: list[str] = []

    if result["violation"]:
        simple.append(f"Hard Mode wouldn't allow {mine.word.upper()}: {result['violation']}.")
        verdict, label = "Not a legal guess in Hard Mode right now", "weak"
    elif n <= 1:
        verdict, label = "Only one answer left", "info"
    elif same:
        verdict, label = "That is the coach's pick", "great"
    elif has_sim:
        verdict, label = _grade(expected[mine.word] - expected[best.word])   # extra guesses your word costs on average
    else:
        verdict, label = _grade(gap, GRADE_LIMITS_BITS)                      # bits of information it gives up
    # (the verdict itself is shown as the heading, so it isn't repeated in the bullets)

    if n > 1:
        if has_sim:
            if same:
                simple.append(f"Playing out the rest of the game, {mine.word.upper()} finishes in about {expected[mine.word]:.2f} guesses "
                              "on average (assuming you follow the coach's advice afterwards).")
            else:
                simple.append(f"Playing out the rest of the game, {mine.word.upper()} finishes in about {expected[mine.word]:.2f} guesses on "
                              f"average versus {expected[best.word]:.2f} for {best.word.upper()} (assuming you follow the coach's advice afterwards).")
            if result.get("expected_known"):
                simple.append("(These averages count only the words on the NYT lists, as the official WordleBot does, so a new word is ignored.)")
        if same:
            simple.append(f"{mine.word.upper()} would typically leave about {mine.expected_remaining:.1f} possible answers "
                          f"(worst case {mine.worst_case}).")
        else:
            simple.append(f"{mine.word.upper()} would typically leave about {mine.expected_remaining:.1f} possible answers "
                          f"(worst case {mine.worst_case}); {best.word.upper()} would leave about {best.expected_remaining:.1f} "
                          f"(worst case {best.worst_case}).")
            tested = tested_letters(history)
            new_mine = [c for c in dict.fromkeys(mine.word) if c not in tested]
            new_best = [c for c in dict.fromkeys(best.word) if c not in tested]
            if len(new_mine) < len(new_best) and mine.entropy < best.entropy - 0.005:
                simple.append(f"One reason: {mine.word.upper()} tests {len(new_mine)} new letter{'s' if len(new_mine) != 1 else ''}, "
                              f"while {best.word.upper()} tests {len(new_best)}.")
            elif len(new_mine) == len(new_best) and mine.entropy < best.entropy:
                simple.append("Both test the same number of new letters, but the coach's pick uses letters (and positions) "
                              "that split the remaining answers more evenly.")
            only_mine = [c for c in dict.fromkeys(mine.word) if c not in best.word and c not in tested]
            only_best = [c for c in dict.fromkeys(best.word) if c not in mine.word and c not in tested]
            if cands and only_mine and only_best and mine.entropy < best.entropy:
                def off_half(letters):
                    return sum(abs(share_with_letter(cands, c) - 0.5) for c in letters) / len(letters)
                line = (f"The letters that differ: yours has {_letter_phrase(only_mine, cands)}; "
                        f"{best.word.upper()} has {_letter_phrase(only_best, cands)} (the % is the share of remaining answers containing it).")
                if off_half(only_mine) > off_half(only_best):
                    line += (" A letter found in about half of the answers tells you the most; one that is rare "
                             "(or nearly everywhere) mostly confirms what you expected.")
                simple.append(line)
            if (result.get("weighted") and mine.is_candidate and best.is_candidate
                    and best.p_win > mine.p_win * 1.25):
                status = result.get("mine_status")
                reason = {"used": f"because the NYT has used {mine.word.upper()} before and mostly picks fresh words",
                          "new": f"because {mine.word.upper()} is not on any NYT list and the NYT mostly picks words from its lists"}.get(status, "")
                simple.append(f"The coach counts {mine.word.upper()} as less likely to be the answer than {best.word.upper()} "
                              f"(about {mine.p_win:.0%} against {best.p_win:.0%})" + (f", {reason}." if reason else "."))
            if mine.is_candidate and not best.is_candidate:
                simple.append(f"On the plus side, {mine.word.upper()} could be the answer ({mine.p_win:.0%} chance), which "
                              "is worth something when few words are left.")
            if best.is_candidate and not mine.is_candidate:
                simple.append(f"{best.word.upper()} could also be the answer; {mine.word.upper()} cannot.")

        technical.append(f"{mine.word.upper()}: {mine.entropy:.2f} bits, expected remaining {mine.expected_remaining:.2f}, "
                         f"worst case {mine.worst_case}, score {mine.score:.3f}.")
        if not same:
            technical.append(f"{best.word.upper()}: {best.entropy:.2f} bits, expected remaining {best.expected_remaining:.2f}, "
                             f"worst case {best.worst_case}, score {best.score:.3f}.")
            technical.append(f"Gap: {gap:.3f} bits.")
        technical.append(f"Information rank of {mine.word.upper()}: #{mine.rank} of {result['n_legal']:,} legal guesses."
                         if mine.rank else f"{mine.word.upper()} is not a legal Hard Mode guess here.")
    return {"simple": simple, "technical": technical, "verdict": verdict, "label": label}


# --------------------------------------------------------------------------
def explain_options(analysis, real_only: bool = False) -> dict | None:
    """Text for the 'real guess or filler?' panel. Returns None when there is nothing to compare.

    With `real_only` the headline suggestion is always the real guess, so the panel follows it."""
    out = _options_text(analysis)
    opts = analysis.options or {}
    g, f = opts.get("guess"), opts.get("filler")
    if out and real_only and out["pick"] == "guess" and g and f:
        fig = opts.get("expected_known") or opts.get("expected") or {}
        if g.word in fig and f.word in fig and fig[g.word] > fig[f.word] + TIE_MARGIN:     # a filler would be faster: say so
            out = {"pick": "filler", "verdict": "", "lines": [f"A filler such as {f.word.upper()} would finish in about {fig[f.word]:.2f} "
                                                              f"guesses on average against {fig[g.word]:.2f} for {g.word.upper()}."]}
    if out and real_only and out["pick"] == "filler" and g:
        out = {"pick": "guess", "verdict": f"Real guesses only is on: {g.word.upper()}",
               "lines": [f"You asked for words that could be the answer, so the coach suggests {g.word.upper()}. "
                         "For information, here is what a filler would have offered:"] + out["lines"]}
    close = _close_call(analysis, out, real_only) if out else None
    if close:
        return close
    if out:
        line = _tradeoff_line(analysis, out["pick"], real_only)
        if line:
            out["lines"] = out["lines"] + [line]
    return out


CLOSE_CALL_CHANCE = 0.05      # a real guess with a smaller chance than this is not chosen for its chance of winning


def _close_call(analysis, out: dict, real_only: bool) -> dict | None:
    """The real guess is only a hair ahead of the best filler and its chance of winning is small, so the coach does not
    crown either: the card says it is too close to call and lets the player choose between a try at winning now and
    learning more. Not used when the player turned on 'Real guesses only' (they have already chosen)."""
    opts = analysis.options or {}
    g, f = opts.get("guess"), opts.get("filler")
    n = analysis.n
    if real_only or not out or out.get("pick") not in ("guess", "filler") or n < 3 or not g or not f:
        return None
    if not g.is_candidate or g.p_win < LONG_SHOT or g.p_win >= CLOSE_CALL_CHANCE:
        return None
    fig = opts.get("expected_known") or opts.get("expected") or {}
    safer = f.expected_remaining < g.expected_remaining - 0.05
    if g.word in fig and f.word in fig:
        eg, ef = fig[g.word], fig[f.word]
        if out["pick"] == "filler" or eg < ef - TIE_MARGIN:      # one is clearly faster (the ordering has decided): not a close call
            return None
        compare = (f"Counting how many guesses each needs to finish, {g.word.upper()} needs about {eg:.2f} and "
                   f"{f.word.upper()} about {ef:.2f}: almost the same.")
    else:
        if out["pick"] == "filler" and f.entropy - g.entropy > LISTED_MARGIN:      # the filler is clearly more informative
            return None
        if g.entropy > f.entropy and not safer:   # the real guess is better on both counts: not a close call
            return None
        compare = (f"For information they are close: {g.word.upper()} gives {g.entropy:.2f} bits and "
                   f"{f.word.upper()} gives {f.entropy:.2f}.")
    G, F = g.word.upper(), f.word.upper()
    lines = [f"{G} could win right now ({_chance(g.p_win, n)}), and {F} can't. "
             + (f"But {F} would typically leave {f.expected_remaining:.1f} possible words against {g.expected_remaining:.1f} "
                f"for {G} (worst case {f.worst_case} against {g.worst_case}), so the next guess would be easier."
                if safer else f"They split the remaining words about equally well (typically {g.expected_remaining:.1f} "
                              f"left after {G}, {f.expected_remaining:.1f} after {F})."),
             compare,
             f"Which is better depends on how you want to play: choose {G} if you want a chance to win on this turn, "
             f"or {F} if you would rather learn as much as possible now and be more certain of the answer next turn."]
    return {"pick": "close", "close": True, "verdict": f"Too close to call: {G} or {F}", "lines": lines}


def _sooner(diff: float) -> str:
    """"about 0.35 guesses sooner", or "about as quickly" when the gap is under half a hundredth of a guess."""
    return f"about {diff:.2f} guesses sooner" if diff >= 0.005 else "about as quickly"


def _tradeoff_line(analysis, pick: str, real_only: bool) -> str | None:
    """A neutral summary of the choice, so the player can decide: the real guess's chance to win now against the
    filler's safer, more informative split. Only for three or more words left (with two, a filler can't help)."""
    opts = analysis.options or {}
    g, f = opts.get("guess"), opts.get("filler")
    n = analysis.n
    if n < 3 or not g or not f:
        return None
    fig = opts.get("expected_known") or opts.get("expected") or {}
    if g.word in fig and f.word in fig:
        filler_better = fig[f.word] < fig[g.word] - TIE_MARGIN
    else:
        filler_better = f.score > g.score
    if real_only and pick == "guess" and filler_better:       # only then is the setting what decided it
        why = "you turned on Real guesses only"
    elif pick == "guess":
        why = "its chance of winning is worth more than the extra information"
    else:
        why = "the extra information is worth more than a long-shot win"
    chance = ("it is very unlikely to be the answer" if is_long_shot(g) else f"its chance of winning right now is {_chance(g.p_win, n)}")
    safer = f.expected_remaining < g.expected_remaining - 0.05
    return (f"Your choice: the real guess {g.word.upper()} - {chance}, and if it misses it typically leaves "
            f"{g.expected_remaining:.1f} words (worst case {g.worst_case}). The filler {f.word.upper()} can't win now, but typically leaves "
            f"{'only ' if safer else ''}{f.expected_remaining:.1f} words (worst case {f.worst_case})"
            f"{', a safer way to learn more' if safer else ''}. "
            f"Both are reasonable; the coach leans to {(g if pick == 'guess' else f).word.upper()} because {why}.")


def _options_text(analysis) -> dict | None:
    n = analysis.n
    opts = analysis.options or {}
    g, f, exp = opts.get("guess"), opts.get("filler"), opts.get("expected")
    if n < 2 or not g:
        return None
    note = (("These averages count each remaining word by how likely it is" if analysis.weighted
             else "These averages assume every remaining word is equally likely")
            + ", and that you follow the coach's advice after this guess.")
    if n == 2:
        if analysis.weighted and g.p_win > 0.55:
            return {"pick": "guess", "verdict": f"Guess {g.word.upper()}",
                    "lines": [f"With two words left a filler can't help. {g.word.upper()} is the likelier one ({_chance(g.p_win, 2)}; "
                              "the other is less likely), and if it's wrong the other word is certain."]}
        return {"pick": "guess", "verdict": "Just guess one of them",
                "lines": ["With two words left a filler can't help: a guess wins half the time, and if it's wrong the other word is certain."]}
    if not f:
        return {"pick": "guess", "verdict": f"Play a real guess: {g.word.upper()}",
                "lines": ["No legal filler is available here (Hard Mode may rule them out)."]}
    known = opts.get("expected_known")
    if known and g.word in known and f.word in known:      # the figures the coach's ordering used, so text and pick agree
        eg, ef = known[g.word], known[f.word]
        only = ("These averages count only the words on the NYT lists (new words are ignored, as the official WordleBot does), "
                "and assume you follow the coach's advice after this guess.")
        if analysis.best is not None and analysis.best.word == g.word:      # the panel always agrees with the headline pick
            return {"pick": "guess", "verdict": f"Go for the real guess: {g.word.upper()}",
                    "lines": [f"It can win right away ({_chance(g.p_win, n)}), and it should finish in about {eg:.2f} guesses on average, "
                              f"against {ef:.2f} with the filler {f.word.upper()}.", only]}
        return {"pick": "filler", "verdict": f"A filler is worth it: {f.word.upper()}",
                "lines": [f"It can't win now, but it splits the likely words so well that it should finish "
                          f"{_sooner(eg - ef)} on average ({ef:.2f} versus {eg:.2f} for the best real guess, {g.word.upper()}).", only]}
    if exp:
        eg, ef = exp[g.word], exp[f.word]
        # (the headline decides, so that the panel and the pick never disagree; the margin is only the fallback)
        if (analysis.best.word == g.word) if analysis.best is not None else (eg <= ef + TIE_MARGIN):
            return {"pick": "guess", "verdict": f"Go for the real guess: {g.word.upper()}",
                    "lines": [f"It can win right away ({_chance(g.p_win, n)}), and it should finish in about {eg:.2f} guesses on average, "
                              f"against {ef:.2f} with the filler {f.word.upper()}.", note]}
        return {"pick": "filler", "verdict": f"A filler is worth it: {f.word.upper()}",
                "lines": [f"It can't win now, but it splits the {n} words so well that you should finish "
                          f"{_sooner(eg - ef)} on average ({ef:.2f} versus {eg:.2f} for the best real guess, {g.word.upper()}).", note]}
    best = analysis.best.word if analysis.best is not None else None
    if f.score > g.score and best is not None and best != f.word:
        # The headline is a real guess although a filler scores a little higher (a word on the NYT lists is preferred over a
        # new word that scores slightly better, so the headline can sit below a filler). The panel follows the headline.
        return {"pick": "guess", "verdict": f"Go for the real guess: {g.word.upper()}",
                "lines": [f"With {n:,} words left there are too many to play out, so the coach compares information instead: "
                          f"{g.word.upper()} gives {g.entropy:.2f} bits against {f.entropy:.2f} for the best filler ({f.word.upper()}), "
                          "a little less, but it is a real answer, so it might also win outright."]}
    if f.score > g.score:
        return {"pick": "filler", "verdict": f"A filler is better here: {f.word.upper()}",
                "lines": [f"With {n:,} words left there are too many to play out, so the coach compares information instead: "
                          f"{f.word.upper()} gives {f.entropy:.2f} bits against {g.entropy:.2f} for the best real guess "
                          f"({g.word.upper()}). Early on, learning the most is worth more than a long-shot win."]}
    return {"pick": "guess", "verdict": f"A real guess is just as good: {g.word.upper()}",
            "lines": [f"{g.word.upper()} gives {g.entropy:.2f} bits, about as much as the best filler ({f.word.upper()}, "
                      f"{f.entropy:.2f} bits), and it might also win outright."]}


def explain_tested_opener(info: dict) -> dict:
    """Plain and technical lines for an opening word chosen from the saved replay of every answer (see openers.py)."""
    goal = ("the fewest lost games" if info["goal"] == "safest" else "the lowest average number of guesses")
    w, n = info["word"], info["n"]
    lost = lambda x: f" and lost {x['lost']:,} of them (more than 6 guesses)" if x.get("lost") is not None else ""
    mode = "Hard Mode" if info.get("run_hard", True) else "normal mode"
    simple = [f"Opening word chosen by testing: on {info['date']} the coach replayed all {n:,} answers it counted, in {mode}, "
              f"starting with {w}. It needed {info['avg']:.2f} guesses on average{lost(info)}. "
              f"Among the openers tested, that is {goal}."]
    if info.get("fallback"):
        simple.append("No normal-mode test has been saved, so in normal mode the coach uses the best Hard Mode average.")
    ref = info.get("info_pick")
    if ref:
        simple.append(f"For comparison, {ref['word']} (the opener with the most information) averaged {ref['avg']:.2f}"
                      f"{lost(ref)}.")
    play = ("once few words were left the coach played by average guesses to finish, as the app does"
            if info.get("exact", True) else "every later guess was picked by information only")
    weights = ("answers the NYT has used before counted as less likely, as in the default settings"
               if info.get("knowledge") != "off" else "every answer counted the same and new words were ignored")
    technical = [
        f"Replay rules: each answer was played once from {w}'s first guess in {mode}; {play}; {weights}"
        f"{', and the WordleBot answer list was included' if info.get('bot_list') else ''}. The average counts each answer by how "
        f"likely the coach thinks it is, while 'lost' is a plain count of answers (not weighted). Only the openers in the table were tested.",
        "Choose 'Most information' in the Opening word setting to see the pick from the information score alone.",
    ]
    return {"simple": simple, "technical": technical}
