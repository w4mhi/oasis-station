"""The bench's own files under data/bench/: saved sweeps (one file each, the
newest KEEP_SWEEPS kept) and TUNE records (records.json, written whole).
oasis-bench creates sweeps; oasis-web relabels, deletes and owns the records."""
import os
import re
import threading
import time

from oasis.common import jsonfile, paths
from oasis.plugins.bench import tune
from oasis.plugins.bench.sweep import KEEP_SWEEPS

_ID = re.compile(r"^(\d{8}-\d{6})-([0-9a-f]{4})$")
_SUMMARY = ("id", "at", "serial", "label", "lo_hz", "hi_hz", "step_hz", "req_step_hz", "gain", "dwell_s")
_SERIAL = re.compile(r"^[0-9A-Za-z_-]{1,32}$")
FREQ_HZ = (24_000_000, 1_766_000_000)
MAX_RECORDS = 500
_LOCK = threading.Lock()       # oasis-web has threads; read-modify-write must not interleave


def _root():
    return paths.data_dir() / "bench"


def sweeps_dir():
    return _root() / "sweeps"


def records_path():
    return _root() / "records.json"


def _ids():
    try:
        names = os.listdir(sweeps_dir())
    except FileNotFoundError:
        return []
    return sorted(n[:-5] for n in names if n.endswith(".json") and _ID.match(n[:-5]))


def _new_id():
    """Time plus a counter, not a random suffix: ids sort in save order even within one second."""
    stamp, n = time.strftime("%Y%m%d-%H%M%S"), 0
    ids = _ids()
    if ids:
        last_stamp, last_n = _ID.match(ids[-1]).groups()
        if last_stamp >= stamp:
            stamp, n = last_stamp, int(last_n, 16) + 1
    if n > 0xFFFF:
        raise OSError("sweep id counter exhausted")
    return f"{stamp}-{n:04x}"


def save_sweep(record):
    sid = _new_id()
    jsonfile.write_json(str(sweeps_dir() / f"{sid}.json"), dict(record, id=sid, at=record.get("at") or int(time.time())), indent=None)
    for old in _ids()[:-KEEP_SWEEPS]:
        if old != sid:
            delete_sweep(old)
    return sid


def sweep(sid):
    if not isinstance(sid, str) or not _ID.match(sid):
        return None
    doc = jsonfile.read_json(str(sweeps_dir() / f"{sid}.json"), default=None)
    return doc if isinstance(doc, dict) and doc else None


def sweeps():
    out = []
    for sid in reversed(_ids()):
        doc = sweep(sid)
        if doc:
            out.append({k: doc.get(k) for k in _SUMMARY})
    return out


def relabel(sid, label):
    with _LOCK:
        doc = sweep(sid)
        if doc is None:
            return False
        jsonfile.write_json(str(sweeps_dir() / f"{sid}.json"), dict(doc, label=str(label)[:60]), indent=None)
        return True


def delete_sweep(sid):
    if not isinstance(sid, str) or not _ID.match(sid):
        return False
    try:
        os.unlink(sweeps_dir() / f"{sid}.json")
        return True
    except FileNotFoundError:
        return False


# ---- TUNE records

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _text(max_len):
    return lambda v: isinstance(v, str) and len(v) <= max_len


_RULES = (
    ("label", _text(60)),
    ("environment", _text(120)),
    ("serial", lambda v: isinstance(v, str) and bool(_SERIAL.match(v))),
    ("model", _text(40)),
    ("freq_hz", lambda v: _is_int(v) and FREQ_HZ[0] <= v <= FREQ_HZ[1]),
    ("gain", lambda v: _is_num(v) and v in tune.GAINS),
    ("ppm", lambda v: _is_int(v) and -200 <= v <= 200),
    ("fir", lambda v: v is None or (_is_int(v) and 0 <= v <= 9)),     # None: off, no -F
    ("vol", lambda v: _is_num(v) and 0.01 <= v <= 8.0),
    ("decoder", lambda v: v in ("direwolf", "multimon")),
    ("per_min", lambda v: _is_int(v) and v >= 0),
    ("level", lambda v: _is_int(v) and 0 <= v <= 100),
)


