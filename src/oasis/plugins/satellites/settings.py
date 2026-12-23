"""The operator's satellite settings, station-wide: which satellites are
monitored, the minimum elevation a pass must reach to be listed, whether the
horizon mask (when one is built) counts (use_mask), and whether a recording
is decoded when it ends (decode_after: hand, or auto).
data/satellites/settings.json, written by oasis-web (routes.py), reread by the
predictor when it changes. Stdlib only."""
import json
import os
import tempfile

FILE = "settings.json"
DEFAULT_MIN_ELEV = 10.0
MIN_ELEV_RANGE = (0.0, 60.0)
MAX_MONITORED = 500
DECODE_AFTER = ("hand", "auto")


def defaults():
    return {"monitored": [], "min_elev": DEFAULT_MIN_ELEV, "use_mask": True, "decode_after": "hand"}


def clean(doc):
    """The settings as kept, or ValueError naming what is wrong."""
    out = defaults()
    if not isinstance(doc, dict):
        raise ValueError("settings")
    if "monitored" in doc:
        mon = doc["monitored"]
        if not isinstance(mon, list) or len(mon) > MAX_MONITORED or not all(
                isinstance(n, int) and not isinstance(n, bool) and 0 < n < 1_000_000 for n in mon):
            raise ValueError("monitored")
        out["monitored"] = sorted(set(mon))
    if "min_elev" in doc:
        v = doc["min_elev"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not MIN_ELEV_RANGE[0] <= v <= MIN_ELEV_RANGE[1]:
            raise ValueError("min_elev")
        out["min_elev"] = float(v)
    if "use_mask" in doc:
        if not isinstance(doc["use_mask"], bool):
            raise ValueError("use_mask")
        out["use_mask"] = doc["use_mask"]
    if "decode_after" in doc:
        if doc["decode_after"] not in DECODE_AFTER:
            raise ValueError("decode_after")
        out["decode_after"] = doc["decode_after"]
    return out


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError):
        return defaults()


def save(doc, path):
    doc = clean(doc)
    path = os.fspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".settings.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    os.replace(tmp, path)
    return doc
