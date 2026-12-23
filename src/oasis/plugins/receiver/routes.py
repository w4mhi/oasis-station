"""Flask's half of the receiver (ported from old oasis services/receiver/routes.py).

HOLDS NO RADIO LOGIC. It relays short control calls to the daemon on 8090 and
keeps the memory banks. The two long-lived streams (spectrum, audio) never come
through here: the browser fetches them from the daemon directly, because a
stream inside gunicorn holds one of its few threads for its whole life (old
oasis measured two listening tabs taking the whole dashboard down).

ports and memories only: both import nothing that can be absent. Importing the
daemon here would drag numpy into the web server, and a missing numpy once
stopped old oasis's server from starting at all.

The CSRF header is checked for every /api/ change by the app itself
(server/app.py), and these routes answer only while the plugin is installed.
"""
import datetime
import json
import urllib.error
import urllib.request

from flask import Blueprint, Response, jsonify, request

from oasis.common import features, paths, userfiles
from oasis.plugins.receiver import memories as rxm
from oasis.plugins.receiver import settings as rx_settings
from oasis.plugins.receiver import ports as rxd
from oasis.plugins.receiver import scribe_glossary, scribe_store
from oasis.server.errors import fail

bp = Blueprint("receiver", __name__)

DMR_OPTION = "receiver.dmr"
SCRIBE_OPTION = "receiver.scribe"

BASE = f"http://127.0.0.1:{rxd.API_PORT}"
TIMEOUT = 4

# THE DEAD-DAEMON SENTINEL, and it is a CONTRACT not a message: the RADIO
# panel decides START vs STOP from `last_error === DAEMON_DOWN`, and shows its
# own words for it (receiver.state.daemon_down). Matched character for
# character; tests pin the two spellings against each other.
DAEMON_DOWN = "the receiver daemon is not answering"


