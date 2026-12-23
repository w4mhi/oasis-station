"""The safety service's operator actions, through oasis-state to oasis-safety.

  POST /api/safety/cancel        CANCEL a countdown: it holds for 10 s, then
                                 warns again while the hazard is still there
  POST /api/safety/battery-clock the battery clock back to 0, or {"since": epoch s}
                                 to when this battery came on (the station PIN):
                                 System Health's easter egg

Any operator may cancel until ATTENDED log in exists (decided 2026-10-02);
then it becomes a logged-in operator's only. What safety is doing is not
asked here: the page subscribes to safety.status on oasis-state's events.
"""
from flask import Blueprint, jsonify, request

from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("safety", __name__)


@bp.post("/api/safety/cancel")
def cancel():
    try:
        return jsonify({"ok": True, "result": client.call("safety.cancel", {})})
    except client.StateUnavailable:
        return fail(503, "state.unavailable")
    except client.StateRefused as exc:
        return refused(exc, 409)


@bp.post("/api/safety/battery-clock")
def battery_clock():
    since = (request.get_json(silent=True) or {}).get("since")
    try:
        return jsonify({"ok": True, "result": client.call("safety.battery_clock", {} if since is None else {"since": since})})
    except client.StateUnavailable:
        return fail(503, "state.unavailable")
    except client.StateRefused as exc:
        return refused(exc, 409)
