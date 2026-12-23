"""The L76X's settings, data/l76x/settings.json, written by oasis-web: whether
its 1PPS is wired to GPIO 4 (Waveshare's FAQ: pin 4 of Q1 soldered to it on
the revisions that need it). The installer reads it as root. Stdlib only."""
from oasis.common import jsonfile, paths

DEFAULTS = {"pps": False}


def path():
    return paths.data_dir() / "l76x" / "settings.json"


def load():
    doc = jsonfile.read_json(str(path()), default={})
    doc = doc if isinstance(doc, dict) else {}
    return {"pps": doc.get("pps") is True}


def save(pps):
    if not isinstance(pps, bool):
        raise ValueError("pps")
    jsonfile.write_json(str(path()), {"pps": pps})
    return load()
