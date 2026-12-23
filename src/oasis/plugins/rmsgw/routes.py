"""The RMS gateway's settings in oasis-web (its Setup section). The password
is written, never read back. Stdlib and Flask only."""
import contextlib
import sqlite3

from flask import Blueprint, jsonify, request

from oasis.common import db, paths, station, texts
from oasis.plugins.rmsgw import settings

bp = Blueprint("rmsgw", __name__)


def _station():
    """The station's callsign and grid, shown beside the gateway's own."""
    values = station.defaults()
    try:
        if paths.state_db_path().exists():
            with contextlib.closing(db.connect_readonly()) as conn:
                values = db.station_settings(conn)
    except (sqlite3.Error, OSError, ValueError):
        pass
    return {"callsign": str(values.get("callsign") or "").strip().upper(), "grid": str(values.get("grid") or "").strip()}


def _doc():
    s = settings.load()
    return {"ok": True, "settings": {k: v for k, v in s.items() if k != "password"},
            "password_set": bool(s["password"]), "station": _station()}


@bp.get("/api/rmsgw/settings")
def get_settings():
    return jsonify(_doc())


@bp.put("/api/rmsgw/settings")
def put_settings():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        body = {"": None}                               # refused below as fields it does not know
    if body.get("password") == "":
        body.pop("password")                            # an empty box keeps the password
    try:
        settings.save(body)
    except settings.Invalid as e:
        return jsonify({"ok": False, "code": "rmsgw.bad_setting", "field": e.field,
                        "error": texts.render("error.rmsgw.bad_setting", detail=texts.render(e.key))}), 400
    return jsonify(_doc())
