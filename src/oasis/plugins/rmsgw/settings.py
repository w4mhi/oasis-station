"""The RMS gateway's settings, data/rmsgw/settings.json (0600): its own
callsign (never the station's), its Winlink password, the channel and the
sysop record ACI sends. oasis-web writes it; rmsgw-configure reads it before
each start. Stdlib only."""
import re

from oasis.common import jsonfile, paths

BASE = re.compile(r"^[A-Z0-9]{3,6}$")
DEFAULTS = {
    "callsign": "", "password": "", "frequency_mhz": None,
    "power": 50, "height": 10, "gain": 0, "direction": 0, "hours": "24/7", "service_code": "PUBLIC",
    "sysop_name": "", "street1": "", "street2": "", "city": "", "state": "", "country": "",
    "postal_code": "", "email": "", "phones": "", "website": "", "comments": "",
}
TEXT_MAX = 128
NUMBERS = {"power": (0, 2000, "rmsgw.error.power"), "height": (0, 1000, "rmsgw.error.height"),
           "gain": (0, 30, "rmsgw.error.gain"), "direction": (0, 360, "rmsgw.error.direction")}


class Invalid(ValueError):
    def __init__(self, field, key):
        super().__init__(field)
        self.field, self.key = field, key


def path():
    return paths.data_dir() / "rmsgw" / "settings.json"


def valid_callsign(call):
    """None when it can be the gateway's, else the error's key: a callsign
    AX.25 can carry, with an SSID of 1-15 (0 is none). Refused, never
    repaired: a cut-down callsign is a valid one belonging to someone else."""
    raw = (call or "").strip().upper()
    if not raw:
        return "rmsgw.error.callsign_empty"
    if "/" in raw:
        return "rmsgw.error.callsign_slash"
    base, dash, ssid = raw.partition("-")
    if not BASE.match(base):
        return "rmsgw.error.callsign_base"
    if not dash:
        return "rmsgw.error.callsign_no_ssid"
    if not (ssid.isdigit() and 1 <= int(ssid) <= 15):
        return "rmsgw.error.callsign_ssid"
    return None


def load():
    doc = jsonfile.read_json(str(path()), default={})
    doc = doc if isinstance(doc, dict) else {}
    return {k: doc.get(k, v) for k, v in DEFAULTS.items()}


def _check(field, value):
    if field == "callsign":
        err = valid_callsign(value if isinstance(value, str) else "")
        if err:
            raise Invalid(field, err)
        return value.strip().upper()
    if field == "frequency_mhz":
        if value is None:
            return None
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 1.8 <= value <= 1300:
            raise Invalid(field, "rmsgw.error.frequency_mhz")
        return round(float(value), 6)
    if field in NUMBERS:
        lo, hi, key = NUMBERS[field]
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise Invalid(field, key)
        return value
    if not isinstance(value, str) or len(value) > TEXT_MAX or any(c in value for c in "\r\n\0"):
        raise Invalid(field, "rmsgw.error.text")
    return value.strip()


def save(changes):
    """Merge, check every changed field, write; nothing is written when one is bad."""
    if not isinstance(changes, dict) or any(k not in DEFAULTS for k in changes):
        raise Invalid("fields", "rmsgw.error.fields")
    merged = load()
    for k, v in changes.items():
        merged[k] = _check(k, v)
    jsonfile.write_json(str(path()), merged)            # 0600: jsonfile's default
    return merged


def missing():
    """What Setup still asks for (manifest "ready"): the gateway runs only with all three."""
    s = load()
    out = []
    if valid_callsign(s["callsign"]):
        out.append("rmsgw.ready.callsign")
    if not s["password"]:
        out.append("rmsgw.ready.password")
    if s["frequency_mhz"] is None:
        out.append("rmsgw.ready.frequency")
    return out
