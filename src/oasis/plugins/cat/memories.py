"""RADIO's memories: the operator's channels for the station's radios, with the
repeater each needs (duplex, offset, tone), in data/cat/memories.json. Its own
list, apart from SIGINT's: a receiver's memory has no offset or tone.
Stdlib only."""
import os
import re
import threading

from oasis.common import jsonfile

FILENAME = "memories.json"
MAX = 500
NAME_MAX = 40
LOCATION_MAX = 9999
MODES = {"FM", "AM", "USB", "LSB", "CW", "RTTY", "WFM", "DV"}
SHIFTS = {"S", "-", "+"}
TONE_MODES = {"OFF", "TONE", "TSQL"}
CTCSS = {670, 693, 719, 744, 770, 797, 825, 854, 885, 915, 948, 974, 1000, 1035, 1072, 1109, 1148, 1188, 1230, 1273,
         1318, 1365, 1413, 1462, 1514, 1567, 1598, 1622, 1655, 1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899, 1928,
         1966, 1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541}
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_lock = threading.Lock()


def path(data_dir):
    return os.path.join(data_dir, "cat", FILENAME)


def clean(entry):
    """One memory as stored, or None when it is not one."""
    if not isinstance(entry, dict):
        return None
    f, mode = entry.get("f"), entry.get("mode", "FM")
    if not isinstance(f, int) or isinstance(f, bool) or not 30_000 <= f <= 6_000_000_000 or mode not in MODES:
        return None
    name = CONTROL.sub("", str(entry.get("name") or "")).strip()[:NAME_MAX]
    shift = entry.get("shift", "S")
    offset = entry.get("offset", 0)
    tone_mode = entry.get("tone_mode", "OFF")
    tone = entry.get("tone", 1000)
    if (shift not in SHIFTS or tone_mode not in TONE_MODES or not isinstance(offset, int) or isinstance(offset, bool)
            or not 0 <= offset <= 10_000_000 or tone not in CTCSS):
        return None
    ch = entry.get("ch")                       # CHIRP's Location, when the plan gave one
    kept = isinstance(ch, int) and not isinstance(ch, bool) and 0 <= ch <= LOCATION_MAX
    return {"f": f, "mode": mode, "name": name, "shift": shift, "offset": offset, "tone_mode": tone_mode, "tone": tone,
            **({"ch": ch} if kept else {})}


def load(data_dir):
    doc = jsonfile.read_json(path(data_dir), default={}) if data_dir else {}
    items = doc.get("memories") if isinstance(doc, dict) else None
    return [m for m in (clean(e) for e in (items or [])) if m]


def save(data_dir, entries):
    """(kept, dropped): what was written, and how many entries were not memories."""
    if not isinstance(entries, list):
        raise ValueError("not a list")
    kept = [m for m in (clean(e) for e in entries[:MAX]) if m]
    with _lock:
        os.makedirs(os.path.dirname(path(data_dir)), exist_ok=True)
        jsonfile.write_json(path(data_dir), {"memories": kept})
    return kept, len(entries) - len(kept)
