"""app.py - the Wordle Coach web page.

Start it with:   python app.py
Then open:       http://127.0.0.1:5000

This file is only the "waiter" between the web page and the solver in
wordle_coach/engine.py: it receives requests, asks the engine, and sends back JSON.
"""
from __future__ import annotations

import sys
import threading
import time
import webbrowser
from dataclasses import asdict
from datetime import date

from flask import Flask, abort, jsonify, render_template, request

from wordle_coach import updater
from wordle_coach.engine import LONG_SHOT_CHANCE, WordleEngine, age_weight, make_prior
from wordle_coach.explain import (OBVIOUS_WIN as EXPLAIN_OBVIOUS_WIN, DOMINANT_CHANCE, explain_comparison, explain_options,
                                  explain_suggestion, explain_tested_opener)
from wordle_coach import dictionary, familiarity, traps
from wordle_coach.likelihood import group_candidates
from wordle_coach import randomopener
from wordle_coach.openers import load_replays, pick_opener, rows_from_run, table_run, win_by_two
from wordle_coach.words import DATA_DIR, bot_solutions, load_lists, past_answers, read_json, read_words, used_answers, used_dates

app = Flask(__name__)

_lock = threading.Lock()          # the engine keeps small caches, so handle one request at a time
_build_lock = threading.Lock()    # building an engine takes a couple of seconds; two requests must not build it twice
_engines: dict[bool, WordleEngine] = {}
_po_lock = threading.Lock()       # one play-out check at a time (each can take minutes)
_po_engines: dict[int, tuple] = {}   # the engine used by play-out checks (see _playout_engine)
PLAYOUT_WORDS = 20                # how many of the top guesses (by information) a play-out check ranks
PLAYOUT_SECONDS = 240             # stop checking after this long and report the words done so far
MIN_ANSWERS = 1000                # fewer answers than this means data/answers.txt is empty or damaged
MIN_GUESSES = 5000                # fewer valid guesses than this means data/guesses.txt is empty or cut short
_pending_update: dict = {}        # lists downloaded by "check", waiting for you to press "apply"


def get_engine(exclude_used: bool) -> WordleEngine:
    """Build the engine on first use (about 2 seconds) and keep it."""
    if exclude_used and not used_answers():
        exclude_used = False
    engine = _engines.get(exclude_used)
    if engine is None:
        with _build_lock:
            engine = _engines.get(exclude_used)
            if engine is None:
                answers, guesses = load_lists(exclude_used=exclude_used)
                if len(guesses) < MIN_GUESSES:
                    raise ValueError(f"The valid-guess list looks damaged: it holds only {len(guesses):,} words (about 14,900 are "
                                     "expected). Delete data/guesses.txt and start Wordle Coach again to download it afresh, or "
                                     "restore it from data/backups/.")
                if len(answers) < MIN_ANSWERS:
                    raise ValueError(f"The answer list looks damaged: it holds only {len(answers):,} words (about 2,300 are "
                                     "expected). Delete data/answers.txt and start Wordle Coach again to download it afresh, or "
                                     "restore it from data/backups/.")
                engine = WordleEngine(answers, guesses)
                _engines[exclude_used] = engine      # (kept in a local too, so a list update can't remove it before we return it)
    return engine


ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MAX_HISTORY = 12


@app.before_request
def guard_local_use():
    """This server is for you only. Refuse requests addressed to any other host name (DNS-rebinding trick) and
    refuse POSTs that aren't JSON: a web page on another site can't send those without a browser permission check."""
    if request.host.split(":")[0] not in ALLOWED_HOSTS:
        abort(403)
    if request.method == "POST" and request.mimetype != "application/json":
        abort(415)


def _payload() -> dict:
    p = request.get_json(silent=True)
    if not isinstance(p, dict):
        raise ValueError("The request body must be a JSON object.")
    return p


def _history(payload) -> list[tuple[str, str]]:
    items = payload.get("history", [])
    if not isinstance(items, list) or len(items) > MAX_HISTORY:
        raise ValueError(f"'history' must be a list of at most {MAX_HISTORY} guesses.")
    out = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("word"), str) or not isinstance(item.get("pattern"), str):
            raise ValueError("Each guess needs a 'word' and a 'pattern', both as text.")
        out.append((item["word"], item["pattern"]))
    return out


def _flag(payload, key: str, default: bool = False) -> bool:
    """A true/false setting. Anything but a real JSON true/false is refused (the text "false" must not count as on)."""
    value = payload.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be true or false.")
    return value


