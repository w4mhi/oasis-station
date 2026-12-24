"""Winlink's routes in oasis-web: Pat's UI files for its PAT_WEB_DEV_ADDR hook,
Pat's status, the inbox's counts (the tag's), every folder's messages read only (the kiosk's reader), the outbox the forms queue into, the password Setup sets, and
the audio of the radio port (where, the capture level, trim; the meter and the
test frame forwarded to the provider), and RADIO's call of a station Pat
called before (recent.py), started on a human press and left to Pat.
Pat itself answers on its own port. Stdlib only."""
import json
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import Blueprint, Response, jsonify, request, send_file

from oasis.common import db, privileges, texts
from oasis.plugins.winlink import audio, config, connects, patui, recent, settings, shared
from oasis.server import access
from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("winlink", __name__)

PAT = f"http://127.0.0.1:{config.PAT_PORT}"      # Pat itself, not its gate
TIMEOUT_S = 10
MAX_OUTBOX = 8 * 1024 * 1024            # a form and its attachments; Winlink's own limit is far lower
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json",
         ".png": "image/png", ".svg": "image/svg+xml", ".woff": "font/woff", ".woff2": "font/woff2",
         ".ttf": "font/ttf", ".eot": "application/vnd.ms-fontobject", ".map": "application/json"}


