"""Build data/dictionary.json from Princeton WordNet 3.0 (meanings) and the CMU Pronouncing Dictionary (pronunciation).

Not needed to run the coach - the built file ships with it. To rebuild:
    python tools/build_dictionary.py PATH_TO_WORDNET_3.0_DICT_FOLDER
(the folder holding data.noun, index.noun, noun.exc ...) with `pip install cmudict` available.

WordNet 3.0 Copyright 2006 by Princeton University. All rights reserved. It is used under the WordNet licence
(https://wordnet.princeton.edu/license-and-commercial-use). The CMU Pronouncing Dictionary is public domain (BSD-style).
Only the American pronunciation is stored (no Australian or UK data is available offline, and deriving one by rules was rejected).
"""
import json
import re
import sys
from pathlib import Path

POS = {"noun": "n", "verb": "v", "adj": "a", "adv": "r"}
POS_NAME = {"n": "noun", "v": "verb", "a": "adjective", "r": "adverb"}
ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- pronunciation
US = {"AA": "ɑ", "AE": "æ", "AH": "ʌ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ", "EH": "ɛ", "ER": "ɝ", "EY": "eɪ", "IH": "ɪ",
      "IY": "i", "OW": "oʊ", "OY": "ɔɪ", "UH": "ʊ", "UW": "u",
      "B": "b", "CH": "tʃ", "D": "d", "DH": "ð", "F": "f", "G": "ɡ", "HH": "h", "JH": "dʒ", "K": "k", "L": "l", "M": "m",
      "N": "n", "NG": "ŋ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ", "T": "t", "TH": "θ", "V": "v", "W": "w", "Y": "j",
      "Z": "z", "ZH": "ʒ"}
VOWELS = set(US) & {"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"}


def split(phones):
    out = []
    for p in phones:
        m = re.fullmatch(r"([A-Z]+)([012]?)", p)
        out.append((m.group(1), m.group(2)))
    return out


def stress_marks(items, consonants, vowel_fn):
    """Join (phone, stress) pairs into an IPA string. A stress mark goes before the syllable's consonant onset
    (up to two consonants back), and single-syllable words get none."""
    n_vowels = sum(1 for b, _ in items if b in VOWELS)
    out = []                                  # list of (is_vowel, text)
    for i, (b, s) in enumerate(items):
        if b in VOWELS:
            mark = {"1": "ˈ", "2": "ˌ"}.get(s, "") if n_vowels > 1 else ""
            if mark:
                j = len(out)
                while j > 0 and len(out) - j < 2 and not out[j - 1][0] and out[j - 1][1] != "ˈ":
                    j -= 1
                if j == 1 and out[0][1] == "s":     # keep an "s" cluster together, e.g. ˈstɑɹ
                    j = 0
                out.insert(j, (False, mark))
            out.append((True, vowel_fn(i)))
        else:
            out.append((False, consonants.get(b, "")))
    return "".join(t for _, t in out)


def _us_vowels(items):
    def vowel(i):
        b, s = items[i]
        if b == "AH":
            return "ʌ" if s in "12" else "ə"
        if b == "ER":
            return "ɝ" if s in "12" else "ɚ"
        return US[b]
    return vowel


def us_ipa(phones):
    items = split(phones)
    return stress_marks(items, US, _us_vowels(items))


def us_say(phones):
    items = split(phones)
    v = _us_vowels(items)
    return respell(items, {i: SAY_VOWEL[v(i)] for i, (b, _) in enumerate(items) if b in VOWELS})


# ---------------------------------------------------------------- plain-English respelling
# For people who do not read IPA: "TARPS" -> "tahrps", with the stressed syllable in CAPITALS.
SAY_VOWEL = {"ɑ": "ah", "æ": "a", "ʌ": "uh", "ə": "uh", "ɔ": "aw", "aʊ": "ow", "aɪ": "y", "ɛ": "eh", "ɝ": "er", "ɚ": "er",
             "eɪ": "ay", "ɪ": "ih", "i": "ee", "oʊ": "oh", "ɔɪ": "oy", "ʊ": "uu", "u": "oo"}
SAY_CONS = {"B": "b", "CH": "ch", "D": "d", "DH": "th", "F": "f", "G": "g", "HH": "h", "JH": "j", "K": "k", "L": "l", "M": "m",
            "N": "n", "NG": "ng", "P": "p", "R": "r", "S": "s", "SH": "sh", "T": "t", "TH": "th", "V": "v", "W": "w", "Y": "y",
            "Z": "z", "ZH": "zh"}
ONSET_FIRST = {"P", "B", "T", "D", "K", "G", "F", "V", "TH"}
ONSET_SECOND = {"L", "R", "W", "Y"}