def _settings(payload) -> tuple[bool, str, bool, bool, float]:
    """(hard mode, pool, rule out used answers, real guesses only, weight for used-before answers)."""
    pool = payload.get("pool", "answers")
    if pool not in ("answers", "all"):
        raise ValueError("'pool' must be 'answers' or 'all'.")
    weight = payload.get("used_weight", 1.0)
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0 <= weight <= 1:
        raise ValueError("'used_weight' must be a number from 0 to 1.")
    exclude = _flag(payload, "exclude_used") or weight == 0
    return _flag(payload, "hard_mode"), pool, exclude, _flag(payload, "real_only"), float(weight)


def _age_weights(today=None) -> dict:
    """{used word: weight} by how long ago the NYT last used it (see engine.age_weight)."""
    today = today or date.today()
    out = {}
    for w, day in used_dates().items():
        try:
            years = (today - date.fromisoformat(day)).days / 365.25
        except ValueError:
            continue
        out[w] = age_weight(years)
    return out


def _by_age(payload) -> bool:
    return _flag(payload, "used_by_age")


def _prior(eng, pool: str, exclude: bool, weight: float, new_words: bool = True, by_age: bool = False):
    """Give answers the NYT used before less weight (they can return, but are less likely than fresh words) and let
    brand-new words (not on any NYT list) count as possible but unlikely answers."""
    if exclude and not new_words or pool != "answers":
        return None
    used = used_answers()
    other = eng.new_word_weight(used) if new_words else 0.0
    own = _age_weights() if (by_age and not exclude and 0 < weight < 1) else None
    rates = eng.new_word_rates() if new_words else None
    return make_prior(set() if exclude else used, weight, eng.answers, other, own, rates)


def _top(payload) -> int:
    value = payload.get("top", 10)
    try:
        if isinstance(value, bool):
            raise TypeError
        return min(max(int(value), 1), 50)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("'top' must be a number.") from None


def _new_words(payload) -> bool:
    return _flag(payload, "new_words", True)


def _resolve(history, pool: str, exclude: bool, weight: float, new_words: bool = True, by_age: bool = False):
    """Pick the engine and the likelihood weights for a request. Returns (engine, prior, note).

    In "rule out" mode, if every fresh answer is ruled out by the colours, fall back to the used-before words
    (still possible, just unlikely) instead of widening to the whole dictionary."""
    eng = get_engine(exclude)
    prior = _prior(eng, pool, exclude, weight, new_words, by_age)
    note = ""
    if exclude and pool == "answers" and eng.candidate_source(history, pool) == "all":
        full = get_engine(False)
        if full.candidate_source(history, pool) == "answers":
            eng, prior = full, make_prior(used_answers(), 1e-6, full.answers,
                                          full.new_word_weight(used_answers()) if new_words else 0.0, None,
                                          full.new_word_rates() if new_words else None)
            note = ("Every answer the NYT hasn't used yet is ruled out by your colours, so the words shown are ones it has "
                    "used before. (Your 'rule out' setting was set aside for this guess.)")
    return eng, prior, note


def _focus_word(payload):
    word = payload.get("focus")
    if word in (None, ""):
        return None
    if not isinstance(word, str):
        raise ValueError("'focus' must be text.")
    return word.strip().lower()


# At or above this chance of winning, comparing a real guess with a filler is just noise: go for the win.
OBVIOUS_WIN = EXPLAIN_OBVIOUS_WIN
MAX_GUESSES = 6                 # guesses in a game (the page has the same limit)

OPENER_GOALS = ("tested", "safest", "information")


def _opener_goal(payload) -> str:
    goal = payload.get("opener", "tested")
    if goal not in OPENER_GOALS:
        raise ValueError("'opener' must be one of: " + ", ".join(OPENER_GOALS) + ".")
    return goal


def _opener_run(hard: bool):
    """(the saved replay for this mode, whether it is really the Hard Mode run standing in for a missing normal-mode run)."""
    runs = load_replays()
    run = table_run(runs, hard)
    if run is None and not hard:
        return table_run(runs, True), True
    return run, False


