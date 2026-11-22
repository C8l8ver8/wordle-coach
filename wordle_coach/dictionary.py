"""Meanings and pronunciation for a word, to help you learn what the words mean.

Offline first: data/dictionary.json (built by tools/build_dictionary.py) holds short meanings from Princeton WordNet 3.0
and an American pronunciation from the CMU Pronouncing Dictionary. There is no offline Australian or UK data, and this
tool does not make one up. Words the offline data lacks (newer words, names, many Scrabble-only words) can be looked up
online on request: only the word you typed is sent, to the free dictionaryapi.dev service (which sometimes also links
recordings tagged Australian, British or American) and, when that has no meaning, to Wiktionary.
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache
from pathlib import Path

from .words import DATA_DIR

ONLINE_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/"
WIKTIONARY_URL = "https://en.wiktionary.org/api/rest_v1/page/definition/"
ONLINE_TIMEOUT = 6
OFFLINE_SOURCE = "Meanings: Princeton WordNet 3.0. Pronunciation: CMU Pronouncing Dictionary (American English only)."


@lru_cache(maxsize=2)
def _load(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def clean_word(word) -> str:
    if not isinstance(word, str):
        raise ValueError("'word' must be text.")
    w = word.strip().lower()
    if not re.fullmatch(r"[a-z]{2,20}", w):
        raise ValueError("Type a single word using letters only (a-z).")
    return w


def lookup(word, data_dir: Path = DATA_DIR) -> dict:
    """Offline lookup. `found` is False when the offline data has neither a meaning nor a pronunciation."""
    w = clean_word(word)
    entry = _load(str(data_dir / "dictionary.json")).get(w)
    out = {"word": w.upper(), "found": False, "senses": [], "forms": [], "us": None, "us_say": None,
           "audio": {}, "source": OFFLINE_SOURCE, "online": False}
    if not entry:
        return out
    out["us"], out["us_say"] = entry.get("us"), entry.get("us_say")
    out["senses"] = [{"pos": pos, "defs": defs} for pos, defs in entry.get("d", [])]
    out["forms"] = [{"pos": pos, "base": base, "defs": defs} for pos, base, defs in entry.get("f", [])]
    out["found"] = bool(out["senses"] or out["forms"] or out["us"])
    out["has_meaning"] = bool(out["senses"] or out["forms"])
    return out


def accent_of(url: str) -> str | None:
    """Which accent a recording's file name says it is: 'au', 'uk' or 'us' (e.g. .../hello-au.mp3, ..._gb_1.mp3), else None."""
    name = url.rsplit("/", 1)[-1].lower()
    for accent, tags in (("au", ("-au.", "_au_", "-au-")), ("uk", ("-uk.", "_gb_", "-uk-", "_uk_")), ("us", ("-us.", "_us_", "-us-"))):
        if any(t in name for t in tags):
            return accent
    return None


def parse_online(data, word: str) -> dict:
    """Turn a dictionaryapi.dev response (a list of entries) into our shape. Pure, so it can be tested without the network."""
    senses, ipa, audio = [], None, {}
    for entry in data if isinstance(data, list) else []:
        ipa = ipa or entry.get("phonetic") or next((p.get("text") for p in entry.get("phonetics", []) if p.get("text")), None)
        for ph in entry.get("phonetics", []):
            url = ph.get("audio") or ""
            if url.startswith("//"):
                url = "https:" + url
            accent = accent_of(url) if url.startswith("https://") else None
            if accent and accent not in audio:
                audio[accent] = url
        for m in entry.get("meanings", []):
            defs = [d["definition"].strip() for d in m.get("definitions", [])[:3] if d.get("definition")]
            if defs:
                senses.append({"pos": m.get("partOfSpeech", ""), "defs": defs})
    return {"word": word.upper(), "found": bool(senses or audio), "senses": senses[:4], "forms": [], "us": None, "us_say": None,
            "other_ipa": ipa, "audio": audio, "has_meaning": bool(senses), "online": True,
            "source": "Looked up online at dictionaryapi.dev (the word you typed was sent to that service). Recordings, where it has them, are labelled by accent."}


_TAG = re.compile(r"<[^>]+>")


def parse_wiktionary(data, word: str) -> dict:
    """Turn a Wiktionary definition response ({"en": [{"partOfSpeech", "definitions": [{"definition": html}]}], ...}) into
    senses. Only the English entries are used. Pure, so it can be tested without the network."""
    senses = []
    for entry in (data.get("en") or []) if isinstance(data, dict) else []:
        defs = []
        for d in entry.get("definitions", [])[:3]:
            text = html.unescape(_TAG.sub("", d.get("definition", ""))).strip()
            if text:
                defs.append(text)
        if defs:
            senses.append({"pos": str(entry.get("partOfSpeech", "")).lower(), "defs": defs})
    return {"senses": senses[:4]}


def _fetch_json(url: str, opener):
    req = urllib.request.Request(url, headers={"User-Agent": "WordleCoach/1.0"})
    with opener(req, timeout=ONLINE_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def lookup_online(word, opener=urllib.request.urlopen) -> dict:
    """dictionaryapi.dev first (it can have recordings); if it has no meaning, Wiktionary (it has many more words).
    Only the word typed is sent. ConnectionError only when neither service could be reached."""
    w = clean_word(word)
    result = {"word": w.upper(), "found": False, "senses": [], "forms": [], "us": None, "us_say": None, "audio": {},
              "online": True, "has_meaning": False, "source": ""}
    failures, tried = 0, []
    try:
        result = parse_online(_fetch_json(ONLINE_URL + urllib.parse.quote(w), opener), w)
        tried.append("dictionaryapi.dev")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            tried.append("dictionaryapi.dev")
        else:
            failures += 1
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        failures += 1
    if not result["has_meaning"]:
        try:
            wk = parse_wiktionary(_fetch_json(WIKTIONARY_URL + urllib.parse.quote(w), opener), w)
            tried.append("Wiktionary")
            if wk["senses"]:
                result.update(senses=wk["senses"], has_meaning=True, found=True)
                result["wiktionary"] = True
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                tried.append("Wiktionary")
            else:
                failures += 1
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            failures += 1
    if failures and not tried:
        raise ConnectionError("Couldn't reach the online dictionaries. Check your internet connection and try again.")
    names = " and ".join(tried)
    if result.get("wiktionary"):
        result["source"] = ("Meaning from Wiktionary (CC BY-SA), found online. " +
                            ("Recordings, where there are any, come from dictionaryapi.dev. " if result["audio"] else "") +
                            "Only the word you typed was sent.")
    elif result["has_meaning"]:
        result["source"] = ("Looked up online at dictionaryapi.dev (the word you typed was sent to that service). "
                            "Recordings, where it has them, are labelled by accent.")
    elif failures:
        result["source"] = (f"No entry found at {names}, but the other online dictionary could not be reached, "
                            "so it may still have one. Try again in a moment.")
    else:
        result["source"] = f"Looked up online at {names}: no entry for that word."
    return result
