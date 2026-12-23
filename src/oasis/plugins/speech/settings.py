"""The station's speech settings, data/speech/settings.json, written by
oasis-web: the quiet hours (local hours; from 22 to 7 means 22:00-06:59),
which every screen's player applies to every announcement. Stdlib only."""
import json
import os
import tempfile

FILE = "settings.json"


def defaults():
    return {"quiet_from": 22, "quiet_to": 7}


def clean(doc):
    """The settings as kept, or ValueError naming what is wrong. from == to: never quiet."""
    if not isinstance(doc, dict):
        raise ValueError("settings")
    out = defaults()
    for key in ("quiet_from", "quiet_to"):
        if key in doc:
            v = doc[key]
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 23:
                raise ValueError(key)
            out[key] = v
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
        json.dump(doc, f, indent=2)
    os.replace(tmp, path)
    return doc