def _tested_opener(eng, an, hard, pool, goal, real_only, prior):
    """The opening word picked from the saved replay of every answer (data/opener_replay.json), or None to keep the
    information pick. The replay for the mode you are playing is used; with no normal-mode replay saved, normal mode
    uses the best Hard Mode average."""
    if goal == "information" or pool != "answers" or an.best is None:
        return None
    run, fallback = _opener_run(hard)
    rows = rows_from_run(run)
    use = "safest" if goal == "safest" and not fallback else "best"
    word = pick_opener(rows, use)
    if word is None:
        return None
    try:
        stats = eng.word_stats([], word.lower(), hard_mode=hard, pool=pool, prior=prior)
    except ValueError:
        return None
    if stats is None or not stats.legal or (real_only and not stats.is_candidate):
        return None
    if use == "safest" and "lost" not in rows[word]:
        use = "best"
    lost = lambda r: int(r["lost"]) if "lost" in r else None
    info = {"hard": hard, "goal": use, "word": word, "n": run["n_answers"], "date": run["date"], "avg": rows[word]["avg"],
            "lost": lost(rows[word]), "fallback": fallback, "run_hard": run["hard_mode"], "exact": run["exact"], "knowledge": run["knowledge"],
            "bot_list": run["bot_list"], "info_pick": None}
    ip = an.best.word.upper()
    if ip != word and ip in rows:
        info["info_pick"] = {"word": ip, "avg": rows[ip]["avg"], "lost": lost(rows[ip])}
    return stats, info


def _stats_json(s) -> dict | None:
    if s is None:
        return None
    d = asdict(s)
    d["word"] = s.word.upper()
    z = familiarity.zipf(s.word)
    d["zipf"] = None if z is None else round(z, 1)
    d["band"] = familiarity.band(z)
    return d


def _option_json(s, eng) -> dict | None:
    """A word for the Real guess or filler panel: its figures plus where it stands with the NYT, so the card can say when
    a "filler" is a perfectly good word that the clues simply rule out."""
    d = _stats_json(s)
    if d is not None:
        d["status"] = _profile(s.word, eng)["status"]
    return d


def _top_rows(top, eng) -> list[dict]:
    """The top-guesses rows: the numbers plus where each word stands with the NYT (never used, used on a date, or on no list)."""
    ctx = _profile_context()
    rows = []
    for s in top:
        d = _stats_json(s)
        prof = _profile(s.word, eng, ctx)
        d["status"], d["last_used"] = prof["status"], prof["last_used"]
        rows.append(d)
    return rows


def _profile_context() -> dict:
    """The lists `_profile` needs, read once (an anagram lookup profiles many words)."""
    return {"base": set(get_engine(False).answers), "dates": used_dates(), "bot": bot_solutions(),
            "original": set(read_words(DATA_DIR / "answers.txt"))}


def _profile(word: str, eng, ctx: dict | None = None) -> dict:
    """How common a word is and where it stands with the NYT: everyday-English familiarity, and whether it is on the
    answer list, was used before (and when), or is not on any list."""
    ctx = ctx or _profile_context()
    w = word.lower()
    z = familiarity.zipf(w)
    base, dates = ctx["base"], ctx["dates"]
    last = dates.get(w)
    if w in dates:
        status = "used"
    elif w in base:
        status = "bot" if w in ctx["bot"] and w not in ctx["original"] else "listed"
    else:
        status = "new"
    return {"zipf": None if z is None else round(z, 1), "band": familiarity.band(z), "status": status, "last_used": last}


def _trap(an, pick, eng, history, hard: bool) -> dict | None:
    """A warning when many likely answers differ in just one letter (EIGHT, FIGHT, MIGHT ...), else None."""
    if an.pool != "answers" or an.n < 3:
        return None
    base, used = set(get_engine(False).answers), used_answers()
    likely = [w for w in an.candidates if w in base and w not in used]
    trap = traps.find_trap(likely, MAX_GUESSES - len(history))
    if not trap:
        return None
    played = {h[0] for h in history}
    return traps.describe(trap, pick.word, hard, [w for w in eng.legal_guesses(history, hard) if w not in played], an.candidates)


def _expected_json(expected) -> dict | None:
    return {w.upper(): round(v, 3) for w, v in expected.items()} if expected else None


@app.errorhandler(ValueError)
def bad_input(err):
    return jsonify({"error": str(err)}), 400


@app.errorhandler(FileNotFoundError)
def missing_file(err):
    return jsonify({"error": str(err)}), 500


@app.errorhandler(ConnectionError)
def offline(err):
    return jsonify({"error": str(err)}), 502


