"""TRAFFIC's history: what the recorder kept (data/traffic.db, read-only).
The live part arrives on the traffic bus; this is the window the operator
chose, and one station's records.

  GET /api/traffic?minutes=N       every station heard in the last N minutes
                    [&type=T]       only one type (WEATHER: "alert")
  GET /api/traffic/records?id=ID   one station's records, detection to last
  GET /api/traffic/hazards         the hazard pills' definitions (configuration/traffic/hazards.json)
  GET /api/traffic/alerts          the placed alerts, the cleared hazards and the types (alerts.py)
  POST /api/traffic/alerts         place one: {type, lat, lon, note}
  PATCH /api/traffic/alerts/<id>   its note: {note}
  DELETE /api/traffic/alerts/<id>  remove it
  POST /api/traffic/cleared        a hazard marked cleared: {key, heard_at}
  DELETE /api/traffic/cleared      every cleared hazard back
  POST /api/traffic/tracked        track a callsign or a pattern: {pattern}
  DELETE /api/traffic/tracked      stop tracking it: {pattern}
  PUT  /api/traffic/tracked/announce  announce the tracked stations or not: {on}
"""
import json
import time

from flask import Blueprint, jsonify, request

from oasis.common import paths
from oasis.server.errors import fail
from oasis.plugins.traffic import SOCKET, alerts, recorder
from oasis.state import client

bp = Blueprint("traffic", __name__)
MAX_MINUTES = recorder.RETAIN_H * 60


@bp.get("/api/traffic")
def heard():
    try:
        minutes = min(MAX_MINUTES, max(1, int(request.args.get("minutes", 1440))))
    except ValueError:
        return fail(400, "bad_request")
    conn = recorder.connect_readonly()
    if conn is None:
        return jsonify({"ok": True, "stations": []})
    try:
        kind = request.args.get("type") or None
        return jsonify({"ok": True, "stations": recorder.heard_since(conn, time.time() - minutes * 60, kind)})
    finally:
        conn.close()


@bp.get("/api/traffic/hazards")
def hazards():
    try:
        doc = json.loads(paths.config("traffic", "hazards.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    return jsonify({"ok": True, "hazards": doc.get("hazards") or []})


@bp.get("/api/traffic/records")
def records():
    sid = request.args.get("id", "")
    if not sid or len(sid) > 120:
        return fail(400, "bad_request")
    conn = recorder.connect_readonly()
    if conn is None:
        return jsonify({"ok": True, "records": []})
    try:
        return jsonify({"ok": True, "records": recorder.records(conn, sid)})
    finally:
        conn.close()


def _changed(result):
    """Every screen hears it on the traffic bus; with the bus down, the file holds
    the change and a page reads it when it opens."""
    try:
        client.call(alerts.RELOAD, {}, path=SOCKET, timeout=2.0)
    except (client.StateUnavailable, client.StateRefused):
        pass
    return jsonify({"ok": True, **(result or {})})


def _refused(exc):
    return fail(404 if str(exc) == "traffic.alert_not_found" else 400, str(exc))


@bp.get("/api/traffic/alerts")
def alerts_list():
    return jsonify({"ok": True, **alerts.load(), "types": alerts.types()})


@bp.post("/api/traffic/alerts")
def alerts_place():
    body = request.get_json(silent=True) or {}
    try:
        alert = alerts.place(body.get("type"), body.get("lat"), body.get("lon"), body.get("note", ""))
    except alerts.Refused as exc:
        return _refused(exc)
    return _changed({"alert": alert})


@bp.patch("/api/traffic/alerts/<aid>")
def alerts_note(aid):
    try:
        alert = alerts.note(aid, (request.get_json(silent=True) or {}).get("note", ""))
    except alerts.Refused as exc:
        return _refused(exc)
    return _changed({"alert": alert})


@bp.delete("/api/traffic/alerts/<aid>")
def alerts_remove(aid):
    try:
        alerts.remove(aid)
    except alerts.Refused as exc:
        return _refused(exc)
    return _changed(None)


@bp.post("/api/traffic/cleared")
def cleared_add():
    body = request.get_json(silent=True) or {}
    try:
        alerts.clear(body.get("key"), body.get("heard_at"))
    except alerts.Refused as exc:
        return _refused(exc)
    return _changed(None)


@bp.delete("/api/traffic/cleared")
def cleared_restore():
    alerts.restore()
    return _changed(None)


@bp.post("/api/traffic/tracked")
def tracked_add():
    try:
        tracked = alerts.track((request.get_json(silent=True) or {}).get("pattern"))
    except alerts.Refused as exc:
        return _refused(exc)
    return _changed({"tracked": tracked})


@bp.delete("/api/traffic/tracked")
def tracked_remove():
    return _changed({"tracked": alerts.untrack((request.get_json(silent=True) or {}).get("pattern"))})


@bp.put("/api/traffic/tracked/announce")
def tracked_announce():
    try:
        on = alerts.set_announce((request.get_json(silent=True) or {}).get("on"))
    except alerts.Refused as exc:
        return _refused(exc)
    return _changed({"announce": on})
