"""oasis-web's half of CAT: it relays the console's controls to oasis-cat on
loopback (the daemon takes a change from nowhere else) and holds no radio
logic. The CSRF header is checked for every /api/ change by the app itself
(server/app.py); these routes answer only while the plugin is installed."""
import json
import os
import urllib.error
import urllib.request

import sqlite3

from flask import Blueprint, jsonify, request

from oasis.common import db, hardware, paths, userfiles
from oasis.plugins.cat import caps, daemon, memories, models, myradios, names, probe, rig
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("cat", __name__)

TIMEOUT = 4
# Holds are OASIS's own processes' (the Winlink chain's units, oasis-satellites), on loopback:
# never relayed from a browser, which could otherwise free a radio another service holds.
OWN_OPS = {"winlink", "satellites", "sat_tune", "sat_mode", "card_gain"}   # card_gain: /api/cat/gain, master


def radios():
    """[{device, slot, port, kind, label, rig, name, ...}] of every radio
    connected to CAT, by slot: each has its own oasis-cat on 8094 + slot."""
    try:
        if not paths.state_db_path().exists():
            return []
        conn = db.connect_readonly()
        rows = conn.execute("SELECT s.device_id, s.slot, d.kind, d.label, d.params FROM assignment_service s"
                            " JOIN device d ON d.id = s.device_id WHERE s.service LIKE 'cat@%' ORDER BY s.slot").fetchall()
    except (sqlite3.Error, OSError, ValueError):
        return []
    out = []
    for device, slot, kind, label, params in rows:
        # What the radio does is Hamlib's word plus OASIS's add-ons: RADIO dims what it lacks.
        values = json.loads(params or "{}")
        known = models.profile({"kind": kind, "params": values})
        gain = hardware.kinds().get(kind, {}).get("params", {}).get("rx_gain")
        out.append({"device": device, "slot": slot, "port": daemon.port(slot or 0), "kind": kind, "label": label,
                    "hamlib": known["rig"] if known else None, **(known or {}),
                    # RX GAIN: a radio interface's own sound card (a DigiRig's), its steps and their dB.
                    **({"rx_gain": values.get("rx_gain", gain["default"]), "rx_gain_max": gain["max"],
                        "rx_gain_db": gain.get("db")} if gain and gain.get("live") else {})})
    return out


def _slot(device):
    """The slot of the radio asked for (by its device id), else the first radio's."""
    found = radios()
    pick = next((r for r in found if r["device"] == device), None) if device else None
    pick = pick or (found[0] if found else None)
    return pick["slot"] if pick else 0


def _daemon(path, payload=None, slot=0):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{daemon.port(slot)}" + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read() or b"{}"), r.status
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read() or b"{}"), exc.code
        except ValueError:
            return {"ok": False}, exc.code
    except (urllib.error.URLError, OSError, ValueError):
        return None, 503


@bp.get("/api/cat/radios")
def list_radios():
    return jsonify({"ok": True, "radios": radios()}), 200


@bp.get("/api/cat/status")
def status():
    """A radio's oasis-cat /status (?device=, else the first radio's); a daemon
    that is not answering is an answer (running false)."""
    body, code = _daemon("/status", slot=_slot(request.args.get("device")))
    if body is None:
        return jsonify({"ok": True, "running": False, "answering": None, "radio": {}}), 200
    return jsonify({"ok": True, "running": True, **body}), 200


@bp.post("/api/cat/control")
def control():
    payload = request.get_json(silent=True) or {}
    if str(payload.get("op") or "") in OWN_OPS:
        return fail(403, "cat.refused", detail="held by OASIS")
    body, code = _daemon("/control", payload, _slot(str(payload.get("device") or "")))
    if body is None:
        return fail(503, "cat.daemon_down")
    if code != 200:
        return fail(code, "cat.refused", detail=body.get("error") or f"HTTP {code}")
    return jsonify(body), 200


@bp.get("/api/cat/memories")
def get_memories():
    return jsonify({"ok": True, "memories": memories.load(str(paths.data_dir()))}), 200


@bp.put("/api/cat/memories")
def put_memories():
    body = request.get_json(silent=True) or {}
    try:
        kept, dropped = memories.save(str(paths.data_dir()), body.get("memories"))
    except ValueError:
        return fail(400, "bad_request")
    return jsonify({"ok": True, "memories": kept, "dropped": dropped}), 200


@bp.post("/api/cat/memory-file")
def memory_file():
    """RADIO's SAVE: its memories as a CHIRP plan, in RADIO's own folder (radios); the
    shared plans in chirp/ are only read (SIGINT saves in its own, radio-memory)."""
    payload = request.get_json(silent=True) or {}
    content = payload.get("content")
    if not isinstance(content, str) or len(content) > 1_000_000:
        return fail(400, "bad_request")
    try:
        saved = userfiles.save_file("radios", payload.get("filename"), content)
    except userfiles.Refused as exc:
        return fail(400, exc.code, **exc.values)
    return jsonify({"ok": True, "saved": saved}), 200


# -- RADIO SETUP --------------------------------------------------------------------

@bp.get("/api/cat/rigs")
def rigs():
    """Every radio this station's Hamlib knows (rigctl -l)."""
    return jsonify({"ok": True, "rigs": caps.rig_list()}), 200