@app.post("/api/define")
def define():
    """Meaning and pronunciation of one word. Offline data first; the online dictionary is used only when asked for."""
    p = _payload()
    word = p.get("word")
    if _flag(p, "online"):
        return jsonify(dictionary.lookup_online(word))
    return jsonify(dictionary.lookup(word))


@app.post("/api/anagrams")
def anagrams():
    """Other valid Wordle words that use exactly the same letters as the one typed, with where each stands with the NYT."""
    w = dictionary.clean_word(_payload().get("word"))
    eng = get_engine(False)
    key = sorted(w)
    same = [x for x in eng.guesses if x != w and len(x) == len(w) and sorted(x) == key]
    ctx = _profile_context()
    items = [{"word": x.upper(), **_profile(x, eng, ctx)} for x in same]
    order = {"listed": 0, "bot": 0, "used": 1, "new": 2}
    items.sort(key=lambda i: (order.get(i["status"], 2), i["word"]))
    return jsonify({"word": w.upper(), "letters": "".join(key).upper(), "items": items,
                    "wordle_length": len(w) == 5, "typed": _profile(w, eng, ctx) if w in eng.guess_index else None})


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def status():
    meta = read_json(DATA_DIR / "meta.json", {})
    used = len(used_answers())
    days = len(past_answers())                                      # days with an answer (days with no puzzle are left out)
    with _lock:
        eng = get_engine(False)
        return jsonify({"answers": len(eng.answers), "guesses": len(eng.guesses),
                        "used_answers_known": used, "used_days_known": days, "meta": meta})


def _playout_engine(source: WordleEngine) -> WordleEngine:
    """A second copy of the engine, used only by play-out checks. It has its own memory, so a long check never holds up
    the page. It is built from the same word lists as the engine that answered the request, so the two always agree
    (and a new copy is built whenever the lists change)."""
    with _build_lock:
        cached = _po_engines.get(id(source))
        if cached is None or cached[0] is not source:
            _po_engines.clear()               # keep only one copy: each takes tens of MB of memory
            cached = (source, WordleEngine(source.answers, source.guesses))
            _po_engines[id(source)] = cached
        return cached[1]


def _playout_available(eng, history, pool: str, prior) -> bool:
    """True when the table was ordered by how much each word tells you (too many words left to play the game out)."""
    if not history or pool != "answers":
        return False
    return eng._rerank_mode(eng._compute(eng.normalise_history(history), pool, prior), True) is None


@app.post("/api/playout")
def playout():
    """Rank the best guesses by playing the rest of the game out for every possible answer (slow, so only on request)."""
    p = _payload()
    hard, pool, exclude, real_only, weight = _settings(p)
    history = _history(p)
    new_words = _new_words(p)
    if not history:
        raise ValueError("Play a first guess before checking by play-out.")
    with _lock:
        eng, prior, _note = _resolve(history, pool, exclude, weight, new_words, _by_age(p))
        an = eng.analyse(history, hard_mode=hard, pool=pool, top=PLAYOUT_WORDS, real_only=real_only, prior=prior)
        if an.contradiction:
            raise ValueError("Those colours don't fit any word, so there is nothing to check.")
        if not _playout_available(eng, history, pool, prior):
            return jsonify({"already": True})
        words = [(s.word, s.is_candidate and s.p_win >= LONG_SHOT_CHANCE, i + 1) for i, s in enumerate(an.top)]
        info_pick = an.best.word if an.best else words[0][0]
        source = eng
        n_known = an.n_known
    if not _po_lock.acquire(blocking=False):
        return jsonify({"error": "A play-out check is still running. Give it a moment and try again."}), 409
    try:
        started = time.time()
        peng = _playout_engine(source)
        h = peng.normalise_history(history)
        memo = peng._sim_memo(hard, pool, prior)
        rows, partial = [], False
        order = sorted(words, key=lambda w: w[0] != info_pick)        # the coach's own pick first, so it is always measured
        for word, real, info_rank in order:
            if rows and time.time() - started > PLAYOUT_SECONDS:
                partial = True
                break
            rows.append({"word": word.upper(), "real": real, "info_rank": info_rank,
                         "expected": round(peng._expected_guesses(h, word, hard, pool, memo, prior, True), 3)})
    finally:
        _po_lock.release()
    rows.sort(key=lambda r: (r["expected"], r["info_rank"]))
    mine = next(r for r in rows if r["word"] == info_pick.upper())
    return jsonify({"rows": rows, "info_pick": info_pick.upper(), "info_expected": mine["expected"],
                    "best": rows[0]["word"], "best_expected": rows[0]["expected"],
                    "gain": round(mine["expected"] - rows[0]["expected"], 3), "checked": len(rows), "asked": len(words),
                    "partial": partial, "seconds": round(time.time() - started), "n_known": n_known})


