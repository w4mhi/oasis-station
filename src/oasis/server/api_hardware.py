"""STATION's API: the catalogue it draws, and the three changes the operator
makes there, each forwarded to oasis-state (the only writer of assignments).
What the station has and what runs arrive on the event stream instead
(hardware.devices, hardware.services), so nothing here is polled.

  GET  /api/hardware             the catalogue: kinds by family, their ports
                                 and routes, the services in order
  POST /api/hardware/connect     {device, port, service}: connect = run
  POST /api/hardware/drop        {device, port}
  POST /api/hardware/intent      {service, running}: START / STOP, kept
                                 across a reboot
  POST /api/hardware/params      {device, params}: a device's settings (gain,
                                 ppm); what it feeds restarts with them
"""
from flask import Blueprint, jsonify, request

from oasis.common import hardware
from oasis.server import access
from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("hardware", __name__)


@bp.get("/api/hardware")
def catalogue():
    doc = hardware.catalogue()
    kinds = {name: {k: v for k, v in spec.items() if k not in ("detect", "_comment")}
             for name, spec in doc["kinds"].items()}
    return jsonify({"ok": True, "families": list(doc["families"]), "kinds": kinds,
                    "services": list(doc["services"])})


def _args(*names):
    args = request.get_json(silent=True) or {}
    if not isinstance(args, dict) or any(n not in args for n in names):
        return None
    return args


def _call(name, args):
    try:
        return jsonify({"ok": True, "result": client.call(name, args)})
    except client.StateUnavailable:
        return fail(503, "state.unavailable")
    except client.StateRefused as exc:
        return refused(exc, 409)


def _route(device_id, port, service):
    """The route connecting the service to that port means (hardware.route_for):
    the gateway joins Pat when the port carries Pat already. None when the
    port offers no route for it."""
    try:
        rows = client.call("devices", {})
    except (client.StateUnavailable, client.StateRefused):
        return None
    row = next((r for r in rows if r["id"] == device_id), None)
    if row is None:
        return None
    return hardware.route_for(row["kind"], port, (row.get("assignments") or {}).get(port), service)


@bp.post("/api/hardware/connect")
def connect():
    args = _args("device", "port", "service")
    if args is None:
        return fail(400, "bad_request")
    route = _route(args["device"], args["port"], args["service"])
    if route is None:
        return fail(409, "hardware.no_such_route", name=args["device"], port=args["port"], route=args["service"])
    return _call("assign", {"device": args["device"], "port": args["port"], "route": route})


@bp.post("/api/hardware/drop")
def drop():
    args = _args("device", "port")
    if args is None:
        return fail(400, "bad_request")
    return _call("unassign", {"device": args["device"], "port": args["port"]})


@bp.post("/api/hardware/params")
def params():
    args = _args("device", "params")
    if args is None or not isinstance(args["params"], dict) or not args["params"]:
        return fail(400, "bad_request")
    return _call("set_params", {"device": args["device"], "params": args["params"]})


@bp.post("/api/hardware/intent")
def intent():
    args = _args("service", "running")
    if args is None or not isinstance(args["running"], bool):
        return fail(400, "bad_request")
    return _call("set_intent", {"service": args["service"], "running": args["running"], "by": access.who()})