@bp.get("/api/cat/caps")
def rig_caps():
    """One model's capabilities and serial defaults (rigctl -m N -u / -L)."""
    try:
        found = caps.caps(int(request.args.get("rig", "")))
    except ValueError:
        found = None
    if found is None:
        return fail(404, "cat.no_rig")
    return jsonify({"ok": True, "caps": found}), 200


def _cat_devices():
    """The detected devices with a CAT port (oasis-state's list), each with its settings;
    present: its CAT port's name is there now."""
    rows = client.call("devices", {})
    out = []
    for row in rows:
        kind = hardware.kinds().get(row["kind"], {})
        if not any(p["id"] == "cat" for p in kind.get("ports", [])):
            continue
        dev = {"kind": row["kind"], "params": row.get("params") or {}, "identity": row.get("identity")}
        out.append({"device": row["id"], "kind": row["kind"], "label": row.get("label"),
                    "identity": row.get("identity"), "present": os.path.exists(names.cat_tty(dev)),
                    "connected": "cat" in ((row.get("assignments") or {}).get("cat") or []),
                    "kiss": dev["params"].get("tnc", "none") != "none",      # a KISS radio's cable: CAT stays off it
                    "settings": models.settings(dev), "tty": names.cat_tty(dev)})
    return out


@bp.get("/api/cat/ports")
def ports():
    """RADIO SETUP's PORT list."""
    try:
        return jsonify({"ok": True, "ports": _cat_devices()}), 200
    except client.StateUnavailable:
        return fail(503, "state.unavailable")
    except client.StateRefused:
        return fail(409, "state.unavailable")


def _proposed(body):
    """The settings on screen, checked as cat-configure will check them; None when unsound."""
    s = body.get("settings")
    if not isinstance(s, dict):
        return None
    rig_n, baud = s.get("rig"), s.get("baud")
    ok = (isinstance(rig_n, int) and not isinstance(rig_n, bool) and 0 < rig_n <= 99999 and baud in models.BAUDS
          and s.get("serial") in models.SERIALS and s.get("handshake") in models.HANDSHAKES
          and s.get("ptt") in models.PTT and isinstance(s.get("civ", ""), str)
          and (not s.get("civ") or (len(s["civ"]) == 4 and s["civ"].startswith("0x"))))
    if not ok or (s.get("ptt") == "rts" and s.get("handshake") == "hardware"):
        return None
    return {k: s.get(k, "") for k in models.SETTINGS}


@bp.post("/api/cat/test")
def test():
    """TEST with the settings on screen: through the radio's rigctld when its CAT port is
    connected (waiting while CAT starts), else rigctl on the free port itself."""
    body = request.get_json(silent=True) or {}
    s = _proposed(body)
    if s is None:
        return fail(400, "bad_request")
    try:
        found = next((d for d in _cat_devices() if d["device"] == body.get("device")), None)
    except (client.StateUnavailable, client.StateRefused):
        return fail(503, "state.unavailable")
    if found is None:
        return fail(404, "cat.no_port")
    if found["kiss"]:                           # CAT commands would go to a radio that takes packets here
        return fail(409, "cat.port_kiss")
    running = next((r for r in radios() if r["device"] == found["device"]), None)
    if running is not None:                     # connected: CAT owns the port, TEST goes through it
        if found["settings"] != s:
            return fail(409, "cat.test_running")
        return jsonify({"ok": True, "result": probe.through_cat(rig.Rig("127.0.0.1", rig.port(running["slot"])))}), 200
    if not found["present"]:
        return fail(409, "cat.port_absent")
    return jsonify({"ok": True, "result": probe.on_port(s["rig"], found["tty"], s)}), 200


@bp.get("/api/cat/myradios")
def my_radios():
    """MY RADIOS: the radios set up before, newest first."""
    return jsonify({"ok": True, "radios": myradios.load(str(paths.data_dir()))}), 200


@bp.post("/api/cat/myradios")
def remember_radio():
    """SAVE in RADIO SETUP (after a TEST that answered): its model's entry replaced."""
    try:
        kept = myradios.remember(str(paths.data_dir()), (request.get_json(silent=True) or {}).get("radio"))
    except ValueError:
        return fail(400, "bad_request")
    return jsonify({"ok": True, "radio": kept}), 200


@bp.delete("/api/cat/myradios/<int:rig_n>")
def forget_radio(rig_n):
    return jsonify({"ok": True, "radios": myradios.forget(str(paths.data_dir()), rig_n)}), 200


@bp.post("/api/cat/gain")
def gain():
    """RX GAIN from RADIO: the radio interface's sound card set at once (oasis-cat), and kept
    as the device's rx_gain, a live setting: nothing restarts for it."""
    body = request.get_json(silent=True) or {}
    value, found = body.get("value"), next((r for r in radios() if r["device"] == body.get("device")), None)
    if found is None or "rx_gain" not in found:
        return fail(404, "cat.no_port")
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= found["rx_gain_max"]:
        return fail(400, "bad_request")
    try:
        client.call("set_params", {"device": found["device"], "params": {"rx_gain": value}})
    except client.StateUnavailable:
        return fail(503, "state.unavailable")
    except client.StateRefused as exc:
        return fail(409, exc.code, **exc.values)
    answer, code = _daemon("/control", {"op": "card_gain", "value": value}, found["slot"])
    return jsonify({"ok": True, "rx_gain": value, "live": answer is not None and code == 200}), 200
