"""The kiosk plugin's routes in oasis-web: the layout the operator chose.

  GET /api/kiosk/layout   {auto, flags}
  PUT /api/kiosk/layout   {auto: true} or {auto: false, flags: "10111"} (master)
  GET /api/kiosk/screen   {present, open}: a second screen plugged; the dashboard on it
  POST /api/kiosk/screen  {open: bool}: the user unit oasis-screen2 (screen2.py)
"""
import os
import subprocess
import sys

from flask import Blueprint, jsonify, request

from oasis.common import paths
from oasis.plugins.kiosk import layout, screen2
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("kiosk", __name__)


def _path():
    return paths.data_dir() / "kiosk" / layout.FILE


@bp.get("/api/kiosk/layout")
def layout_get():
    return jsonify({"ok": True, **layout.load(_path())})


@bp.put("/api/kiosk/layout")
def layout_put():
    try:
        saved = layout.save(request.get_json(silent=True), _path())
    except ValueError:
        return fail(400, "kiosk.bad_layout")
    client.publish("kiosk.layout", saved)              # retained: an open kiosk lays its board again
    return jsonify({"ok": True, **saved})


def _user_env():
    """systemctl --user from a system service: the desktop user's manager, by its socket."""
    run = f"/run/user/{os.getuid()}"
    return {**os.environ, "XDG_RUNTIME_DIR": run, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus"}


def _run(*cmd):
    return subprocess.run(list(cmd), env=_user_env(), capture_output=True, text=True, timeout=15)


def _open():
    return _run("systemctl", "--user", "is-active", "--quiet", screen2.UNIT).returncode == 0


@bp.get("/api/kiosk/screen")
def screen_get():
    return jsonify({"ok": True, "present": len(screen2.connected()) >= 2, "open": _open()})


@bp.post("/api/kiosk/screen")
def screen_post():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("open"), bool):
        return fail(400, "kiosk.bad_screen")
    if not body["open"]:
        _run("systemctl", "--user", "stop", screen2.UNIT)
        return jsonify({"ok": True, "open": False})
    if _open():
        return jsonify({"ok": True, "open": True})
    if len(screen2.connected()) < 2:
        return fail(409, "kiosk.no_screen")
    started = _run("systemd-run", "--user", f"--unit={screen2.UNIT}", "--collect",
                   sys.executable, "-m", "oasis.plugins.kiosk.screen2")
    if started.returncode != 0:
        return fail(500, "kiosk.screen_failed")
    return jsonify({"ok": True, "open": True})
