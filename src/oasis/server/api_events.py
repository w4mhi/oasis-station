"""The station's event history, read from state.db for the SYSLOG panel.

oasis-state writes the event table; oasis-web only reads it (one writer, many
readers). Live events come from oasis-state's stream; this is what happened
before the page was opened.
"""
import json

from flask import Blueprint, jsonify, request

from oasis.server.api_station import _no_data, _open

bp = Blueprint("events", __name__)
LIMIT_MAX = 500


@bp.get("/api/events")
def history():
    try:
        limit = max(1, min(LIMIT_MAX, int(request.args.get("limit", 200))))
    except ValueError:
        limit = 200
    family = request.args.get("family", "")
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        sql = "SELECT id, at, topic, source, level, data FROM event"
        params = []
        if family:
            sql += " WHERE topic LIKE ?"
            params.append(family + ".%")
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        rows = [{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "level": r[4], "logged": True,
                 "data": json.loads(r[5])}
                for r in conn.execute(sql, params)]
    finally:
        conn.close()
    return jsonify({"ok": True, "events": rows})
