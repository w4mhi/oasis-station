"""WEATHER's routes: the watch's settings, the county picker, TEST and ACK.
The alerts themselves come from the traffic bus and /api/traffic?type=alert.
The calls go to their owners: nwr.channel and nwr.test to oasis-nwr through
oasis-state, nwr.ack to the NWR traffic source on the traffic bus. Stdlib only
(no numpy here: this runs in the web server)."""
from flask import Blueprint, jsonify, request

from oasis.plugins.nwr import same, settings
from oasis.server.errors import fail, refused
from oasis.state import client
from oasis.plugins.traffic import SOCKET as TRAFFIC_SOCKET

bp = Blueprint("nwr", __name__)


def _not_running():
    return fail(409, "nwr.not_running")


def _call(name, args, path=None, down=_not_running):
    """(result, None) or (None, the reply that says why not). The traffic bus
    knows no plugin's calls, so nobody providing one there is unknown_call."""
    try:
        return client.call(name, args, path=path), None
    except client.StateUnavailable:
        return None, fail(503, "nwr.bus_down")
    except client.StateRefused as exc:
        if exc.code in ("state.no_provider", "state.unknown_call"):
            return None, down()
        return None, refused(exc, 409)


def _view(values):
    tbl = same.table()
    return {"ok": True, "channel": values["channel"],
            "watch": [same.area(code, tbl) for code in values["watch"]]}


@bp.get("/api/nwr/settings")
def get_settings():
    return jsonify(_view(settings.load()))


@bp.post("/api/nwr/settings")
def post_settings():
    try:
        values = settings.save(request.get_json(silent=True))
    except ValueError as exc:
        return fail(400, "nwr.bad_setting", field=str(exc))
    out = _view(values)
    if "channel" in (request.get_json(silent=True) or {}):
        # Applied at once while the watch runs; otherwise when it next starts.
        out["applied"] = _call("nwr.channel", {"channel": values["channel"]})[1] is None
    return jsonify(out)


# The county list shows this many matches and says how many there are (old oasis:
# "wa" matches 213; showing 25 with no word made 188 look missing).
SHOWN = 25


@bp.get("/api/nwr/counties")
def counties():
    rows = same.search(request.args.get("q", ""), limit=None)
    return jsonify({"ok": True, "counties": rows[:SHOWN], "total": len(rows)})


@bp.post("/api/nwr/test")
def test():
    result, why = _call("nwr.test", {"event": (request.get_json(silent=True) or {}).get("event", "RWT")})
    return why or jsonify({"ok": True, **result})


@bp.post("/api/nwr/ack")
def ack():
    ids = (request.get_json(silent=True) or {}).get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        return fail(400, "nwr.bad_ack")
    result, why = _call("nwr.ack", {"ids": [str(i) for i in ids]}, path=TRAFFIC_SOCKET,
                        down=lambda: fail(409, "nwr.sources_down"))
    return why or jsonify({"ok": True, **result})
