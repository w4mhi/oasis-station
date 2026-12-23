"""APRS's routes: the GrayWolf login (APRS Setup) and a placed alert's
broadcast (the traffic map), broadcast.py.

  GET  /api/aprs/graywolf              {username, password_set}
  PUT  /api/aprs/graywolf              store the login: {username, password}
  POST /api/aprs/graywolf/test         {status}: ok, rejected, unreachable, unconfigured
  GET  /api/aprs/broadcasts            {status, broadcasts: {alert id: {path, name, on_air}}}, read only
  PUT  /api/aprs/broadcasts/<id>       the operator's choice: {path: "" | is_only | rf | both}
  POST /api/aprs/broadcasts/reconcile  after an alert is removed or its note changed
"""
from flask import Blueprint, jsonify, request

from oasis.plugins.aprs import broadcast
from oasis.server import access
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("aprs", __name__)


@bp.get("/api/aprs/graywolf")
def graywolf_get():
    who = broadcast.login()
    return jsonify({"ok": True, "username": who["username"], "password_set": bool(who["password"])})


@bp.put("/api/aprs/graywolf")
def graywolf_put():
    body = request.get_json(silent=True) or {}
    try:
        broadcast.save_login(body.get("username", ""), body.get("password", ""))
    except ValueError:
        return fail(400, "aprs.bad_login")
    return jsonify({"ok": True})


@bp.post("/api/aprs/graywolf/test")
def graywolf_test():
    return jsonify({"ok": True, "status": broadcast.status()})


@bp.get("/api/aprs/broadcasts")
def broadcasts():
    """Read by every map: only reads. Bringing GrayWolf to the alerts is the
    POST below, which the map sends after a change (a GET that changed the air
    could be triggered by any screen on the LAN: the 2026-10-22 review)."""
    return jsonify({"ok": True, "status": broadcast.status(), "broadcasts": broadcast.view()})


PATH_WORDS = {"is_only": "APRS-IS", "rf": "RF", "both": "RF + APRS-IS"}


def _logged(before, after):
    """An alert's object put on the air, moved, or taken off: one event each,
    with who pressed (station access, step 5). GrayWolf's own re-sends every
    30 minutes are its own."""
    by = access.who()
    for aid in sorted(set(before) | set(after)):
        was, now = before.get(aid) or {}, after.get(aid) or {}
        name = now.get("name") or was.get("name") or "?"
        if now.get("on_air") and (not was.get("on_air") or was.get("path") != now.get("path")):
            client.publish_once("oasis-web", "aprs.object", {"name": name, "path": PATH_WORDS.get(now["path"], now["path"]),
                                                            "by": by, "syslog": "aprs.syslog.object_on"})
        elif was.get("on_air") and not now.get("on_air"):
            client.publish_once("oasis-web", "aprs.object", {"name": name, "by": by, "syslog": "aprs.syslog.object_off"})


@bp.put("/api/aprs/broadcasts/<aid>")
def broadcasts_choose(aid):
    before = broadcast.view()
    try:
        broadcast.choose(aid, (request.get_json(silent=True) or {}).get("path", ""))
    except ValueError:
        return fail(400, "aprs.bad_path")
    except LookupError:
        return fail(404, "traffic.alert_not_found")
    after = broadcast.reconcile()
    _logged(before, after)
    return jsonify({"ok": True, "broadcasts": after})


@bp.post("/api/aprs/broadcasts/reconcile")
def broadcasts_reconcile():
    before = broadcast.view()
    after = broadcast.reconcile()
    _logged(before, after)
    return jsonify({"ok": True, "broadcasts": after})
