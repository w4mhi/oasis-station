"""The receiver's station-wide settings, kept on the server: the squelch (dB over
the noise, 0..40 in 2 dB steps, the engine's), MONITOR's marked frequencies
(MON) and SCAN's choices: the lines kept (ringed: MONITOR's SCAN draws them) and
the ignored, each remembering whether it was ringed so it comes back so. Written by oasis-receiver on each change, read at its start. Stdlib only:
routes.py validates with it too."""
import os
import threading

from oasis.common import jsonfile

FILENAME = "receiver-settings.json"
SQL_MAX_DB, SQL_STEP_DB = 40, 2          # radio/engine.py's
MAX_MARKS = 15             # MONITOR draws 15 places (the maintainer, 2026-10-18): MON takes no more
MAX_IGNORED = 200
DEFAULTS = {"squelch_db": 0, "marks": [], "scan_kept": [], "scan_ignored": []}

_lock = threading.Lock()


def path(repo_root):
    return os.path.join(repo_root, "receiver", FILENAME)


def valid_db(db):
    return isinstance(db, int) and not isinstance(db, bool) and 0 <= db <= SQL_MAX_DB and db % SQL_STEP_DB == 0


def _from_pct(pct):
    """A squelch saved as 0..100 % (100 % = 30 dB): the nearest step in dB."""
    if not isinstance(pct, int) or isinstance(pct, bool) or not 0 <= pct <= 100:
        return 0
    return int(round(pct * 0.3 / SQL_STEP_DB)) * SQL_STEP_DB


def clean_marks(marks):
    """Hz ints, each once, at most MAX_MARKS; None when it is not a list of them or has more."""
    if not isinstance(marks, list):
        return None
    if not all(isinstance(m, int) and not isinstance(m, bool) and 0 < m < 10_000_000_000 for m in marks):
        return None
    out = sorted(set(marks))
    return out if len(out) <= MAX_MARKS else None


def clean_scan(kept, ignored):
    """(kept, ignored) cleaned, or None. kept: Hz, at most MAX_MARKS; ignored: [{hz, ringed}],
    at most MAX_IGNORED; a frequency is one or the other, never both."""
    kept = clean_marks(kept)
    if kept is None or not isinstance(ignored, list) or len(ignored) > MAX_IGNORED:
        return None
    out = {}
    for it in ignored:
        hz = it.get("hz") if isinstance(it, dict) else None
        if not (isinstance(hz, int) and not isinstance(hz, bool) and 0 < hz < 10_000_000_000):
            return None
        out[hz] = bool(it.get("ringed"))
    if set(kept) & set(out):
        return None
    return kept, [{"hz": hz, "ringed": out[hz]} for hz in sorted(out)]


def load(repo_root):
    doc = jsonfile.read_json(path(repo_root), default={}) if repo_root else {}
    doc = doc if isinstance(doc, dict) else {}
    db = doc.get("squelch_db") if "squelch_db" in doc else _from_pct(doc.get("squelch_pct"))
    stored = doc.get("marks")
    marks = clean_marks(stored[:MAX_MARKS] if isinstance(stored, list) else stored)    # kept before the cap: its first 15
    scan = clean_scan(doc.get("scan_kept", []), doc.get("scan_ignored", [])) or ([], [])
    return {"squelch_db": db if valid_db(db) else 0, "marks": marks if marks is not None else [],
            "scan_kept": scan[0], "scan_ignored": scan[1]}


def save(repo_root, **changes):
    """Merge changes in (already valid) and write; the whole document back."""
    with _lock:
        doc = dict(load(repo_root), **changes)
        if repo_root:
            os.makedirs(os.path.dirname(path(repo_root)), exist_ok=True)
            jsonfile.write_json(path(repo_root), doc)
        return doc