def _daemon_json(path, payload=None, timeout=TIMEOUT):
    """Ask the daemon; a dead daemon is a state, never a stack trace."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"} if data else {},
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}"), r.status
    except urllib.error.HTTPError as exc:
        # The daemon's own refusals (an impossible frequency, a bad body) are answers.
        try:
            return json.loads(exc.read() or b"{}"), exc.code
        except ValueError:
            return {"ok": False, "error": f"daemon HTTP {exc.code}"}, exc.code
    except (urllib.error.URLError, OSError, ValueError):
        return {"ok": False, "running": False, "state": "stopped", "last_error": DAEMON_DOWN,
                "error": DAEMON_DOWN}, 503


# THE ALLOWLIST IS THE CONTRACT BOUNDARY: a field the daemon publishes and
# this drops does not exist for the panel, and THE PANEL ADOPTS WHAT A
# CONTROL HANDS BACK, so every reply carries all of them (old oasis lost its
# audio to a reply missing a field). One literal dict, never seven copies.
def _reply(body):
    body = body or {}
    return {"ok": True,
            "running": bool(body.get("running", False)),
            "serial": body.get("serial"),
            "source": body.get("source"),
            "rates": body.get("rates"),
            "device_rate": body.get("device_rate"),
            "center_hz": body.get("center_hz"),
            "tuned_hz": body.get("tuned_hz"),
            "range_hz": body.get("range_hz"),
            "radio": body.get("radio"),
            "window_hz": body.get("window_hz"),
            "sample_rate": body.get("sample_rate"),
            "mode": body.get("mode"),
            "audio_rate": body.get("audio_rate"),
            "gain": body.get("gain"),
            "gain_db": body.get("gain_db"),
            "squelch_dbfs": body.get("squelch_dbfs"),
            "squelch_open": body.get("squelch_open"),
            "squelch_db": body.get("squelch_db"),
            "input_dbfs": body.get("input_dbfs"),
            "input_clip_pct": body.get("input_clip_pct"),
            "floor_db": body.get("floor_db"),
            "over_db": body.get("over_db"),
            "deemphasis": body.get("deemphasis"),
            "deemphasis_us": body.get("deemphasis_us"),
            "channel_dbfs": body.get("channel_dbfs"),
            # Empty means "checked, nothing wrong"; never None.
            "config_errors": body.get("config_errors") or [],
            "data_seen": body.get("data_seen"),
            "stalled": bool(body.get("stalled", False)),
            "last_error": body.get("last_error")}


def _counters(body):
    """The readings only status carries, and the port the streams are on."""
    body = body or {}
    return {"blocks": body.get("blocks"),
            "restarts": body.get("restarts"),
            "overruns": body.get("overruns"),
            "stalled_for": body.get("stalled_for"),
            "stream_port": rxd.API_PORT,
            "dmr": DMR_OPTION in features.installed_now(),
            "dmr_port": rxd.DMR_PORT,
            "scribe": SCRIBE_OPTION in features.installed_now(),
            "scribe_port": rxd.SCRIBE_PORT}


def _control(path, payload, extra):
    body, code = _daemon_json(path, payload)
    if code == 503:
        return fail(503, "receiver.daemon_down")
    if code != 200:
        return fail(code, "receiver.refused", detail=body.get("error") or f"HTTP {code}")
    return jsonify({**_reply(body), extra: body.get(extra)}), 200


def _arg(name):
    return (request.get_json(silent=True) or {}).get(name)


@bp.get("/api/receiver/status")
def status():
    """The receiver's state, including the state of not being there: a daemon
    that is not answering is an answer (running false), served 200."""
    body, _code = _daemon_json("/status")
    return jsonify({**_reply(body), **_counters(body)}), 200


@bp.post("/api/receiver/tune")
def tune():
    return _control("/tune", {"hz": _arg("hz")}, "retuned")


@bp.post("/api/receiver/mode")
def mode():
    if str(_arg("mode") or "").upper() == "DMR" and DMR_OPTION not in features.installed_now():
        return fail(409, "receiver.no_dmr")
    return _control("/mode", {"mode": _arg("mode")}, "retuned")


@bp.post("/api/receiver/gain")
def gain():
    return _control("/gain", {"gain": _arg("gain")}, "retuned")


@bp.post("/api/receiver/span")
def span():
    """The spectrum window (the front-end sample rate). The daemon holds it:
    a span is the receiver's, not the viewer's. It costs a source restart."""
    return _control("/span", {"hz": _arg("hz")}, "changed")


@bp.post("/api/receiver/window")
def window():
    """The window's lower edge, in Hz; the upper follows by the span. A source restart, as a span."""
    return _control("/window", {"lo_hz": _arg("lo_hz")}, "changed")


@bp.post("/api/receiver/squelch")
def squelch():
    """The squelch in dB over the noise, 0..40 in 2 dB steps, remembered by the daemon."""
    db = _arg("db")
    if not rx_settings.valid_db(db):
        return fail(400, "receiver.bad_squelch")
    return _control("/squelch", {"db": db}, "retuned")


@bp.post("/api/receiver/marks")
def marks():
    """MONITOR's MON: the marked frequencies, station-wide (the daemon keeps and streams them)."""
    asked = _arg("marks")
    marks_ = rx_settings.clean_marks(asked)
    if marks_ is None and isinstance(asked, list) and len(set(asked)) > rx_settings.MAX_MARKS:
        return fail(400, "receiver.too_many_marks", n=rx_settings.MAX_MARKS)
    if marks_ is None:
        return fail(400, "receiver.bad_marks")
    body, code = _daemon_json("/marks", {"marks": marks_})
    if code == 503:
        return fail(503, "receiver.daemon_down")
    if code != 200:
        return fail(code, "receiver.refused", detail=body.get("error") or f"HTTP {code}")
    return jsonify({"ok": True, "marks": body.get("marks")}), 200


