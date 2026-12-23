"""The US pack's API: the FCC callsign lookup the net logger, the grid
calculator and the lookup page use, at the paths old oasis used (the callers
were ported unchanged).

    GET /api/lookup?callsign=N0CALL     {ok, found, result, source} | {ok, found: false, callsign}
    GET /api/lookup?callsign=N0*       {ok, prefix: true, query, count, results}  (2+ characters)
    GET /api/lookup/name?last=&first=  {ok, count, results, query}
    GET /api/lookup/grid?grid=FN31     {ok, count, results, query}
    GET /api/us/fcc/status             {ok, present, records, built_at, age_days}
    POST /api/us/fcc/refresh           a new download and build, as an install job
    GET  /api/us/repeaterbook/status   {ok, present, rows, modified}
    POST /api/us/repeaterbook          {content}: the operator's CHIRP export, replacing the old one
    POST /api/us/chirp                 {filename, content}: a frequency plan, into the chirp folder
                                       (where ICS-205's Load Frequency Plan reads)

RepeaterBook's data is the operator's: its terms do not allow shipping it, so
it is uploaded, never downloaded or bundled.

No database yet answers 503 (us.fcc_missing): the net logger then shows its
lookup error and goes on without it.
"""
import csv
import getpass
import io
import os
import re

from flask import Blueprint, jsonify, request

from oasis.common import jobs, userfiles
from oasis.countries.us import fcc
from oasis.server.errors import fail, refused

bp = Blueprint("us", __name__)


def _open():
    return fcc.connect()


@bp.get("/api/lookup")
def lookup():
    call = (request.args.get("callsign") or "").strip().upper()
    if not call:
        return fail(400, "us.callsign_required")
    conn = _open()
    if conn is None:
        return fail(503, "us.fcc_missing")
    try:
        if call.endswith("*"):
            prefix = call.rstrip("*")
            if len(prefix) < fcc.PREFIX_MIN:
                return fail(400, "us.prefix_too_short", n=fcc.PREFIX_MIN)
            results = fcc.by_prefix(conn, prefix)
            return jsonify({"ok": True, "prefix": True, "query": prefix, "count": len(results), "results": results})
        result = fcc.by_callsign(conn, call)
    finally:
        conn.close()
    if result is None:
        return jsonify({"ok": True, "found": False, "callsign": call})
    return jsonify({"ok": True, "found": True, "result": result, "source": "FCC"})


@bp.get("/api/lookup/name")
def by_name():
    last = (request.args.get("last") or "").strip()
    first = (request.args.get("first") or "").strip() or None
    if len(last) < fcc.NAME_MIN:
        return fail(400, "us.name_too_short", n=fcc.NAME_MIN)
    conn = _open()
    if conn is None:
        return fail(503, "us.fcc_missing")
    try:
        results = fcc.by_name(conn, last, first)
    finally:
        conn.close()
    return jsonify({"ok": True, "count": len(results), "results": results, "query": {"last": last, "first": first}})


@bp.get("/api/lookup/grid")
def by_grid():
    grid = (request.args.get("grid") or "").strip()
    if len(grid) < fcc.GRID_MIN:
        return fail(400, "us.grid_too_short", n=fcc.GRID_MIN)
    conn = _open()
    if conn is None:
        return fail(503, "us.fcc_missing")
    try:
        results = fcc.by_grid(conn, grid)
    finally:
        conn.close()
    return jsonify({"ok": True, "count": len(results), "results": results, "query": {"grid": fcc.grid_case(grid)}})


@bp.get("/api/us/fcc/status")
def status():
    return jsonify({"ok": True, **fcc.status()})


@bp.post("/api/us/fcc/refresh")
def refresh():
    # The same root job as installing the pack, asked to download again.
    job = jobs.submit("install_feature", {"feature": "us", "user": getpass.getuser(), "refresh": True})
    return jsonify({"ok": True, "job": job})


# -- RepeaterBook and frequency plans ----------------------------------------------

REPEATERBOOK = "repeaterbook.csv"
CSV_MAX = 4 * 1024 * 1024
PLAN_NAME = re.compile(r"^[\w.-]{1,80}\.csv$")
NEEDS_COLUMNS = {"Name", "Frequency", "Duplex", "Offset", "Tone", "Mode"}     # CHIRP's layout


def _chirp_rows(content):
    """The data rows of a CHIRP CSV, or Refused: what is uploaded must be one."""
    if not isinstance(content, str) or not content.strip():
        raise userfiles.Refused("us.csv_empty")
    if len(content.encode()) > CSV_MAX:
        raise userfiles.Refused("us.csv_too_big", mb=CSV_MAX // (1 << 20))
    reader = csv.DictReader(io.StringIO(content))
    if not NEEDS_COLUMNS <= set(reader.fieldnames or []):
        raise userfiles.Refused("us.csv_not_chirp", columns=", ".join(sorted(NEEDS_COLUMNS)))
    return [r for r in reader if (r.get("Frequency") or "").strip()]


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(content)
    os.replace(tmp, path)


@bp.get("/api/us/repeaterbook/status")
def repeaterbook_status():
    path = userfiles.root_dir("repeaterbook") / REPEATERBOOK
    if not path.is_file():
        return jsonify({"ok": True, "present": False, "rows": 0, "modified": None})
    with open(path, newline="") as f:
        rows = sum(1 for r in csv.DictReader(f) if (r.get("Frequency") or "").strip())
    return jsonify({"ok": True, "present": True, "rows": rows, "modified": int(path.stat().st_mtime)})


@bp.post("/api/us/repeaterbook")
def repeaterbook_upload():
    content = (request.get_json(silent=True) or {}).get("content")
    try:
        rows = _chirp_rows(content)
    except userfiles.Refused as exc:
        return refused(exc)
    _write(userfiles.root_dir("repeaterbook") / REPEATERBOOK, content)
    return jsonify({"ok": True, "rows": len(rows)})


@bp.post("/api/us/chirp")
def chirp_save():
    body = request.get_json(silent=True) or {}
    name = str(body.get("filename") or "")
    if not PLAN_NAME.match(name):
        return fail(400, "us.plan_name")
    try:
        _chirp_rows(body.get("content"))
    except userfiles.Refused as exc:
        return refused(exc)
    _write(userfiles.resolve("chirp", name), body["content"])
    return jsonify({"ok": True, "saved": name})
