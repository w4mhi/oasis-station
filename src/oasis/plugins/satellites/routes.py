"""The satellites plugin's routes in oasis-web: the operator's settings and
the roster's state. Orbits are the predictor's (:8091, read by the page).

  GET  /api/satellites/settings   {monitored: [norad], min_elev, use_mask, decode_after: hand | auto}
  PUT  /api/satellites/settings   change any: {monitored?, min_elev?, use_mask?, decode_after?}
  GET  /api/satellites/status     {present, built_at, count, tle_age_days}
  POST /api/satellites/refresh    a new roster from SatNOGS and CelesTrak, as an install job
  GET  /api/satellites/world      the map's countries (configuration/satellites/world.json)
  GET  /api/satellites/horizon    the horizon mask, whether it is for where the station is, the build
  POST /api/satellites/horizon    build the mask from elevation data (a thread: about a minute)
  POST /api/satellites/listen {norad, downlink}, /listen/stop, /listen/trim {hz}, /listen/record {on},
       /listen/live {kind, on}    relayed to the listening daemon (:8092, loopback); its streams
                                  (/status, /audio, /audiospec, /sstv.png) the browser reads from it directly
  GET  /api/satellites/recordings, GET|DELETE /api/satellites/recordings/<file>
  POST /api/satellites/recordings/<file>/decode   decode_file.py in its own process, on the system Python
  GET  /api/satellites/pictures/<file.png>        a decoded picture (data/user/satellites)
"""
import contextlib
import getpass
import json
import logging
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request

from flask import Blueprint, Response, jsonify, request, send_file

from oasis.state import client
from oasis.common import db, features, jobs, paths
from oasis.plugins.satellites import decode_file, horizon, listen_api, recordings, roster, settings
from oasis.plugins.satellites.install import SYSTEM_PYTHON
from oasis.server.errors import fail

bp = Blueprint("satellites", __name__)
log = logging.getLogger(__name__)


def _settings_path():
    return paths.data_dir() / "satellites" / settings.FILE


@bp.get("/api/satellites/settings")
def settings_get():
    return jsonify({"ok": True, **settings.load(_settings_path())})


@bp.put("/api/satellites/settings")
def settings_put():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return fail(400, "satellites.bad_settings")
    try:
        saved = settings.save({**settings.load(_settings_path()), **body}, _settings_path())
    except ValueError:
        return fail(400, "satellites.bad_settings")
    # The monitored list on oasis-state (retained): the kiosk's card follows at once.
    client.publish("satellites.settings", {"monitored": saved.get("monitored", [])})
    return jsonify({"ok": True, **saved})


@bp.get("/api/satellites/status")
def status():
    doc = roster.load(paths.data_dir() / "satellites" / "roster.json")
    newest = roster.newest_epoch(doc) if doc else None
    return jsonify({"ok": True, "present": bool(doc), "built_at": (doc or {}).get("built_at"),
                    "count": (doc or {}).get("count", 0),
                    "tle_age_days": None if newest is None else round((time.time() - newest) / 86400.0, 2)})


@bp.post("/api/satellites/refresh")
def refresh():
    # The same root job as installing the plugin, asked to download again.
    job = jobs.submit("install_feature", {"feature": "satellites", "user": getpass.getuser(), "refresh": True})
    return jsonify({"ok": True, "job": job})


@bp.get("/api/satellites/world")
def world():
    # Natural Earth's countries, built by tools-dev/build-world-map; the same for every page.
    body = paths.config("satellites", "world.json").read_bytes()
    return Response(body, mimetype="application/json", headers={"Cache-Control": "max-age=86400"})


# The horizon mask's build: one at a time, in a thread of oasis-web (the
# tiles' download is most of it; the page asks how far it got while it runs).
_build = {"state": "idle", "phase": None, "done": 0, "total": 0, "error": None}
_build_lock = threading.Lock()


def _horizon_path():
    return paths.data_dir() / "satellites" / horizon.FILE


def _position():
    """The station's (lat, lon), or None when it has none."""
    try:
        if paths.state_db_path().exists():
            with contextlib.closing(db.connect_readonly()) as conn:
                v = db.station_settings(conn)
            return float(v["latitude"]), float(v["longitude"])
    except (sqlite3.Error, OSError, KeyError, TypeError, ValueError):
        pass
    return None


def _progress(phase, done, total):
    with _build_lock:
        _build.update(phase=phase, done=done, total=total)


def _run(lat, lon):
    cache = paths.data_dir() / "satellites" / "terrain"      # the plugin's own: data/downloads may be root's
    get = lambda z, x, y: horizon.fetch_tile(cache, z, x, y)    # noqa: E731
    try:
        tiles = horizon.tiles_for(lat, lon)
        for i, key in enumerate(tiles):
            get(*key)
            _progress("fetch", i + 1, len(tiles))
        doc = horizon.build(lat, lon, horizon.Terrain(get), progress=lambda d, t: _progress("compute", d, t))
        horizon.save(doc, _horizon_path())
        result = {"state": "ready", "error": None}
    except (urllib.error.URLError, TimeoutError) as e:
        log.warning("horizon: a tile could not be fetched: %s", e)
        result = {"state": "failed", "error": "fetch"}      # no network, and the tiles not kept yet
    except OSError as e:
        log.warning("horizon: the tiles could not be kept: %s", e)
        result = {"state": "failed", "error": "store"}      # a folder oasis-web cannot write
    except (ValueError, KeyError, IndexError):
        result = {"state": "failed", "error": "data"}
    with _build_lock:
        _build.update(result)


def _horizon_reply():
    doc, pos = horizon.load(_horizon_path()), _position()
    with _build_lock:
        job = dict(_build)
    return jsonify({"ok": True, "job": job, "horizon": doc, "stale": bool(doc and pos and horizon.moved(doc, *pos))})


