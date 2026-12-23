"""/api/status: the masthead's picture of the station, for a one-off read.

The pages do not poll it any more: oasis-state's sampler builds the same
snapshot (common/status.py) and publishes it as system.status.
"""
from flask import Blueprint, jsonify

from oasis.common import db, paths, status as station_status

bp = Blueprint("status", __name__)


def _installed():
    if not paths.data_dir().is_dir():
        return set()
    conn = db.connect()
    try:
        return set(db.installed_components(conn))
    finally:
        conn.close()


@bp.get("/api/status")
def status():
    return jsonify({"ok": True, **station_status.snapshot(_installed())})
