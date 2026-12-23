"""The RGB Cooling HAT's settings, data/rgb_cooling_hat/settings.json, written
by oasis-web and read by the daemon whenever the file changes: the fan's on and
off temperatures (hysteresis: this HAT's fan is on or off, no speed) and what
the LEDs show. Stdlib only."""
from oasis.common import jsonfile, paths

LEDS = ("thermal", "fan", "off")
DEFAULTS = {"fan_on": 60, "fan_off": 50, "leds": "thermal"}    # a Pi 4 idles warmer than old oasis's Pi 3 (55 / 48)
LIMITS = (35, 85)                                              # °C; the safety service acts from 80


def path():
    return paths.data_dir() / "rgb_cooling_hat" / "settings.json"


def clean(doc):
    """The settings as kept, or ValueError naming the field that is wrong."""
    out = dict(DEFAULTS)
    if not isinstance(doc, dict):
        raise ValueError("settings")
    for key in ("fan_on", "fan_off"):
        if key in doc:
            v = doc[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not LIMITS[0] <= v <= LIMITS[1]:
                raise ValueError(key)
            out[key] = round(float(v), 1)
    if "leds" in doc:
        if doc["leds"] not in LEDS:
            raise ValueError("leds")
        out["leds"] = doc["leds"]
    if out["fan_off"] >= out["fan_on"]:
        raise ValueError("fan_off")
    return out


def load():
    try:
        return clean(jsonfile.read_json(str(path()), default={}) or {})
    except ValueError:
        return dict(DEFAULTS)


def save(changes):
    doc = clean({**load(), **(changes or {})})
    jsonfile.write_json(str(path()), doc)                      # the daemon runs as the operator too
    return doc
