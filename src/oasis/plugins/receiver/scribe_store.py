"""SCRIBE's transcript on the station (decided 2026-10-22): every screen sees the
same lines and the same corrections. One file a day, data/receiver/scribe/
YYYY-MM-DD.jsonl, a line a transmission; kept KEEP_DAYS (30) by default, the
operator's number in Setup up to MAX_DAYS (a year: Romania asks for one).

A line's text marks ~unsure~ words (Whistle's), ^corrected^ ones and the
glossary's (=Term|heard=, scribe_glossary: unsure as heard, so WEAK COPY counts them). The first
correction keeps the line as heard; a whole line rewritten is "edited". WEAK COPY
is how it was heard: under WEAK_DB over the noise, or over WEAK_SHARE of its
words unsure; a correction never clears it.

oasis-scribe writes (a line when its transmission ends, a correction, a line's ×,
CLEAR: all of today's); oasis-web reads (SAVE). A transmission is kept whole or
not at all (oasis-scribe drops one cut short). Each write replaces the day's file whole, so a reader never sees
half a line.
"""
import datetime
import json
import os
import re
import tempfile

from oasis.common import jsonfile, paths
from oasis.plugins.receiver import scribe_glossary

KEEP_DAYS, MIN_DAYS, MAX_DAYS = 30, 1, 366
WEAK_DB, WEAK_SHARE = 15, 0.4
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def folder(data_dir=None):
    return (paths.data_dir() if data_dir is None else data_dir) / "receiver" / "scribe"


def settings_path(data_dir=None):
    return (paths.data_dir() if data_dir is None else data_dir) / "receiver" / "scribe-settings.json"


def keep_days(data_dir=None):
    doc = jsonfile.read_json(str(settings_path(data_dir)), default={}) or {}
    n = doc.get("keep_days") if isinstance(doc, dict) else None
    return n if isinstance(n, int) and MIN_DAYS <= n <= MAX_DAYS else KEEP_DAYS


def set_keep_days(n, data_dir=None):
    if not isinstance(n, int) or isinstance(n, bool) or not MIN_DAYS <= n <= MAX_DAYS:
        raise ValueError("keep_days")
    path = settings_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = jsonfile.read_json(str(path), default={}) or {}
    doc["keep_days"] = n
    jsonfile.write_json(str(path), doc)


def plain(text):
    return re.sub(r"[~^]", "", scribe_glossary.as_written(text))


def unsure_share(text):
    words = (text or "").split()
    unsure = len(re.findall(r"~[^~]+~", text or "")) + len(scribe_glossary.TOKEN.findall(text or ""))
    return unsure / len(words) if words else 0.0


def weak(line):
    return (line.get("db") or 0) < WEAK_DB or unsure_share(line.get("heard_marked") or line.get("text")) > WEAK_SHARE



def word_fixed(line, word, text):
    """One word of a line (word = its index) made text, marked ^corrected^; the line
    as heard kept once. False when there is no such word or nothing to put there."""
    toks = line["text"].split()
    if not 0 <= word < len(toks) or not str(text or "").strip():
        return False
    if not line.get("heard_marked"):
        line["heard_marked"] = line["text"]
    punct = re.search(r"[.,!?;:]*$", plain(toks[word])).group(0)
    toks[word] = f"^{' '.join(str(text).split())}{punct}^"
    line["text"] = " ".join(toks)
    return True

class Store:
    """find: text -> its callsigns (scribe_words.callsigns with the words loaded at
    START), stored with the line when it is added or corrected."""

    def __init__(self, data_dir=None, find=None):
        self.dir = folder(data_dir)
        self.find = find

    def path(self, day):
        if not DAY.match(day or ""):
            raise ValueError("day")
        return self.dir / f"{day}.jsonl"

    def days(self):
        try:
            return sorted((p.stem for p in self.dir.glob("*.jsonl") if DAY.match(p.stem)), reverse=True)
        except OSError:
            return []

    def lines(self, day):
        try:
            with open(self.path(day), encoding="utf-8") as f:
                return [json.loads(x) for x in f if x.strip()]
        except (OSError, ValueError):
            return []

    def _write(self, day, lines):
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=f".{day}.")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for line in lines:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        os.replace(tmp, self.path(day))

    def add(self, line):
        """A finished transmission: its day's file gains it."""
        line = dict(line, weak=weak(line))
        if self.find:
            line["calls"] = self.find(line["text"])
        day = line["day"]
        self._write(day, self.lines(day) + [line])
        return line

    def correct(self, lid, text=None, word=None):
        """A correction: the whole line (text), or one word (word = its index, text the
        new word). Returns the line, or None when no such line."""
        day = lid[:10]
        lines = self.lines(day)
        for line in lines:
            if line.get("id") != lid:
                continue
            if word is None:
                if not line.get("heard_marked"):
                    line["heard_marked"] = line["text"]
                new = " ".join(str(text or "").split())
                if not new or new == plain(line["text"]):
                    return line
                line["text"], line["edited"] = new, True
            elif not word_fixed(line, word, text):
                return None
            if self.find:
                line["calls"] = self.find(line["text"])
            self._write(day, lines)
            return line
        return None

    def delete(self, lid):
        """One line gone from its day's file (the line's ×). True when it was there."""
        day = lid[:10]
        lines = self.lines(day)
        kept = [ln for ln in lines if ln.get("id") != lid]
        if len(kept) == len(lines):
            return False
        self._write(day, kept)
        return True

    def clear(self, day):
        """CLEAR: the day's lines gone, file and all (all or nothing)."""
        try:
            self.path(day).unlink()
        except FileNotFoundError:
            pass

    def prune(self, keep, today=None):
        """Days older than keep deleted; returns them."""
        today = today or datetime.date.today()
        gone = []
        for day in self.days():
            if (today - datetime.date.fromisoformat(day)).days >= keep:
                try:
                    self.path(day).unlink()
                    gone.append(day)
                except OSError:
                    pass
        return gone


def dur(s):
    s = float(s or 0)
    return f"{int(s // 60)}:{int(round(s % 60)):02d}" if s >= 60 else f"{s:.1f} s"


def saved(lines):
    """SAVE's text: one line a transmission, [unsure] words bracketed, its flags
    first ([WEAK COPY], [EDITED]) and, once corrected, the line as heard under it."""
    out = []
    for line in lines:
        flags = []
        if line.get("weak"):
            flags.append("[WEAK COPY]")
        if line.get("edited") or "^" in (line.get("text") or ""):
            flags.append("[EDITED]")
        text = scribe_glossary.TOKEN.sub(lambda m: f"[glossary: {m.group(1).replace('_', ' ')}]", line.get("text") or "")
        text = re.sub(r"~([^~]+)~", r"[\1]", text)
        text = re.sub(r"\^([^^]+)\^", r"\1", text)
        out.append(f"{line.get('t', '')}  {line.get('hz', 0):.3f}  {dur(line.get('dur'))}  "
                   f"+{round(line.get('db') or 0)} dB  " + " ".join(flags + [text]))
        heard = plain(scribe_glossary.as_heard(line.get("heard_marked") or line.get("text")))
        if heard != plain(line.get("text")):
            out.append(f"          as heard: {heard}")
    return "\n".join(out) + ("\n" if out else "")