@app.post("/api/analyse")
def analyse():
    p = _payload()
    hard, pool, exclude, real_only, weight = _settings(p)
    history = _history(p)
    top = _top(p)
    focus = _focus_word(p)
    goal = _opener_goal(p)
    new_words = _new_words(p)
    with _lock:
        eng, prior, fallback_note = _resolve(history, pool, exclude, weight, new_words, _by_age(p))
        an = eng.analyse(history, hard_mode=hard, pool=pool, top=top, real_only=real_only, prior=prior)
        tested = _tested_opener(eng, an, hard, pool, goal, real_only, prior) if not history else None
        if fallback_note:
            an.note = fallback_note + (" " + an.note if an.note else "")
        out = {
            "n": an.n, "bits_remaining": an.bits_remaining, "pool_used": an.pool, "note": an.note,
            "contradiction": an.contradiction, "legal_count": an.legal_count, "hard_mode": hard,
            "weighted": an.weighted,
            "playout_available": (not an.contradiction) and _playout_available(eng, history, pool, prior),
            "n_known": an.n_known if an.pool == "answers" else an.n,
            "likelihood": group_candidates(an.candidates, set(get_engine(False).answers), used_answers()),
            "top": _top_rows(an.top, eng), "best": _stats_json(an.best) if an.best else None,
            "explain": None, "outcomes": None, "options": None, "trap": None, "focus": None, "odds": None, "fixes": None, "profile": None,
        }
        if an.contradiction and history:
            out["fixes"] = [dict(f, examples=[w.upper() for w in f["examples"]], word=f["word"].upper(), letter=f["letter"].upper())
                            for f in eng.suggest_fixes(history)]
        if an.best:
            norm = eng.normalise_history(history)
            shown = an.best
            pick = an.best
            if tested:
                shown = pick = tested[0]
                out["best"] = _stats_json(pick)
            if focus and focus != pick.word:
                try:
                    stats = eng.word_stats(history, focus, hard_mode=hard, pool=pool, prior=prior)
                except ValueError:
                    stats = None
                if stats is not None and stats.legal:
                    shown = stats
                    out["focus"] = {"stats": _stats_json(stats), "pick": pick.word.upper()}
            out["explain"] = explain_suggestion(an, shown, norm, real_only)
            new_count = an.n - an.n_known if an.pool == "answers" else 0
            dominant = shown.is_candidate and shown.p_win >= DOMINANT_CHANCE and an.n > 1 and an.n_known == 1 and an.pool == "answers"
            if new_count > 0 and not dominant:      # (a near-certain answer's text already says why the others are unlikely)
                if eng.bot_list_loaded:      # the bot's own list is in use, so a word on no list at all is rare
                    why = ("The NYT only occasionally uses a word that is on no list at all (2 of the last 164 answers), so "
                           "%s included, but %s counted as far less likely than a word from the lists. ")
                else:
                    why = ("The NYT has started using new words (about 1 answer in 7 in 2026), so "
                           "%s included, but %s counted as far less likely than a word from the lists. ")
                out["explain"]["simple"].insert(0, (
                    (f"{new_count} of the {an.n} words that still fit are new words, meaning they are not on any NYT list. "
                     + why % ("they are", "each one is")) if new_count > 1 else
                    (f"1 of the {an.n} words that still fit is a new word, meaning it is not on any NYT list. "
                     + why % ("it is", "it is"))) + "You can switch this off with 'Allow new words'.")
            if tested and shown is pick:
                extra = explain_tested_opener(tested[1])
                out["explain"]["simple"] = extra["simple"] + out["explain"]["simple"]
                out["explain"]["technical"] = extra["technical"] + out["explain"]["technical"]
                out["tested_opener"] = tested[1]
            out["profile"] = _profile(shown.word, eng)
            out["trap"] = _trap(an, pick, eng, history, hard)
            odds = eng.solve_odds(history, shown.word, hard_mode=hard, pool=pool, prior=prior) if pool == "answers" else None
            if odds:
                out["odds"] = {"turn": odds["turn"], "by": {str(k): v for k, v in odds["by"].items()}, "lost": odds["lost"],
                               "coverage": odds["coverage"], "win_now": shown.p_win if shown.is_candidate else 0.0}
            outcomes = eng.outcome_groups(history, shown.word, pool=pool)
            for g in outcomes["groups"]:
                g["examples"] = [w.upper() for w in g["examples"]]
            out["outcomes"] = outcomes
            opts = an.options or {}
            panel = None if tested or (an.best.is_candidate and an.best.p_win >= OBVIOUS_WIN) else explain_options(an, real_only)
            if panel:
                out["options"] = {"guess": _option_json(opts.get("guess"), eng), "filler": _option_json(opts.get("filler"), eng),
                                  "expected": _expected_json(opts.get("expected")),
                                  "expected_known": _expected_json(opts.get("expected_known")), "explain": panel,
                                  "best": an.best.word.upper()}
    return jsonify(out)


