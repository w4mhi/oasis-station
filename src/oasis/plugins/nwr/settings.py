"""The weather watch's settings, data/nwr/settings.json: the channel (None =
follow the strongest) and the watched counties (SSCCC; empty = everywhere).
oasis-web writes them; the daemon reads the channel when it starts and is told
of a change by the nwr.channel call. Stdlib only (the daemon reads it too)."""
import re

from oasis.common import jsonfile, paths

CHANNELS = (162_400_000, 162_425_000, 162_450_000, 162_475_000, 162_500_000, 162_525_000, 162_550_000)
MAX_WATCH = 64
_CODE = re.compile(r"^\d{5,6}$")
DEFAULTS = {"channel": None, "watch": []}


def path():
    return paths.data_dir() / "nwr" / "settings.json"


def load():
    doc = jsonfile.read_json(str(path()), default={})
    out = dict(DEFAULTS)
    if isinstance(doc, dict):
        if doc.get("channel") in CHANNELS:
            out["channel"] = doc["channel"]
        if isinstance(doc.get("watch"), list):
            out["watch"] = [w for w in doc["watch"] if isinstance(w, str) and _CODE.match(w)]
    return out


def save(patch):
    """Merge a validated patch; raise ValueError naming the field."""
    if not isinstance(patch, dict):
        raise ValueError("settings")
    out = load()
    if "channel" in patch:
        if patch["channel"] is not None and patch["channel"] not in CHANNELS:
            raise ValueError("channel")
        out["channel"] = patch["channel"]
    if "watch" in patch:
        watch = patch["watch"]
        if not isinstance(watch, list) or len(watch) > MAX_WATCH or not all(
                isinstance(w, str) and _CODE.match(w) for w in watch):
            raise ValueError("watch")
        out["watch"] = sorted({w[1:] if len(w) == 6 else w for w in watch})
    jsonfile.write_json(str(path()), out)
    return out
