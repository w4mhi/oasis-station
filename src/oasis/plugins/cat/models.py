"""A CAT radio as the cat plugin runs it: the device's CAT settings (params:
rig = Hamlib's model number, baud, serial, handshake, civ, ptt), what Hamlib
says the model does (caps.py), and the optional add-ons in
configuration/cat/cat.json for radios with OASIS code of their own. Any radio
Hamlib knows runs; nothing here refuses a model for being new to OASIS."""
import functools
import json

from oasis.common import hardware, jsonfile, paths

from oasis.plugins.cat import caps as capsmod

READS = {"freq", "mode", "data", "filter", "width", "squelch_open", "s", "po", "swr", "alc",
         "sql", "af", "rf", "rfpower", "duplex", "offset", "tone", "tsql", "supply", "gps", "ptt"}
SETS = {"freq", "mode", "data", "filter", "sql", "af", "rf", "rfpower", "duplex", "offset", "tone", "tsql"}
MODES = set(capsmod.MODES)
PTT = {"cat", "rts", "dtr", "vox"}
BAUDS = {1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200}    # cat-configure takes these
SERIALS = {"8N1", "8N2", "7E1", "7E2", "7O1", "7O2", "8E1", "8O1"}
HANDSHAKES = {"none", "hardware"}
EXTRA_KEYS = {"civ", "civ_reads", "civ_sets", "winlink_hold", "scope", "watts"}
SETTINGS = ("rig", "baud", "serial", "handshake", "civ", "ptt")    # the device params the cat setup owns


def path():
    return paths.config("cat", "cat.json")


@functools.cache
def catalogue():
    return jsonfile.read_json(path(), default={}) or {}


def extras(rig):
    """The add-ons for a Hamlib model ({} for most radios)."""
    return (catalogue().get("extras") or {}).get(str(rig)) or {}


def check(doc):
    """Every problem with a cat.json document; [] when sound."""
    problems = []
    for rig, x in (doc.get("extras") or {}).items():
        where = f"cat extras {rig}"
        if not rig.isdigit() or not isinstance(x, dict) or set(x) - EXTRA_KEYS:
            problems.append(f"{where}: keyed by a Hamlib number, only {sorted(EXTRA_KEYS)}")
            continue
        if bool(x.get("civ_reads")) != bool(x.get("civ")) or (x.get("civ") and not _civ(x["civ"])):
            problems.append(f"{where}: civ_reads need the radio's CI-V address, as \"0xA4\"")
        if set(x.get("civ_reads", [])) - READS or set(x.get("civ_sets", [])) - SETS:
            problems.append(f"{where}: civ_reads from {sorted(READS)}, civ_sets from {sorted(SETS)}")
        if any(not isinstance(x.get(k, False), bool) for k in ("winlink_hold", "scope")):
            problems.append(f"{where}: winlink_hold and scope are true or false")
        if (x.get("winlink_hold") or x.get("scope")) and not x.get("civ_reads"):
            problems.append(f"{where}: winlink_hold and scope are CI-V code: they need civ_reads")
        bands = x.get("watts", [])
        if not isinstance(bands, list) or not all(isinstance(b, list) and len(b) == 3 and all(_num(v) for v in b)
                                                  and 0 < b[0] < b[1] and b[2] > 0 for b in bands):
            problems.append(f"{where}: watts is [[low MHz, high MHz, W], ...]")
    for kid, kind in hardware.kinds().items():
        if any(p["id"] == "cat" for p in kind.get("ports", [])) and set(SETTINGS) - set(kind.get("params", {})):
            problems.append(f"kind {kid}: a kind with a cat port has the CAT settings {list(SETTINGS)}")
    return problems


def _civ(text):
    return isinstance(text, str) and len(text) == 4 and text.startswith("0x") and 0 < int(text, 16) < 0xE0


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def settings(device):
    """The device's CAT settings ({kind, params}): its params over its kind's defaults."""
    schema = hardware.kinds().get(device.get("kind"), {}).get("params", {})
    values = {k: schema[k].get("default") for k in SETTINGS if k in schema}
    values.update({k: v for k, v in (device.get("params") or {}).items() if k in values})
    return values


def rig_of(device):
    """The device's Hamlib model, or None (no CAT chosen)."""
    rig = settings(device).get("rig")
    return rig if isinstance(rig, int) and not isinstance(rig, bool) and rig > 0 else None


def profile(device, caps=capsmod.caps):
    """What RADIO needs about the device's radio, or None (no CAT)."""
    rig = rig_of(device)
    return None if rig is None else describe(rig, settings(device), caps)


def describe(rig, s, caps=capsmod.caps):
    """A radio from its Hamlib model and CAT settings: Hamlib's capabilities
    joined with the add-ons; the CI-V words count only when OASIS runs its own
    CI-V for the model (oasis-cat calls this with cat-configure's settings)."""
    x, c = extras(rig), caps(rig) or {}
    civ = s.get("civ") or x.get("civ") or c.get("civ") or ""
    own_civ = bool(x.get("civ_reads")) and bool(civ)
    return {"rig": rig, "name": c.get("name") or f"Hamlib {rig}", "status": c.get("status", ""),
            "known": bool(c), "baud": s.get("baud"), "serial": s.get("serial"), "handshake": s.get("handshake"),
            "civ": civ, "ptt": s.get("ptt"), "modes": c.get("modes", []),
            "reads": sorted(set(c.get("reads", [])) | (set(x.get("civ_reads", [])) if own_civ else set())),
            "sets": sorted(set(c.get("sets", [])) | (set(x.get("civ_sets", [])) if own_civ else set())),
            "extras": [e for e, on in (("civ", own_civ), ("winlink_hold", own_civ and x.get("winlink_hold")),
                                        ("scope", own_civ and x.get("scope"))) if on],
            "watts": x.get("watts", [])}


def args(device):
    """cat-configure's radio arguments for the device feeding CAT (the reconciler
    asks through the manifest's services.cat.args)."""
    rig = rig_of(device)
    if rig is None:
        return []
    s = settings(device)
    own_civ = "civ" in describe(rig, s)["extras"]          # the sharer keys RTS/DTR itself
    line_by = "rigctld" if s.get("ptt") in ("rts", "dtr") and not own_civ else ""
    by = "socket" if hardware.kinds().get(device.get("kind"), {}).get("identity") == "usb.port" else "serial"
    return ["--cat", json.dumps({"rig": rig, "baud": s.get("baud"), "serial": s.get("serial"),
                                 "handshake": s.get("handshake"), "civ": s.get("civ") or "",
                                 "ptt": s.get("ptt"), "line_by": line_by, "by": by})]
