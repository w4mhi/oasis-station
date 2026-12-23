"""The net log: GET the whole document, POST it back (whole-document writes)."""
from flask import Blueprint, jsonify, request

from oasis.common import db, net_log
from oasis.server.api_station import _no_data, _open
from oasis.server.errors import fail

bp = Blueprint("netlog", __name__)


def _shape(doc):
    return jsonify({"ok": True, "rows": doc["rows"], "seq": doc["seq"], "header": doc["header"]})


@bp.get("/api/net-log")
def get_net_log():
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        return _shape(net_log.normalise(db.net_log(conn)))
    finally:
        conn.close()


@bp.post("/api/net-log")
def post_net_log():
    """Store the whole log and answer with what was stored: the store normalises,
    so the caller redraws from the truth rather than from what it sent."""
    doc = request.get_json(silent=True)
    if not isinstance(doc, dict):
        return fail(400, "netlog.expected_document")
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        stored = net_log.normalise(doc)
        db.set_net_log(conn, stored)
    finally:
        conn.close()
    return _shape(stored)
