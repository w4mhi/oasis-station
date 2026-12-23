"""MY RADIOS: the radios kept with SAVE after a TEST that answered, one per
Hamlib model, in data/cat/radios.json, so RADIO SETUP can CONNECT one on any port
instead of setting it up again. Saving a model again overwrites its entry.
Stdlib only."""
import os
import re
import threading
import time

from oasis.common import jsonfile

FILENAME = "radios.json"
MAX = 100
NAME_MAX = 60
BAUDS = {1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200}
SERIAL = re.compile(r"[78][NEO][12]")
CIV = re.compile(r"(0x[0-9A-Fa-f]{2})?")
PTTS = {"cat", "rts", "dtr", "vox"}
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_lock = threading.Lock()


def path(data_dir):
    return os.path.join(data_dir, "cat", FILENAME)


def clean(entry):
    """One radio as stored, or None when it is not one."""
    if not isinstance(entry, dict):
        return None
    rig, baud = entry.get("rig"), entry.get("baud")
    if not isinstance(rig, int) or isinstance(rig, bool) or not 0 < rig <= 99999 or baud not in BAUDS:
        return None
    serial, civ, ptt = entry.get("serial"), entry.get("civ") or "", entry.get("ptt")
    if not isinstance(serial, str) or not SERIAL.fullmatch(serial) or entry.get("handshake") not in ("none", "hardware") \
            or not isinstance(civ, str) or not CIV.fullmatch(civ) or ptt not in PTTS:
        return None
    name = CONTROL.sub("", str(entry.get("name") or "")).strip()[:NAME_MAX] or f"Hamlib {rig}"
    saved = entry.get("saved_at")
    return {"rig": rig, "name": name, "baud": baud, "serial": serial, "handshake": entry["handshake"], "civ": civ,
            "ptt": ptt, "saved_at": saved if isinstance(saved, int) and not isinstance(saved, bool) else 0}


def load(data_dir):
    doc = jsonfile.read_json(path(data_dir), default={}) if data_dir else {}
    items = doc.get("radios") if isinstance(doc, dict) else None
    return [r for r in (clean(e) for e in (items or [])) if r]


def _write(data_dir, radios):
    os.makedirs(os.path.dirname(path(data_dir)), exist_ok=True)
    jsonfile.write_json(path(data_dir), {"radios": radios[:MAX]})


def remember(data_dir, entry, now=time.time):
    """Keep a radio as just saved (its model's entry replaced, newest first); ValueError when it is not one."""
    radio = clean(dict(entry or {}, saved_at=int(now())))
    if radio is None:
        raise ValueError("not a radio")
    with _lock:
        _write(data_dir, [radio] + [r for r in load(data_dir) if r["rig"] != radio["rig"]])
    return radio


def forget(data_dir, rig):
    with _lock:
        kept = [r for r in load(data_dir) if r["rig"] != rig]
        _write(data_dir, kept)
    return kept