def _pat(path, method="GET", body=None, headers=None):
    """(status, text) from Pat, or (None, why) when Pat does not answer."""
    req = urllib.request.Request(PAT + path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        return None, str(exc)


@bp.get("/winlink/patui/dist/<path:path>")
def patui_file(path):
    if path == patui.TEXTS:                    # the overlay's words, in the station's language
        lang = texts.current()
        return jsonify({k: texts.render(k, lang=lang) for k in texts.table(lang) if k.startswith("winlink.patui.")})
    if path == patui.RADIO:                    # read at each opening of Pat's connect dialog
        return jsonify(_tunes())
    target, kind = patui.resolve(path)
    if target is None:
        return "not found", 404
    mime = TYPES.get(target.suffix, "application/octet-stream")
    if kind == "page":
        return Response(patui.inject(target.name, target.read_text(encoding="utf-8")), mimetype=mime)
    if kind == "ours":
        lang = texts.current()
        page = patui.fill_texts(target.read_text(encoding="utf-8"), lambda k: texts.render(k, lang=lang))
        return Response(page, mimetype=mime)
    return send_file(target, mimetype=mime)


def _tunes():
    """{"radio": Winlink is on a radio port, "tunes": Pat can set its frequency
    (CAT), "shared": and must, as APRS has the radio otherwise}."""
    try:
        conn = db.connect_readonly()
    except (sqlite3.Error, OSError):
        return {"radio": None, "tunes": None}
    try:
        port, rig, _ = config.radio(conn)
    except (sqlite3.Error, OSError, ValueError):
        return {"radio": None, "tunes": None}
    finally:
        conn.close()
    if rig and config.shared_rig(rig):              # an RT-950 in KISS mode is tuned by hand
        lent = shared.hybrid()
        return {"radio": True, "tunes": lent, "shared": lent}
    return {"radio": port is not None, "tunes": rig is not None}


@bp.get("/api/winlink/status")
def status():
    code, text = _pat("/api/status")
    if code != 200:
        return jsonify({"ok": True, "running": False})
    try:
        doc = json.loads(text)
    except ValueError:
        doc = {}
    return jsonify({"ok": True, "running": True, "connected": bool(doc.get("connected")),
                    "dialing": bool(doc.get("dialing"))})


@bp.get("/api/winlink/recent")
def recent_stations():
    """The stations Pat last called over AX.25: RADIO's list under HELD BY WINLINK."""
    return jsonify({"ok": True, "stations": recent.read()})


CALL_TIMEOUT_S = 600                    # a session: Pat answers /api/connect when it is over


@bp.post("/api/winlink/call")
def call_station():
    """Call one station of that list in the background (a human press in RADIO).
    Never a URL from the browser; refused while Pat already has a session."""
    args = request.get_json(silent=True) or {}
    station = next((s for s in recent.read() if s["call"] == args.get("call") and s["hz"] == args.get("hz")), None)
    if station is None:
        return fail(400, "winlink.not_recent")
    code, text = _pat("/api/status")
    if code != 200:
        return fail(503, "winlink.call_pat_down")
    try:
        doc = json.loads(text)
    except ValueError:
        doc = {}
    if doc.get("connected") or doc.get("dialing"):
        return fail(409, "winlink.busy")
    path = "/api/connect?url=" + urllib.parse.quote(recent.url(station), safe="")
    hz = station.get("hz")
    if shared.where() == "kiss":                            # on the frequency set on the radio
        path, hz = shared.untuned(path), None
    why = shared.ready(path, hz)             # Pat's gate asks the same of its own CONNECT
    if why:
        return fail(409, why.removeprefix("error."))
    target = PAT + path

    def dial():
        try:
            with urllib.request.urlopen(target, timeout=CALL_TIMEOUT_S) as r:
                r.read()
        except (urllib.error.URLError, OSError):
            pass                                            # Pat's own log and STATUS say how it went
    threading.Thread(target=dial, daemon=True, name="winlink-call").start()
    connects.record("oasis-web", station["call"], hz, access.who())
    return jsonify({"ok": True, "calling": station["call"]})


@bp.get("/api/winlink/mailbox")
def mailbox():
    """The inbox's counts for the WINLINK tag: {"total", "unread"}, or nulls while Pat is down."""
    code, text = _pat("/api/mailbox/in")
    try:
        found = json.loads(text) if code == 200 else None
    except ValueError:
        found = None
    if not isinstance(found, list):
        return jsonify({"ok": True, "total": None, "unread": None})
    return jsonify({"ok": True, "total": len(found),
                    "unread": sum(1 for m in found if isinstance(m, dict) and m.get("Unread"))})


BOXES = ("in", "out", "sent", "archive")
MAX_MESSAGES = 500                      # the newest; Pat's own folders keep the rest
MAX_BODY = 64 * 1024                    # a catalog reply can be long; the kiosk shows the start


def _addr(a):
    return a.get("Addr", "") if isinstance(a, dict) else ""


@bp.get("/api/winlink/messages")
def messages():
    """Every folder's messages, newest first, for the kiosk's reader (its page cannot read
    Pat's own port): {"ok", "messages": [{box, mid, date, from, to, subject, files, unread}]},
    or "messages": null while Pat is down. Pat's lists carry no bodies: one message's is
    message() below. Read only."""
    out = []
    for box in BOXES:
        code, text = _pat(f"/api/mailbox/{box}")
        try:
            found = json.loads(text) if code == 200 else None
        except ValueError:
            found = None
        if found is None and box == "in":
            return jsonify({"ok": True, "messages": None})
        for m in found if isinstance(found, list) else []:
            if not isinstance(m, dict):
                continue
            out.append({"box": box, "mid": m.get("MID"), "date": m.get("Date"), "from": _addr(m.get("From")),
                        "to": [_addr(a) for a in (m.get("To") or []) + (m.get("Cc") or [])],
                        "subject": m.get("Subject") or "", "files": _files(m), "unread": bool(m.get("Unread"))})
    out.sort(key=lambda m: m["date"] or "", reverse=True)
    return jsonify({"ok": True, "messages": out[:MAX_MESSAGES]})


def _files(m):
    return [f.get("Name", "") for f in m.get("Files") or [] if isinstance(f, dict)]


@bp.get("/api/winlink/messages/<box>/<mid>")
def message(box, mid):
    """One message's body and attachments' names, as Pat gives it; reading never marks it read."""
    if box not in BOXES or not mid.isalnum():
        return fail(404, "not_found")
    code, text = _pat(f"/api/mailbox/{box}/{mid}")
    try:
        m = json.loads(text) if code == 200 else None
    except ValueError:
        m = None
    if not isinstance(m, dict):
        return fail(404, "not_found")
    return jsonify({"ok": True, "body": (m.get("Body") or "")[:MAX_BODY], "files": _files(m)})


@bp.post("/api/winlink/messages/<box>/<mid>/read")
def mark_read(box, mid):
    """One message read (the kiosk's READ, a tap: its reader opens the newest by itself)."""
    if box not in BOXES or not mid.isalnum():
        return fail(404, "not_found")
    # Pat wants its JSON, {"read": true}: an empty body is its 400 "EOF".
    code, _ = _pat(f"/api/mailbox/{box}/{mid}/read", method="POST", body=b'{"read": true}',
                   headers={"Content-Type": "application/json"})
    if code is None:
        return fail(503, "winlink.read_down")
    if not 200 <= code < 300:
        return fail(502, "winlink.read_failed")
    return jsonify({"ok": True})


@bp.post("/api/winlink/outbox")
def outbox():
    """A message queued in Pat's outbox (multipart, as Pat takes it). Pat
    answers 201 in prose, never JSON: any 2xx is queued."""
    if (request.content_length or 0) > MAX_OUTBOX:
        return fail(413, "winlink.too_large")
    ctype = request.headers.get("Content-Type", "")
    if not ctype.startswith("multipart/form-data"):
        return fail(400, "winlink.bad_message")
    code, text = _pat("/api/mailbox/out", "POST", request.get_data(), {"Content-Type": ctype})
    if code is None:
        return fail(503, "winlink.pat_down")
    if not 200 <= code < 300:
        return fail(502, "winlink.refused", detail=text.strip()[:200])
    connects.queued("oasis-web", request.get_data(), access.who())            # who queued it, in SYSLOG
    return jsonify({"ok": True})


@bp.get("/api/winlink/settings")
def get_settings():
    callsign, grid = config.station_values()
    return jsonify({"ok": True, "has_password": bool(settings.load()["password"]),
                    "callsign": callsign, "grid": grid})


@bp.put("/api/winlink/settings")
def put_settings():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or "password" not in body:
        return fail(400, "winlink.bad_password")
    try:
        settings.save_password(body["password"])
    except ValueError:
        return fail(400, "winlink.bad_password")
    return jsonify({"ok": True, "has_password": bool(body["password"])})


# ---- the audio of the port Winlink is on (audio.py; live parts in radio_audio.py)

_trims = {}                             # channel -> when it was last trimmed (this server's life)


def _audio_target():
    try:
        conn = db.connect_readonly()
    except (sqlite3.Error, OSError):
        return None
    try:
        return audio.target(conn)
    finally:
        conn.close()


def _forward(name, args=None):
    try:
        return jsonify({"ok": True, **client.call(name, args or {})})
    except client.StateUnavailable:
        return fail(503, "winlink.bus_down")
    except client.StateRefused as exc:
        if exc.code in ("state.no_provider", "state.unknown_call"):
            return fail(409, "winlink.no_provider")
        return refused(exc, 409)


def _keep_param(device, params):
    """A live setting trimmed here (a DigiRig's RX gain): kept as the device's, through oasis-state."""
    client.call("set_params", {"device": device, "params": params})


def _store():
    """The levels stored now (a root helper), so a trim survives a power cut. True / False."""
    try:
        r = subprocess.run(["sudo", "-n", str(privileges.helper_path("winlink-audio-store"))],
                           capture_output=True, text=True, timeout=40)
    except (OSError, subprocess.SubprocessError, privileges.NotAllowed):
        return False
    return r.returncode == 0


@bp.get("/api/winlink/audio")
def audio_state():
    """Where Winlink's audio is, and the capture level of each channel now."""
    t = _audio_target()
    doc = {"ok": True, "target": t, "control": None, "trimmed_at": {str(k): v for k, v in _trims.items()},
           "callsign": config.station_values()[0]}
    if t and "control" in t:
        try:
            doc["control"] = {str(ch): v for ch, v in audio.read_control(t).items()}
            if t.get("tx_control"):
                doc["tx"] = audio.read_control(t, which="tx_control")[0]
        except (OSError, subprocess.SubprocessError) as exc:
            doc["control_error"] = str(exc)[:200]
    return jsonify(doc)


@bp.post("/api/winlink/audio/trim")
def audio_trim():
    body = request.get_json(silent=True) or {}
    step, tx = body.get("step"), body.get("which") == "tx"
    if step not in (-1, 1) or isinstance(step, bool) or body.get("which", "rx") not in ("rx", "tx"):
        return fail(400, "winlink.bad_trim")
    t = _audio_target()
    if not t or "control" not in t or (tx and not t.get("tx_control")):
        return fail(409, "winlink.no_modem")
    which = "tx_control" if tx else "control"
    try:
        out = audio.trim(t, t["channel"], step, which=which, keep=_keep_param)
    except (OSError, subprocess.SubprocessError, client.StateUnavailable, client.StateRefused) as exc:
        return fail(502, "winlink.trim_failed", detail=str(exc)[:200])
    stored = None
    if out["clamped"] is None:
        if not tx:
            _trims[t["channel"]] = time.time()        # what Direwolf read before is stale now
        # A CAT radio keeps its own menu, a live setting is the device's (state.db);
        # an ALSA control is stored, or a power cut loses it.
        stored = None if t[which].startswith((audio.CAT, audio.PARAM)) else _store()
    doc = {"ok": True, "channel": t["channel"], "clamped": out["clamped"], "stored": stored,
           "trimmed_at": {str(k): v for k, v in _trims.items()}}
    if tx:
        doc["tx"] = out["control"][0]
    else:
        doc["control"] = {str(ch): v for ch, v in out["control"].items()}
    return jsonify(doc)


@bp.post("/api/winlink/audio/keepalive")
def audio_keepalive():
    return _forward("winlink.meter")


@bp.post("/api/winlink/audio/test-transmit")
def audio_test_transmit():
    return _forward("winlink.test_transmit", {"by": access.who()})        # who pressed, in SYSLOG


from oasis.plugins.winlink import request_routes  # noqa: E402,F401  INFO BY MAIL, on this blueprint