MAX_STEPS = 200
STEP_S_RANGE = (5, 600)
_STAGE_VALUE = {"gain": lambda v: _is_num(v) and v in tune.GAINS,
                "ppm": lambda v: _is_int(v) and -200 <= v <= 200,
                "fir": lambda v: v is None or (_is_int(v) and 0 <= v <= 9),
                "vol": lambda v: _is_num(v) and v in tune.VOL_CHOICES}


def _valid_steps(steps):
    """[{stage, value, per_min, level}], each checked as the record's own fields are."""
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        raise ValueError("steps")
    out = []
    for st in steps:
        if not isinstance(st, dict) or st.get("stage") not in _STAGE_VALUE:
            raise ValueError("steps")
        if not _STAGE_VALUE[st["stage"]](st.get("value")):
            raise ValueError("steps")
        if not _is_int(st.get("per_min")) or st["per_min"] < 0 or not _is_int(st.get("level")) or not 0 <= st["level"] <= 100:
            raise ValueError("steps")
        out.append({k: st[k] for k in ("stage", "value", "per_min", "level")})
    return out


def valid_record(rec):
    """The cleaned record (the known fields only), or ValueError naming the first bad field."""
    if not isinstance(rec, dict):
        raise ValueError("record")
    out = {}
    for field, ok in _RULES:
        if field not in rec or not ok(rec[field]):
            raise ValueError(field)
        out[field] = rec[field]
    if "at" in rec:
        if not _is_int(rec["at"]) or rec["at"] < 0:
            raise ValueError("at")
        out["at"] = rec["at"]
    # A TUNE run's every step, not only its winner (the maintainer, 2026-10-09:
    # for an antenna that acts up, the run is the evidence); optional, as
    # LISTEN's records and older ones have none.
    if "steps" in rec:
        out["steps"] = _valid_steps(rec["steps"])
        if not _is_int(rec.get("step_s")) or not STEP_S_RANGE[0] <= rec["step_s"] <= STEP_S_RANGE[1]:
            raise ValueError("step_s")
        out["step_s"] = rec["step_s"]
    return out


def records():
    doc = jsonfile.read_json(str(records_path()), default=[])
    return [r for r in doc if isinstance(r, dict)] if isinstance(doc, list) else []


def _load_strict():
    """The stored list; a file that exists but cannot be read as one raises, so a write never erases it."""
    try:
        doc = jsonfile.read_json(str(records_path()), default=[], strict=True)
    except (OSError, ValueError):
        raise ValueError("records")
    if not isinstance(doc, list):
        raise ValueError("records")
    return [r for r in doc if isinstance(r, dict)]


def _write(recs):
    if len(recs) > MAX_RECORDS:
        raise ValueError("records")
    jsonfile.write_json(str(records_path()), recs)


def save_record(rec):
    clean = valid_record(rec)
    clean["id"] = os.urandom(4).hex()
    clean["at"] = int(time.time())
    with _LOCK:
        _write(_load_strict() + [clean])
    return clean


def delete_record(rid):
    with _LOCK:
        recs = _load_strict()
        kept = [r for r in recs if r.get("id") != rid]
        if len(kept) != len(recs):
            _write(kept)
        return len(kept) != len(recs)


def export():
    return {"oasis_bench": 1, "records": records()}


def import_(doc):
    """Add every record of an export, or none: one bad record raises ValueError(field)."""
    if not isinstance(doc, dict) or doc.get("oasis_bench") != 1 or not isinstance(doc.get("records"), list):
        raise ValueError("oasis_bench")
    clean = []
    for r in doc["records"]:
        c = valid_record(r)
        c["id"] = os.urandom(4).hex()
        clean.append(c)
    with _LOCK:
        if clean:
            _write(_load_strict() + clean)
    return len(clean)