def _replay_win_by_two(run) -> tuple[dict, dict, int]:
    """({WORD: chance of finishing in two guesses or fewer with the coach's weights}, {same with every answer equally likely},
    number of answers used) for a saved replay (see openers.win_by_two). It is worked out on the answers the coach counts
    today, which can be a few more than the replay played; the caller says so when the numbers differ."""
    on = run["knowledge"] == "on"
    with _lock:
        eng, prior, _note = _resolve([], "answers", False, 0.1 if on else 1.0, on, on)
        weights = [prior.of(w) for w in eng.answers] if prior is not None else None
        return win_by_two(eng, run["averages"], weights), win_by_two(eng, run["averages"]), len(eng.answers)


def _random_pool(payload) -> list[str]:
    pool = payload.get("pool", "answers")
    if pool not in ("answers", "all"):
        raise ValueError("'pool' must be 'answers' or 'all'.")
    eng = get_engine(False)
    return eng.answers if pool == "answers" else eng.guesses


@app.post("/api/random_opener")
def random_opener():
    """A random starting word for a challenge (see wordle_coach/randomopener.py). Asking uses nothing up: a word only
    counts as played once /api/random_opener_played reports it."""
    p = _payload()
    pool = _random_pool(p)
    remember = _flag(p, "remember", True)
    avoid = p.get("avoid", "")
    if not isinstance(avoid, str):
        raise ValueError("'avoid' must be text.")
    with _lock:
        recent = randomopener.load_recent() if remember else []
        out = randomopener.draw(pool, recent, randomopener.excluded_words(), avoid.strip().lower() or None)
    out["word"] = out["word"].upper()
    out["remembering"] = remember
    out["cooldown"] = randomopener.COOLDOWN
    return jsonify(out)


@app.post("/api/random_opener_played")
def random_opener_played():
    """The page reports that a random starting word was entered as the first guess, so it rests for a while."""
    p = _payload()
    word = p.get("word", "")
    if not isinstance(word, str) or word.strip().lower() not in set(get_engine(False).guesses):
        raise ValueError("That is not a word on the valid-guess list.")
    if not _flag(p, "remember", True):
        return jsonify({"recorded": False})
    try:
        with _lock:
            recent = randomopener.mark_played(word)
    except OSError:
        return jsonify({"error": "Could not save your list of random starting words."}), 500
    return jsonify({"recorded": True, "kept": len(recent)})


@app.post("/api/letters")
def letters():
    """The "Letters left" card: how common each letter is among the words that still fit (same words and weights as the advice)."""
    p = _payload()
    _hard, pool, exclude, _real_only, weight = _settings(p)
    history = _history(p)
    with _lock:
        eng, prior, fallback_note = _resolve(history, pool, exclude, weight, _new_words(p), _by_age(p))
        out = eng.letter_shares(history, pool=pool, prior=prior)
    up = lambda x: dict(x, letter=x["letter"].upper())
    note = (fallback_note + (" " + out["note"] if out["note"] else "")) if fallback_note else out["note"]
    return jsonify({"n": out["n"], "note": note, "letters": [up(x) for x in out["letters"]],
                    "positions": [[up(x) for x in place] for place in out["positions"]],
                    "found": {k.upper(): v for k, v in out["found"].items()}})


