"""RENAME (STATION): the RTL-SDRs on the bus by USB socket, and a new serial
written into one. While it is written, the services the dongle feeds are held
stopped by the reconciler (oasis-state's device.hold), and start again by
themselves after: until the replug the dongle still answers with its old
serial (the maintainer, 2026-10-17, A of two: seconds of ADS-B, not minutes,
and nothing to remember to start). Stdlib only (this runs in the web server)."""
import time

from flask import Blueprint, jsonify, request

from oasis.plugins.rtl_sdr import rename
from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("rtl_sdr", __name__)

HOLD_WAIT_S = 20             # the services' units down before the write, or it is not tried
HOLD_POLL_S = 0.5


def _call(name, args):
    """(result, None) or (None, the reply that says why not)."""
    try:
        return client.call(name, args), None
    except client.StateUnavailable:
        return None, fail(503, "state.unavailable")
    except client.StateRefused as exc:
        return None, refused(exc, 409)


def _device(old):
    """The device answering as old, or None (a duplicate is no device)."""
    rows, why = _call("devices", {})
    if why:
        return None, why
    return next((r["id"] for r in rows if r.get("kind") == "rtl-sdr" and r.get("identity") == old), None), None


def _hold(device, sleep=time.sleep, clock=time.monotonic):
    """Hold the device's services stopped; (services, None) once they are down, else (None, reply)."""
    end = clock() + HOLD_WAIT_S
    while True:
        out, why = _call("device.hold", {"device": device, "on": True})
        if why:
            return None, why
        if out.get("down"):
            return out.get("services") or [], None
        if clock() >= end:
            _call("device.hold", {"device": device, "on": False})
            return None, fail(409, "rtl_sdr.rename.not_stopped")
        sleep(HOLD_POLL_S)


@bp.get("/api/rtl_sdr/ports")
def ports():
    return jsonify({"ok": True, "ports": rename.rtl_ports()})


@bp.post("/api/rtl_sdr/rename")
def rename_dongle():
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    port, serial = body.get("port"), body.get("serial")
    if not isinstance(port, str) or not rename.PORT.fullmatch(port):
        return fail(400, "rtl_sdr.rename.bad_port")
    if not isinstance(serial, str) or not rename.SERIAL.fullmatch(serial):
        return fail(400, "rtl_sdr.rename.bad_serial")
    here = next((p for p in rename.rtl_ports() if p["port"] == port), None)
    if here is None:
        return fail(409, "rtl_sdr.rename.not_rtl")
    device, why = (None, None) if here["twins"] else _device(here["serial"])
    if why:
        return why
    held = []
    if device:
        held, why = _hold(device)
        if why:
            return why
    try:
        ok, out = rename.run_helper(port, serial)
    finally:
        if device:
            _call("device.hold", {"device": device, "on": False})       # they start again by themselves
    if not ok:
        return fail(409, out, serial=serial)
    if device:
        _, why = _call("rename_pending", {"kind": "rtl-sdr", "from": out["old"], "to": out["new"]})
        if why:
            return why
    return jsonify({"ok": True, **out, "carried": bool(device), "held": held})
