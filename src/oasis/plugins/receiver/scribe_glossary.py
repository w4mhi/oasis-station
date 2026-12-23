"""SCRIBE's glossary (decided 2026-10-23, specs/2026-10-23-scribe-glossary-spec.md):
the station's own words, the club, its towns, repeaters, regulars, the net's
phrases, so an unsure word that sounds like one is written as it.

data/receiver/scribe-glossary.json, the operator's (empty at first, in a backup).
One list for the station. Never given to Whistle as keywords: step 0 (the
2026-10-22 recordings) had it invent names it was given.

In a line's text a glossary word is one token, =Term|heard= with "_" for the
spaces in either: a click on it gives the heard word back.
"""
import re

from oasis.common import jsonfile, paths

MAX_TERMS, MAX_LEN, MIN_LEN = 500, 40, 4
TERM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'&-]*$")
TOKEN = re.compile(r"=([^=|]+)\|([^=]*)=")
UNSURE = re.compile(r"^~(.+)~$")
TAIL = re.compile(r"[.,!?;:]+$")
CLOSE = 0.75                    # how alike, 0..1: "Snowvark" for SnoVARC, "connation" for Carnation


def path(data_dir=None):
    return (paths.data_dir() if data_dir is None else data_dir) / "receiver" / "scribe-glossary.json"


def clean(term):
    """A term as kept, or None: one line of letters, digits and . ' & -, MIN_LEN to MAX_LEN."""
    term = " ".join(str(term or "").split())
    return term if MIN_LEN <= len(term) <= MAX_LEN and TERM.match(term) else None


def load(data_dir=None):
    doc = jsonfile.read_json(str(path(data_dir)), default={}) or {}
    terms = doc.get("terms") if isinstance(doc, dict) else None
    return [t for t in (clean(x) for x in terms or []) if t][:MAX_TERMS]


def save(terms, data_dir=None):
    """The list as given, cleaned, duplicates (any case) once, sorted. ValueError on a bad term."""
    out = {}
    for x in terms:
        term = clean(x)
        if term is None:
            raise ValueError(str(x)[:MAX_LEN + 10])
        out.setdefault(term.lower(), term)
    if len(out) > MAX_TERMS:
        raise ValueError("too many")
    kept = sorted(out.values(), key=str.lower)
    p = path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    jsonfile.write_json(str(p), {"terms": kept})
    return kept


def add(term, data_dir=None):
    return save(load(data_dir) + [term], data_dir)


def _sound(s):
    """A sound key: letters only, the usual spellings of a sound made one."""
    s = re.sub(r"[^a-z]", "", s.lower())
    for a, b in (("ph", "f"), ("ck", "k"), ("qu", "kw"), ("x", "ks"), ("gh", "g"), ("dg", "j"),
                 ("c(?=[eiy])", "s"), ("c", "k"), ("q", "k"), ("z", "s"), ("v", "f"), ("y", "i")):
        s = re.sub(a, b, s)
    s = re.sub(r"(?<=.)h", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def _alike(a, b):
    if not a or not b:
        return 0.0
    d = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, cb in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (ca != cb))
    return 1 - d[-1] / max(len(a), len(b))


def match(heard, terms):
    """The term an unsure word (or two) most likely was, or None: alike in letters
    or in sound by CLOSE at least; never one that is already the word."""
    h = re.sub(r"[^a-z]", "", heard.lower())
    if len(h) < MIN_LEN - 1:
        return None
    best, score = None, CLOSE
    for term in terms:
        t = re.sub(r"[^a-z]", "", term.lower())
        if t == h:
            return None
        s = max(_alike(h, t), _alike(_sound(h), _sound(t)))
        if s >= score and abs(len(t) - len(h)) <= max(2, len(t) // 3):
            best, score = term, s + 1e-9
    return best


def applied(text, terms):
    """A piece's marked text with each unsure word, or two side by side, that is
    close to a term written as it (=Term|heard=)."""
    if not terms:
        return text
    toks, out, i = (text or "").split(), [], 0
    while i < len(toks):
        for n in (2, 1):
            part = toks[i:i + n]
            if len(part) < n or not all(UNSURE.match(w) for w in part):
                continue
            heard = " ".join(UNSURE.match(w).group(1) for w in part)
            tail = TAIL.search(heard)
            tail = tail.group(0) if tail else ""
            term = match(heard[:len(heard) - len(tail)], terms)
            if term:
                out.append(f"={term.replace(' ', '_')}|{heard[:len(heard) - len(tail)].replace(' ', '_')}={tail}")
                i += n
                break
        else:
            out.append(toks[i])
            i += 1
    return " ".join(out)


def as_written(text):
    """The glossary's words as words ("North_Bend" back to "North Bend")."""
    return TOKEN.sub(lambda m: m.group(1).replace("_", " "), text or "")


def as_heard(text):
    return TOKEN.sub(lambda m: m.group(2).replace("_", " "), text or "")
