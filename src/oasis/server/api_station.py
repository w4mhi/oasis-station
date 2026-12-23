"""Station settings API: the station template and the station's values."""
import getpass

from flask import Blueprint, jsonify, request

from oasis.common import db, features, jobs, paths, station
from oasis.server.errors import fail, refused

bp = Blueprint("station", __name__)


def _open():
    """state.db, or None when this station has no data directory yet.

    The server never creates data/: install does. A missing one means oasis was
    not installed, and saying so beats quietly starting an empty station.
    """
    if not paths.data_dir().is_dir():
        return None
    return db.connect()


def _no_data():
    return fail(503, "no_data", path=paths.data_dir())


@bp.get("/api/station")
def get_station():
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        return jsonify({"ok": True, "fields": station.described(),
                        "values": db.station_settings(conn)})
    finally:
        conn.close()


@bp.put("/api/station")
def put_station():
    changes = request.get_json(silent=True)
    if not isinstance(changes, dict) or not changes:
        return fail(400, "station.expected_object")
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        old = db.station_settings(conn)
        before = old.get("country")
        values = db.set_station_settings(conn, changes)
        if values.get("country") != before:
            values = _country_defaults(conn, old, values, changes)
        job_ids = _country_packs(conn, before, values.get("country"))
    except station.InvalidSetting as exc:
        return refused(exc)
    finally:
        conn.close()
    return jsonify({"ok": True, "values": values, "jobs": job_ids})


def _country_defaults(conn, old, values, changes):
    """A new country's pack proposes its defaults (units, APRS frequency, voice):
    each replaces only a value still at the old country's default (the
    template's when it had no pack), so one the operator changed stays, and
    so does one this save sets. A value equal to the old default counts as
    the default (nothing records who chose it)."""
    was = {**station.defaults(), **features.country_defaults(old.get("country"))}
    now = features.country_defaults(values.get("country"))
    fill = {k: v for k, v in now.items() if k not in changes and k in was and old.get(k) == was[k]}
    return db.set_station_settings(conn, fill) if fill else values


def _country_packs(conn, before, after):
    """Choosing the country installs its pack, and the old country's pack goes
    (decided 2026-09-30: other stations never see it). Returns the job ids."""
    if not after or after == before:
        return []
    packs = {c: m["id"] for m in features.manifests().values() if m.get("kind") == "country"
             for c in m["countries"]}
    installed = features.installed(conn)
    out = []
    old, new = packs.get(before), packs.get(after)
    if old and old != new and old in installed:
        db.select_feature(conn, old, False)
        out.append(jobs.submit("remove_feature", {"feature": old, "user": getpass.getuser()}))
    if new and new not in installed:
        db.select_feature(conn, new, True)
        out.append(jobs.submit("install_feature", {"feature": new, "user": getpass.getuser()}))
    return out