def respell(items, vowel_say):
    """Spell the sounds the way English readers expect, split into syllables with the stressed one in capitals."""
    nuclei = [i for i, (b, _) in enumerate(items) if b in VOWELS]
    if not nuclei:
        return "".join(SAY_CONS.get(b, "") for b, _ in items)
    # where each syllable starts: a lone consonant goes with the next vowel; in a cluster the first consonant stays with
    # the previous vowel unless the cluster can start a word (pr, bl, tw ...)
    starts = [0]
    for a, b in zip(nuclei, nuclei[1:]):
        gap = list(range(a + 1, b))
        if len(gap) <= 1:
            starts.append(gap[0] if gap else b)
        elif len(gap) == 2 and not (items[gap[0]][0] in ONSET_FIRST and items[gap[1]][0] in ONSET_SECOND):
            starts.append(gap[1])
        else:
            starts.append(gap[1] if len(gap) > 2 else gap[0])
    starts.append(len(items))
    syllables = []
    for k in range(len(nuclei)):
        text = ""
        for i in range(starts[k], starts[k + 1]):
            b, _ = items[i]
            text += vowel_say[i] if b in VOWELS else SAY_CONS.get(b, "")
        syllables.append(text)
    if len(syllables) > 1:
        loud = next((k for k, i in enumerate(nuclei) if items[i][1] == "1"), None)
        if loud is not None:
            syllables[loud] = syllables[loud].upper()
    return "-".join(syllables)


# ---------------------------------------------------------------- WordNet
def load_wordnet(folder):
    folder = Path(folder)
    senses = {}           # (pos, word) -> [gloss...] in frequency order
    for name, p in POS.items():
        gl = {}
        for line in (folder / f"data.{name}").read_text(encoding="utf-8").splitlines():
            if line.startswith("  "):
                continue
            head, _, gloss = line.partition(" | ")
            off = head.split()[0]
            gl[off] = gloss.strip()
        for line in (folder / f"index.{name}").read_text(encoding="utf-8").splitlines():
            if line.startswith("  "):
                continue
            f = line.split()
            lemma, n_syn = f[0], int(f[2])
            n_ptr = int(f[3])
            offsets = f[6 + n_ptr:6 + n_ptr + n_syn]
            senses[(p, lemma.replace("_", " "))] = [gl[o] for o in offsets]
    exc = {}
    for name, p in POS.items():
        path = folder / f"{name}.exc"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                f = line.split()
                if len(f) >= 2:
                    exc[(p, f[0])] = f[1]
    return senses, exc


SUFFIXES = {"n": [("s", ""), ("ses", "s"), ("xes", "x"), ("zes", "z"), ("ches", "ch"), ("shes", "sh"), ("ies", "y")],
            "v": [("s", ""), ("ies", "y"), ("es", "e"), ("es", ""), ("ed", "e"), ("ed", ""), ("ing", "e"), ("ing", "")],
            "a": [("er", ""), ("est", ""), ("er", "e"), ("est", "e")],
            "r": []}


def morphy(word, p, senses, exc):
    if (p, word) in exc and (p, exc[(p, word)]) in senses:
        return exc[(p, word)]
    for suf, rep in SUFFIXES[p]:
        if word.endswith(suf):
            base = word[: len(word) - len(suf)] + rep
            if (p, base) in senses:
                return base
    return None


def clean(gloss):
    gloss = gloss.split(";")[0].strip()          # drop the quoted example sentences
    return gloss[:1].upper() + gloss[1:] if gloss else gloss


def build(wn_dir, words):
    import cmudict
    cmu = cmudict.dict()
    senses, exc = load_wordnet(wn_dir)
    out = {}
    for w in sorted(words):
        entry = {}
        defs, forms = [], []
        for p in "nvar":
            if (p, w) in senses:
                defs.append([POS_NAME[p], [clean(g) for g in senses[(p, w)][:3]]])
        if not defs:
            for p in "nvar":
                base = morphy(w, p, senses, exc)
                if base and base != w:
                    forms.append([POS_NAME[p], base, [clean(g) for g in senses[(p, base)][:2]]])
        if defs:
            entry["d"] = defs[:3]
        if forms:
            entry["f"] = forms[:2]
        if w in cmu:
            ph = cmu[w][0]
            entry["us"] = us_ipa(ph)
            entry["us_say"] = us_say(ph)
        if entry:
            out[w] = entry
    return out


if __name__ == "__main__":
    wn_dir = sys.argv[1]
    sys.path.insert(0, str(ROOT))
    from wordle_coach.words import load_lists
    answers, guesses = load_lists()
    data = build(wn_dir, set(guesses))
    path = ROOT / "data" / "dictionary.json"
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_def = sum(1 for e in data.values() if "d" in e or "f" in e)
    n_pr = sum(1 for e in data.values() if "us" in e)
    print(f"{len(data)} words: {n_def} with meanings, {n_pr} with pronunciation -> {path} ({path.stat().st_size // 1024} KB)")
