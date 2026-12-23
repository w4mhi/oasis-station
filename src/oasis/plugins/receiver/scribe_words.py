"""SCRIBE's words for callsigns: configuration/receiver/scribe-words.json, read at
every START (the maintainer, 2026-10-22: "I could add more pronunciations later"),
so an edit takes effect at the next START with no restart.

Each START keeps a copy of what it loaded in data/receiver/scribe-words/ when it
differs from the last (KEPT copies): the shipped file is code and an upgrade
replaces it; data/ survives, and goes into a backup.

callsigns() finds the calls said plainly ("N0CALL", "KJ7 JNG"), phonetically
("november zero charlie ...") or mixed ("W for MHI"); the one after a speaker
word ("this is", "de" ...) is the station talking. It runs here, once a line is
written; the pages show what it found.
"""
import datetime
import json
import re

from oasis.common import paths

KEPT = 10
CALL = re.compile(r"^[A-Z]{1,2}[0-9][A-Z]{1,4}$")
PLAIN = re.compile(r"^[A-Z0-9]{1,6}$")
SENTENCE_END = re.compile(r"[.?!;:]$")
INITIAL = re.compile(r"^[A-Za-z0-9]\.$")                  # "K. B. 0": spelled, the stop ends nothing
ROMAN = re.compile(r"^[IVXLCDM]{2,}$")                     # "Hotel XVI": Whistle's numeral, never letters


def source():
    return paths.config("receiver", "scribe-words.json")


def backups(data_dir=None):
    return (paths.data_dir() if data_dir is None else data_dir) / "receiver" / "scribe-words"


def _lower_map(m):
    return {str(k).lower(): str(v) for k, v in (m or {}).items() if isinstance(k, str) and isinstance(v, str)}


def load(path=None):
    """The words, checked: {letters, digits, heard_as, speaker, inside, unfinished}. A file that
    cannot be read gives empty lists (no callsigns found), never a crash."""
    try:
        doc = json.loads((path or source()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    doc = doc if isinstance(doc, dict) else {}
    letters = {k: v.upper() for k, v in _lower_map(doc.get("letters")).items() if re.fullmatch(r"[A-Za-z]", v)}
    digits = {k: v for k, v in _lower_map(doc.get("digits")).items() if re.fullmatch(r"[0-9]", v)}
    speaker = [" ".join(str(s).lower().split()) for s in doc.get("speaker") or [] if isinstance(s, str)]
    return {"letters": letters, "digits": digits, "heard_as": _lower_map(doc.get("heard_as")),
            "speaker": [s for s in speaker if s], "inside": [str(w).lower() for w in doc.get("letters_only_inside") or []],
            "unfinished": [str(w).lower() for w in doc.get("letters_only_unfinished") or []]}


def keep(words, data_dir=None, now=None):
    """A copy of what was loaded, when it differs from the last one kept; the
    oldest dropped past KEPT. Returns its path, or None when nothing new."""
    folder = backups(data_dir)
    text = json.dumps(words, indent=1, sort_keys=True, ensure_ascii=False)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        kept = sorted(folder.glob("*.json"))
        if kept and kept[-1].read_text(encoding="utf-8") == text:
            return None
        path = folder / f"{(now or datetime.datetime.now()):%Y%m%d-%H%M%S}.json"
        path.write_text(text, encoding="utf-8")
        for old in sorted(folder.glob("*.json"))[:-KEPT]:
            old.unlink()
        return path
    except OSError:
        return None


def _piece(tok, s, words):
    w = tok.lower()
    if PLAIN.match(tok) and not (s and ROMAN.match(tok)):
        return tok                                              # N0CALL, KJ7, JNG, W, MHI
    if w in words["letters"] and not (w in words["inside"] and not s) \
            and not (w in words["unfinished"] and (not s or CALL.match(s))):
        return words["letters"][w]                              # "my" an M only inside a call; "Kenneth" a Q only before it is whole
    if re.fullmatch(r"[0-9]", w):
        return w
    if w in words["digits"] and s and s.isalpha():
        return words["digits"][w]                               # "for" is a 4 only after the prefix
    return None


def callsigns(text, words):
    """[{call, speaker}], the speaker first."""
    raw = re.sub(r"[~^]", "", text or "").split()
    toks = [re.sub(r"[^A-Za-z0-9]", "", w) for w in raw]
    found = {}
    i = 0
    while i < len(toks):
        s, j = "", i
        while j < len(toks):
            p = toks[j] and _piece(toks[j], s, words)
            if p is None or p == "":
                break
            s += p
            if SENTENCE_END.search(raw[j]) and not INITIAL.match(raw[j]):
                j += 1
                break
            if raw[j].endswith(","):
                nxt = toks[j + 1] and _piece(toks[j + 1], s, words) if j + 1 < len(toks) else None
                if CALL.match(s) and (not nxt or len(nxt) > 1):     # a comma ends a whole one, unless spelling goes on
                    j += 1
                    break
                if not CALL.match(s) and nxt and CALL.match(nxt):   # "Tango, N0ABC": the call is the next word
                    j += 1
                    break
            j += 1
        if j > i and CALL.match(s):
            before = [re.sub(r"[^a-z ]", "", w.lower()) for w in raw[max(0, i - 2):i]]
            speaker = " ".join(before) in words["speaker"] or (bool(before) and before[-1] in words["speaker"])
            found[s] = found.get(s, False) or speaker
            i = j
        else:
            i += 1
    return [{"call": c, "speaker": sp} for c, sp in sorted(found.items(), key=lambda kv: not kv[1])]


def joined(text, calls):
    """A call Whistle wrote in parts ("KJ7 RG") written whole, as its pill shows it;
    unsure (~) if any part was. Spoken words (phonetics) stay as heard."""
    raw, out, i = (text or "").split(), [], 0
    want = {c["call"] for c in calls}
    while i < len(raw):
        for n in (4, 3, 2):
            part = raw[i:i + n]
            bare = [re.sub(r"[~^]", "", w) for w in part]
            tail = re.search(r"[.,?!;:]*$", bare[-1]).group()
            core = [*bare[:-1], bare[-1][:len(bare[-1]) - len(tail)]]
            if len(part) == n and all(PLAIN.match(w) for w in core) and "".join(core) in want:
                unsure = any(w.startswith("~") for w in part)
                out.append(f"~{''.join(core)}~{tail}" if unsure else "".join(core) + tail)
                i += n
                break
        else:
            out.append(raw[i])
            i += 1
    return " ".join(out)


def for_pages(words):
    """What a page needs to suggest a correction: the phonetics' names and the sound-alikes."""
    names = sorted({w.capitalize() if w != "x-ray" else "X-ray" for w in words["letters"]
                    if words["letters"][w] and w in ("alfa", "bravo", "charlie", "delta", "echo", "foxtrot", "golf",
                                                      "hotel", "india", "juliett", "kilo", "lima", "mike", "november",
                                                      "oscar", "papa", "quebec", "romeo", "sierra", "tango", "uniform",
                                                      "victor", "whiskey", "x-ray", "yankee", "zulu")})
    digits = [w.capitalize() for w in ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
              if w in words["digits"]]
    return {"phonetics": names + digits, "heard_as": words["heard_as"]}
