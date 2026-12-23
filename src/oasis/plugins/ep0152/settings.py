"""The EP-0152's settings, data/ep0152/settings.json, written by oasis-web: the
fan's preset (common/fan_curve.py: the kernel's overlay in config.txt, so a
change is a refresh job taken in at the next reboot) and what the LEDs show
(the daemon reads the file again when it changes). Stdlib only."""
from oasis.common import fan_curve, jsonfile, paths

LEDS = ("thermal", "fan", "off")
DEFAULTS = {"preset": fan_curve.DEFAULT, "leds": "thermal"}


def path():
    return paths.data_dir() / "ep0152" / "settings.json"


def clean(doc):
    """The settings as kept (a key it does not know is dropped), or ValueError naming the field that is wrong."""
    out = dict(DEFAULTS)
    if not isinstance(doc, dict):
        raise ValueError("settings")
    if "preset" in doc:
        if doc["preset"] not in fan_curve.PRESETS:
            raise ValueError("preset")
        out["preset"] = doc["preset"]
    if "leds" in doc:
        if doc["leds"] not in LEDS:
            raise ValueError("leds")
        out["leds"] = doc["leds"]
    return out


def load():
    try:
        return clean(jsonfile.read_json(str(path()), default={}) or {})
    except ValueError:
        return dict(DEFAULTS)


def save(changes):
    doc = clean({**load(), **(changes or {})})
    jsonfile.write_json(str(path()), doc)
    return doc