@bp.get("/api/satellites/horizon")
def horizon_get():
    return _horizon_reply()


@bp.post("/api/satellites/horizon")
def horizon_build():
    pos = _position()
    if not pos:
        return fail(400, "satellites.no_station")
    with _build_lock:
        if _build["state"] != "building":
            _build.update(state="building", phase="fetch", done=0, total=0, error=None)
            threading.Thread(target=_run, args=pos, name="horizon", daemon=True).start()
    return _horizon_reply()


# Listening: short control calls relayed to the daemon, which takes them only
# from this machine. Its refusals become the station's coded errors.
LISTENER = f"http://127.0.0.1:{listen_api.PORT}"
REFUSALS = {
    "unknown_satellite": {"code": "satellites.listen.unknown_satellite"},
    "unknown_downlink": {"code": "satellites.listen.unknown_downlink"},
    "not_demodulable": {"code": "satellites.listen.not_demodulable"},
    "needs_sdr": {"code": "satellites.listen.needs_sdr"},
    "no_station": {"code": "satellites.no_station"},
    "bad_trim": {"code": "satellites.listen.bad_trim"},
    "not_listening": {"code": "satellites.listen.not_listening"},
    "no_pass_now": {"code": "satellites.listen.no_pass_now"},
    "disk_full": {"code": "satellites.listen.disk_full"},
    "not_this_downlink": {"code": "satellites.listen.not_this_downlink"},
}


def _listener(path, payload):
    req = urllib.request.Request(LISTENER + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return jsonify(json.loads(r.read() or b"{}"))
    except urllib.error.HTTPError as exc:
        try:
            code = json.loads(exc.read() or b"{}").get("code")
        except ValueError:
            code = None
        return fail(409 if code in REFUSALS else 400, REFUSALS.get(code, {"code": "bad_request"})["code"])
    except (urllib.error.URLError, OSError, ValueError):
        return fail(503, "satellites.listen.down")


def _body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _lrpt_installed():
    return listen_api.LRPT_OPTION in features.installed_now()


def _downlink_mode(norad, index):
    doc = roster.load(os.path.join(paths.data_dir(), "satellites", "roster.json")) or {}
    sat = next((s for s in doc.get("satellites", []) if s.get("norad") == norad), None) or {}
    downs = sat.get("downlinks") or []
    return (downs[index].get("mode") or "") if 0 <= index < len(downs) else ""


@bp.post("/api/satellites/listen")
def listen():
    body = _body()
    try:
        norad, index = int(body["norad"]), int(body["downlink"])
    except (KeyError, TypeError, ValueError):
        return fail(400, "bad_request")
    if listen_api.records_iq(_downlink_mode(norad, index)) and not _lrpt_installed():
        return fail(409, "satellites.listen.no_lrpt")
    return _listener("/listen", {"norad": norad, "downlink": index})


@bp.post("/api/satellites/listen/stop")
def listen_stop():
    return _listener("/stop", {})


@bp.post("/api/satellites/listen/trim")
def listen_trim():
    try:
        return _listener("/trim", {"hz": int(_body()["hz"])})
    except (KeyError, TypeError, ValueError):
        return fail(400, "bad_request")


@bp.post("/api/satellites/listen/record")
def listen_record():
    return _listener("/record", {"on": bool(_body().get("on"))})


@bp.post("/api/satellites/listen/live")
def listen_live():
    kind = _body().get("kind")
    if kind not in listen_api.DECODERS:
        return fail(400, "bad_request")
    return _listener("/live", {"kind": kind, "on": bool(_body().get("on"))})


def _recordings():
    return recordings.folder(paths.data_dir())


@bp.get("/api/satellites/recordings")
def recordings_list():
    items = [{**r, "can_decode": bool(decode_file.kinds_for(r))} for r in recordings.listing(_recordings())]
    return jsonify({"ok": True, "recordings": items, "bytes": sum(r["bytes"] for r in items),
                    "budget": recordings.BUDGET_BYTES})


@bp.get("/api/satellites/recordings/<name>")
def recording_get(name):
    full = recordings.safe(_recordings(), name)
    if not full:
        return fail(404, "not_found")
    if name.endswith(".cs8"):                       # IQ: a download for SatDump elsewhere, never played
        return send_file(full, mimetype="application/octet-stream", as_attachment=True, download_name=name)
    return send_file(full, mimetype="audio/wav", conditional=True, as_attachment=bool(request.args.get("download")),
                     download_name=name)


@bp.post("/api/satellites/recordings/<name>/decode")
def recording_decode(name):
    folder = _recordings()
    if not recordings.safe(folder, name):
        return fail(404, "not_found")
    if recordings.decoding(folder, name):
        return fail(409, "satellites.recordings.decoding")
    kinds = decode_file.kinds_for({**recordings.sidecar(folder, name), "file": name})
    if not kinds:
        return fail(409, "satellites.recordings.nothing_to_decode")
    if "lrpt" in kinds and not _lrpt_installed():
        return fail(409, "satellites.listen.no_lrpt")
    try:
        decode_file.spawn(name, python=SYSTEM_PYTHON)
    except OSError:
        return fail(503, "satellites.recordings.no_decoder")
    return jsonify({"ok": True})


@bp.get("/api/satellites/pictures/<name>")
def picture_get(name):
    full = recordings.picture(paths.data_dir(), name)
    if not full:
        return fail(404, "not_found")
    return send_file(full, mimetype="image/png", conditional=True, as_attachment=bool(request.args.get("download")),
                     download_name=name)


@bp.delete("/api/satellites/recordings/<name>")
def recording_delete(name):
    if not recordings.delete(_recordings(), name):
        return fail(404, "not_found")
    return jsonify({"ok": True})

