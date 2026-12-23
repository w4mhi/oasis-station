"""PWM Cooling's settings, data/pwm_fan/settings.json, written by oasis-web and
read by the installer as root: where the fan is (the Pi 5's fan connector, or a
GPIO pin) and its preset (common/fan_curve.py). Stdlib only."""
from oasis.common import fan_curve, jsonfile, paths

PINS = range(2, 28)                     # the header's BCM pins
MODEL = "/proc/device-tree/model"


def path():
    return paths.data_dir() / "pwm_fan" / "settings.json"


def pi5(model_path=MODEL):
    try:
        with open(model_path) as f:
            return f.read().startswith("Raspberry Pi 5")
    except OSError:
        return False


def defaults(on_pi5=None):
    """A Pi 5's own connector; elsewhere no pin until the operator chooses one."""
    return {"where": "pi5" if (pi5() if on_pi5 is None else on_pi5) else None, "preset": fan_curve.DEFAULT}


def clean(doc, on_pi5=None):
    """The settings as kept, or ValueError naming the field that is wrong."""
    on_pi5 = pi5() if on_pi5 is None else on_pi5
    out = defaults(on_pi5)
    if not isinstance(doc, dict):
        raise ValueError("settings")
    if "where" in doc:
        w = doc["where"]
        if w == "pi5" and on_pi5:
            out["where"] = "pi5"
        elif isinstance(w, int) and not isinstance(w, bool) and w in PINS:
            out["where"] = w
        elif w is not None:
            raise ValueError("where")
        else:
            out["where"] = None
    if "preset" in doc:
        if doc["preset"] not in fan_curve.PRESETS:
            raise ValueError("preset")
        out["preset"] = doc["preset"]
    return out


def load():
    try:
        return clean(jsonfile.read_json(str(path()), default={}) or {})
    except ValueError:
        return defaults()


def save(changes):
    doc = clean({**load(), **(changes or {})})
    jsonfile.write_json(str(path()), doc)
    return doc


def pins():
    """The GPIO pins the settings hold (manifest "gpio_set"): the fan's, when it is on one."""
    where = load()["where"]
    return [where] if isinstance(where, int) else []


def missing():
    """What Setup still asks for (manifest "ready"): a Pi without a fan connector needs the fan's pin."""
    return [] if load()["where"] is not None else ["pwm_fan.ready.where"]
