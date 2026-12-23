"""The pairing page's API: one route per call, each forwarded to oasis-state,
which forwards it to oasis-detect (the owner of Bluetooth). Every call only
starts or answers something and returns at once; what happens next arrives on
the page's event stream (bluetooth.scan, bluetooth.pairing, bluetooth.bonds).
"""
from flask import Blueprint, jsonify, request

from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("bluetooth", __name__)
ACTIONS = {"scan", "pair", "answer", "cancel", "remove", "connect", "disconnect", "refresh"}


@bp.post("/api/bluetooth/<action>")
def act(action):
    if action not in ACTIONS:
        return fail(404, "not_found")
    args = request.get_json(silent=True) or {}
    if not isinstance(args, dict):
        args = {}
    try:
        result = client.call(f"bluetooth.{action}", args)
    except client.StateUnavailable:
        return fail(503, "state.unavailable")
    except client.StateRefused as exc:
        return refused(exc, 503 if exc.code in ("state.no_provider", "state.no_answer") else 409)
    return jsonify({"ok": True, "result": result})