@bp.post("/api/receiver/scan/choices")
def scan_choices():
    """SCAN's ring and ×, station-wide: the kept lines (MONITOR's SCAN) and the ignored."""
    kept, ignored = _arg("kept"), _arg("ignored")
    scan = rx_settings.clean_scan(kept, ignored)
    if scan is None and isinstance(kept, list) and len(set(kept)) > rx_settings.MAX_MARKS:
        return fail(400, "receiver.too_many_marks", n=rx_settings.MAX_MARKS)
    if scan is None:
        return fail(400, "receiver.bad_scan")
    body, code = _daemon_json("/scan/choices", {"kept": scan[0], "ignored": scan[1]})
    if code == 503:
        return fail(503, "receiver.daemon_down")
    if code != 200:
        return fail(code, "receiver.refused", detail=body.get("error") or f"HTTP {code}")
    return jsonify({"ok": True, "scan": body.get("scan")}), 200


@bp.post("/api/receiver/scan/clear")
def scan_clear():
    """SCAN's CLEAR: the daemon forgets whoever it heard, for every screen; the kept and the ignored stay."""
    body, code = _daemon_json("/activity/clear", {})
    if code == 503:
        return fail(503, "receiver.daemon_down")
    if code != 200:
        return fail(code, "receiver.refused", detail=body.get("error") or f"HTTP {code}")
    return jsonify({"ok": True}), 200


@bp.post("/api/receiver/deemphasis")
def deemphasis():
    """FM de-emphasis on or off: the other half of the transmitter's
    pre-emphasis; switchable so the raw discriminator stays reachable."""
    return _control("/deemphasis", {"on": bool(_arg("on"))}, "retuned")


@bp.post("/api/receiver/memory-file")
def memory_file():
    """SAVE on the Memory card: its file, in the radio-memory folder."""
    payload = request.get_json(silent=True) or {}
    content = payload.get("content")
    if not isinstance(content, str) or len(content) > 1_000_000:
        return fail(400, "bad_request")
    try:
        saved = userfiles.save_file("radio-memory", payload.get("filename"), content)
    except userfiles.Refused as exc:
        return fail(400, exc.code, **exc.values)
    return jsonify({"ok": True, "saved": saved}), 200


@bp.get("/api/receiver/memories")
def memories_get():
    """The memory banks: station data, so the same on every screen.
    presets: a CHIRP plan; stored: the Memory card, from its file."""
    banks = rxm.load_banks(str(paths.data_dir()))
    return jsonify({"ok": True, "presets": banks["presets"], "stored": banks["stored"],
                    "counts": {k: len(v) for k, v in banks.items()}}), 200


@bp.post("/api/receiver/memories")
def memories_put():
    """Replace a whole bank: the merge happens in one place (two tabs adding
    one entry each must not leave one of them out)."""
    payload = request.get_json(silent=True) or {}
    entries = payload.get("memories")
    if not isinstance(entries, list):
        return fail(400, "receiver.bad_memories")
    bank = str(payload.get("bank") or "presets")
    try:
        kept, dropped = rxm.save_bank(str(paths.data_dir()), bank, entries)
    except ValueError:
        return fail(400, "receiver.bad_bank", bank=bank)
    # dropped is an answer: a CHIRP plan may hold channels this radio cannot reach.
    return jsonify({"ok": True, "bank": bank, "memories": kept, "count": len(kept), "dropped": dropped}), 200


# -- SCRIBE (the receiver.scribe option): oasis-scribe on 8086 takes changes from here only.

