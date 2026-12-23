"""The battery's settings, data/victron/settings.json (0600: the key is a
secret), written by oasis-web from Setup and read by the reader:

  sensor       the Victron device's address (AA:BB:...)
  secret_key   its Instant Readout key, 32 hex (VictronConnect: Product info ->
               Instant readout details -> Show); never sent back to a page
  chemistry    a key of configuration/victron/batteries.json
  low, critical, floor   volts; None takes the chemistry's default

Stdlib only: the reader imports it on the system Python."""
import json
import re

from oasis.common import jsonfile, paths

MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
KEY = re.compile(r"^[0-9a-f]{32}$")
VOLTS = (9.0, 16.0)                     # a 12 V battery's sane range for a threshold


def path():
    return paths.data_dir() / "victron" / "settings.json"


def batteries():
    with open(paths.config("victron", "batteries.json"), encoding="utf-8") as f:
        return json.load(f)


def blank():
    return {"sensor": "", "secret_key": "", "chemistry": batteries()["default"], "low": None, "critical": None,
            "floor": None}


def stored():
    doc = jsonfile.read_json(str(path()), default={})
    out = blank()
    if isinstance(doc, dict):
        out.update({k: doc[k] for k in out if k in doc})
    return out


def effective(doc=None):
    """The settings with the chemistry's defaults filled in: what the reader judges by."""
    doc = doc or stored()
    chem = batteries()["chemistries"].get(doc["chemistry"]) or batteries()["chemistries"][batteries()["default"]]
    out = {k: chem[k] for k in ("name", "empty", "full", "charging", "low", "critical", "floor")}
    out.update({k: doc[k] for k in ("low", "critical", "floor") if doc.get(k) is not None})
    out["chemistry"] = doc["chemistry"]
    return out


def view():
    """What a page may see: everything but the key, which it knows only is set."""
    doc = stored()
    return {"sensor": doc["sensor"], "key_set": bool(doc["secret_key"]), "chemistry": doc["chemistry"],
            "low": doc["low"], "critical": doc["critical"], "floor": doc["floor"],
            "effective": effective(doc), "chemistries": batteries()["chemistries"]}


def _volts(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not VOLTS[0] <= v <= VOLTS[1]:
        raise ValueError("volts")
    return round(float(v), 2)


def save(changes):
    """Store what Setup sends; ValueError naming the field that is wrong. An empty
    key keeps the stored one (as GrayWolf's password)."""
    doc = stored()
    if "sensor" in changes:
        mac = str(changes["sensor"] or "").strip().upper()
        if mac and not MAC.match(mac):
            raise ValueError("sensor")
        doc["sensor"] = mac
    if changes.get("secret_key"):
        key = str(changes["secret_key"]).strip().lower().replace(" ", "")
        if not KEY.match(key):
            raise ValueError("key")
        doc["secret_key"] = key
    if "chemistry" in changes:
        if changes["chemistry"] not in batteries()["chemistries"]:
            raise ValueError("chemistry")
        doc["chemistry"] = changes["chemistry"]
    for k in ("low", "critical", "floor"):
        if k in changes:
            doc[k] = _volts(changes[k])
    eff = effective(doc)
    if not eff["floor"] < eff["critical"] < eff["low"]:
        raise ValueError("order")
    jsonfile.write_json(str(path()), doc)                    # 0600
    return view()


def missing():
    """What Setup still asks for (manifest "ready")."""
    doc = stored()
    return [k for k, ok in (("victron.ready.sensor", doc["sensor"]), ("victron.ready.key", doc["secret_key"])) if not ok]