@app.post("/api/openers")
def openers():
    """The tested opening words: one table from the saved replay for the mode you are playing (see wordle_coach/openers.py)."""
    p = _payload()
    hard, pool, exclude, _real_only, _weight = _settings(p)
    run, fallback = _opener_run(hard) if pool == "answers" else (None, False)
    rows = rows_from_run(run)
    if not rows:
        return jsonify({"available": False, "hard_mode": hard})
    win2, win2_equal, win2_n = _replay_win_by_two(run)
    best = min(r["avg"] for r in rows.values())
    ordered = sorted(rows, key=lambda w: (rows[w]["avg"], rows[w].get("lost", 0), w))
    return jsonify({"available": True, "hard_mode": hard, "fallback": fallback, "run_hard": run["hard_mode"], "date": run["date"], "n": run["n_answers"],
                    "knowledge": run["knowledge"], "exact": run["exact"], "bot_list": run["bot_list"], "win2_n": win2_n,
                    "best": pick_opener(rows, "best"), "safest": pick_opener(rows, "safest") if any("lost" in r for r in rows.values()) else None,
                    "rows": [{"word": w, "avg": rows[w]["avg"], "gap": rows[w]["avg"] - best,
                              "lost": rows[w].get("lost"), "worst": rows[w].get("worst"), "dist": rows[w].get("dist"),
                              "win2": win2.get(w), "win2_equal": win2_equal.get(w)} for w in ordered]})


@app.post("/api/compare")
def compare():
    p = _payload()
    hard, pool, exclude, _real_only, weight = _settings(p)      # (a comparison ignores "real guesses only": it can rate any word)
    history = _history(p)
    new_words = _new_words(p)
    word = p.get("word")
    if not isinstance(word, str):
        raise ValueError("'word' must be text.")
    with _lock:
        eng, prior, fallback_note = _resolve(history, pool, exclude, weight, new_words, _by_age(p))
        result = eng.compare(history, word, hard_mode=hard, pool=pool, prior=prior)
        norm = eng.normalise_history(history)
        result["mine_status"] = _profile(word.strip().lower(), eng)["status"]      # used / new / listed / bot: decides the wording
        text = explain_comparison(result, norm)
        outcomes = eng.outcome_groups(history, word, pool=pool)
        for g in outcomes["groups"]:
            g["examples"] = [w.upper() for w in g["examples"]]
    return jsonify({"mine": _stats_json(result["mine"]), "best": _stats_json(result["best"]),
                    "n": result["n"], "n_legal": result["n_legal"], "violation": result["violation"],
                    "expected": _expected_json(result["expected"]), "note": fallback_note,
                    "explain": text, "outcomes": outcomes})


# ------------------------------------------------------------ word list updates
@app.post("/api/words/check")
def words_check():
    global _pending_update
    summary, pending = updater.check_updates()
    _pending_update = pending
    return jsonify(summary)


@app.post("/api/words/apply")
def words_apply():
    global _pending_update
    with _lock:
        result = updater.apply_updates(_pending_update)
        _pending_update = {}
        _engines.clear()                      # rebuild with the new lists on the next request
    return jsonify(result)


@app.post("/api/words/nyt-sync")
def words_nyt_sync():
    result = updater.sync_nyt_past_answers(max_requests=40)
    if result["fetched"]:
        with _lock:
            _engines.clear()                  # past answers feed every engine's answer list, so rebuild them all
    return jsonify(result)


if __name__ == "__main__":
    print("Starting Wordle Coach (about 2 seconds, or a little longer on the very first run)... Ctrl+C or closing this window stops it.")
    first = updater.download_missing_lists()          # first run only: the two word lists are not shipped with the project
    if first["downloaded"]:
        print("First run: downloaded the word lists (" + " and ".join(first["downloaded"]) + ").")
    if first["error"]:
        sys.exit(f"Can't start: {first['error']}\nCheck your internet connection and run this again. The lists are downloaded "
                 "once. If this keeps failing, see 'Word lists and data files' in the README to add them by hand.")
    try:
        with _lock:
            get_engine(False)                 # warm up so the first page load is quick
    except (FileNotFoundError, ValueError) as err:
        sys.exit(f"Can't start: {err}")
    url = "http://127.0.0.1:5000"
    print(f"Ready: {url}")
    opener = None
    if "--no-browser" not in sys.argv:        # open your browser once the server has had a moment to listen
        opener = threading.Timer(1.0, webbrowser.open, args=(url,))
        opener.start()
    try:
        app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
    except OSError:
        if opener:
            opener.cancel()
        sys.exit("Port 5000 is already in use. Close the other copy of Wordle Coach (or whatever else is using the port), "
                 "then try again.")