def _scribe(path, payload):
    if SCRIBE_OPTION not in features.installed_now():
        return fail(409, "receiver.no_scribe")
    req = urllib.request.Request(f"http://127.0.0.1:{rxd.SCRIBE_PORT}{path}", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return jsonify(json.loads(r.read() or b"{}"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return fail(404, "receiver.scribe_no_line")
        return fail(502, "receiver.scribe_refused", detail=f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, ValueError):
        return fail(503, "receiver.scribe_down")


@bp.post("/api/receiver/scribe")
def scribe_on():
    """START / STOP: whether SCRIBE writes (remembered by oasis-scribe until changed)."""
    on = _arg("on")
    if not isinstance(on, bool):
        return fail(400, "receiver.scribe_bad")
    return _scribe("/control", {"on": on})


@bp.post("/api/receiver/scribe/clear")
def scribe_clear():
    """CLEAR: today's lines deleted, on every screen and on the station (all or nothing)."""
    return _scribe("/clear", {})


@bp.post("/api/receiver/scribe/delete")
def scribe_delete():
    """A line's ×: that line deleted."""
    lid = _arg("id")
    if not isinstance(lid, str):
        return fail(400, "receiver.scribe_bad")
    return _scribe("/delete", {"id": lid})


@bp.post("/api/receiver/scribe/correct")
def scribe_correct():
    """A correction: the whole line ({id, text}), or one word ({id, word, text})."""
    body = request.get_json(silent=True) or {}
    word = body.get("word")
    if not isinstance(body.get("id"), str) or not isinstance(body.get("text"), str) or (
            word is not None and (not isinstance(word, int) or isinstance(word, bool))):
        return fail(400, "receiver.scribe_bad")
    return _scribe("/correct", {"id": body["id"], "text": body["text"][:4000], "word": word})


@bp.get("/api/receiver/scribe/save")
def scribe_save():
    """SAVE: a day's transcript as text (today by default), flags and all."""
    day = request.args.get("day") or datetime.date.today().isoformat()
    if not scribe_store.DAY.match(day):
        return fail(400, "receiver.scribe_bad")
    name = f"scribe-{day}-{datetime.datetime.now():%H%M%S}.txt"        # saved again later: another file
    return Response(scribe_store.saved(scribe_store.Store().lines(day)), mimetype="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.get("/api/receiver/scribe/settings")
def scribe_settings_get():
    return jsonify({"ok": True, "keep_days": scribe_store.keep_days(), "min": scribe_store.MIN_DAYS,
                    "max": scribe_store.MAX_DAYS, "days": scribe_store.Store().days(),
                    "installed": SCRIBE_OPTION in features.installed_now()})


@bp.put("/api/receiver/scribe/settings")
def scribe_settings_put():
    """How long transcripts are kept: Setup's (a station's rule; Romania asks a year)."""
    try:
        scribe_store.set_keep_days(_arg("keep_days"))
    except ValueError:
        return fail(400, "receiver.scribe_keep_days", min=scribe_store.MIN_DAYS, max=scribe_store.MAX_DAYS)
    return jsonify({"ok": True, "keep_days": scribe_store.keep_days()})


@bp.get("/api/receiver/scribe/glossary")
def scribe_glossary_get():
    return jsonify({"ok": True, "terms": scribe_glossary.load(), "max": scribe_glossary.MAX_TERMS})


@bp.put("/api/receiver/scribe/glossary")
def scribe_glossary_put():
    """Setup's list, whole. Protected like Setup (with station access: the master PIN)."""
    terms = (request.get_json(silent=True) or {}).get("terms")
    if not isinstance(terms, list):
        return fail(400, "receiver.scribe_bad")
    try:
        return jsonify({"ok": True, "terms": scribe_glossary.save(terms)})
    except ValueError as exc:
        return fail(400, "receiver.scribe_glossary_bad", term=str(exc), min=scribe_glossary.MIN_LEN,
                    max=scribe_glossary.MAX_LEN)


@bp.post("/api/receiver/scribe/glossary/add")
def scribe_glossary_add():
    """A word's pop-up, "+ GLOSSARY": the word just typed. Protected as the PUT."""
    term = (request.get_json(silent=True) or {}).get("term")
    try:
        return jsonify({"ok": True, "terms": scribe_glossary.add(term if isinstance(term, str) else "")})
    except ValueError as exc:
        return fail(400, "receiver.scribe_glossary_bad", term=str(exc), min=scribe_glossary.MIN_LEN,
                    max=scribe_glossary.MAX_LEN)
