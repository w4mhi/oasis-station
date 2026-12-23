"""The kiosk's layout, station-wide (specs/2026-10-28-kiosk-layout-spec.md §5):
AUTO (the board follows what is installed) or the operator's flags, one per
optional window in the order APRS ADS-B WEATHER SAT DATA ("10111").
data/kiosk/layout.json, written by oasis-web (routes.py). Stdlib only."""
import json
import os
import re
import tempfile

FILE = "layout.json"
FLAGS = re.compile(r"^[01]{5}$")


def defaults():
    return {"auto": True, "flags": None}


def clean(doc):
    """The layout as kept, or ValueError."""
    if not isinstance(doc, dict) or not isinstance(doc.get("auto"), bool):
        raise ValueError("auto")
    if doc["auto"]:
        return defaults()
    flags = doc.get("flags")
    if not isinstance(flags, str) or not FLAGS.match(flags):
        raise ValueError("flags")
    return {"auto": False, "flags": flags}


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
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".layout-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    os.replace(tmp, path)
    return doc
