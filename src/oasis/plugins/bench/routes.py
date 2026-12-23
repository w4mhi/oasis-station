"""BENCH's routes. The run itself lives in oasis-bench: start/stop/set/keepalive
are forwarded to it over oasis-state. Saved sweeps, A/B compare and TUNE records
are files read here, and APPLY writes an SDR's settings through oasis-state: BENCH is
the one place they are set, free or in use (the reconciler restarts its service).
Stdlib only (this runs in the web server)."""
import json
import sqlite3

from flask import Blueprint, Response, jsonify, request

from oasis.common import channels, db, paths, sdr, station
from oasis.plugins.bench import calibrate, plutosweep, store, sweep, tune, tuners
from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("bench", __name__)

PPM_RANGE = (-200, 200)


def _body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _call(name, args):
    """(result, None) or (None, the reply that says why not)."""
    try:
        return client.call(name, args), None
    except client.StateUnavailable:
        return None, fail(503, "bench.bus_down")
    except client.StateRefused as exc:
        if exc.code in ("state.no_provider", "state.unknown_call"):
            return None, fail(409, "bench.not_running")
        return None, refused(exc, 409)


def _plugged():
    try:
        return sdr.enumerate_devices()
    except OSError:
        return []                       # no librtlsdr: nothing is plugged


def _words():
    try:
        return sdr.usb_words()
    except OSError:
        return {}


def _settings():
    """The station's settings, or the template's defaults when state.db can't be read."""
    defaults = station.defaults()
    try:
        if not paths.state_db_path().exists():
            return defaults
        conn = db.connect()
        try:
            return db.station_settings(conn)
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return defaults            # an unreadable state.db must not take the whole panel down


def _channels():
    """The APRS channels in Hz: the FEED's frequency first, then the station's
    country's region, then the rest of configuration/core/channels.json, once each."""
    s = _settings()
    try:
        feed = int(round(float(s.get("aprs_frequency")) * 1e6))
    except (ValueError, TypeError, OverflowError):
        feed = int(round(float(station.defaults()["aprs_frequency"]) * 1e6))
    out = [feed]
    for ch in channels.ordered(s.get("country")):
        hz = int(round(ch["mhz"] * 1e6))
        if hz not in out:
            out.append(hz)
    return out


def _marks(lo_hz, hi_hz, settings):
    """What the antenna sweep marks between lo and hi: APRS at the FEED's frequency,
    then configuration/core/channels.json's "user" points for the station's country."""
    out = []
    try:
        feed = int(round(float(settings.get("aprs_frequency")) * 1e6))
    except (TypeError, ValueError, OverflowError):
        feed = None
    if feed and lo_hz <= feed <= hi_hz:
        out.append({"hz": feed, "name": "APRS", "bw_hz": 15000})
    return out + [m for m in channels.points(settings.get("country"), lo_hz, hi_hz) if m["hz"] != feed]


def _presets(settings):
    return [dict(p, marks=_marks(p["lo_hz"], p["hi_hz"], settings)) for p in sweep.PRESETS]


@bp.get("/api/bench")
def state():
    rows, why = _call("devices", {})
    if why:
        return why
    chans = _channels()
    return jsonify({"ok": True, "tuners": tuners.split(rows, _plugged(), _words()), "presets": _presets(_settings()),
                    "gains": sweep.GAIN_CHOICES, "tune_gains": tune.GAINS, "dwells": sweep.DWELL_CHOICES,
                    "tune_ppms": tune.PPMS, "tune_firs": tune.FIR_CHOICES, "tune_vols": tune.VOL_CHOICES, "steps_s": list(tune.STEP_CHOICES),
                    "step_s": tune.STEP_S, "decoder": tune.decoder(), "channels": chans,
                    "channel_names": {str(hz): channels.name(hz / 1e6) for hz in chans},
                    "listen_only": sorted(channels.listen_only_hz()),
                    "plan": [list(step) for step in tune.plan()],
                    # The Pluto's own choices; it has no FIR stage.
                    "pluto": {"gains": plutosweep.GAIN_CHOICES, "gain": plutosweep.DEFAULT_GAIN,
                              "tune_gains": tune.PLUTO_GAINS, "plan": [list(step) for step in tune.plan(tune.PLUTO_GAINS, None, [], [])]},
                    "cal": {"seconds": calibrate.SECONDS, "bw": calibrate.BW_RANGE,
                            "references": channels.references(_settings().get("country"))}})


def _forward(call):
    result, why = _call(call, _body())
    return why or jsonify({"ok": True, **result})


@bp.post("/api/bench/start")
def start():
    body = _body()
    if body.get("tool") == "tune" and body.get("mode") == "sweep" and body.get("freq_hz") in channels.listen_only_hz():
        return fail(409, "bench.listen_only")         # a pass is too short to rank settings; Doppler reads as ppm
    return _forward("bench.start")


@bp.post("/api/bench/stop")
def stop():
    return _forward("bench.stop")


@bp.post("/api/bench/set")
def set_():
    return _forward("bench.set")


@bp.post("/api/bench/identify")
def identify():
    # A free RTL-SDR's tuner chip read and kept (oasis-bench opens it for a moment).
    return _forward("bench.identify")


@bp.post("/api/bench/keepalive")
def keepalive():
    return _forward("bench.keepalive")


# ---- saved sweeps

@bp.get("/api/bench/sweeps")
def sweeps():
    return jsonify({"ok": True, "sweeps": store.sweeps()})


@bp.get("/api/bench/sweeps/<sid>")
def one_sweep(sid):
    doc = store.sweep(sid)
    if not doc:
        return fail(404, "bench.no_sweep")
    hi = doc.get("hi_hz") or doc["lo_hz"] + doc["step_hz"] * (len(doc.get("bins") or []) - 1)
    return jsonify({"ok": True, "sweep": dict(doc, peaks=sweep.peaks(doc), marks=_marks(doc["lo_hz"], hi, _settings()))})


@bp.post("/api/bench/sweeps/<sid>/label")
def label(sid):
    text = _body().get("label", "")
    if not isinstance(text, str):
        return fail(400, "bench.bad_label")
    return jsonify({"ok": True}) if store.relabel(sid, text) else fail(404, "bench.no_sweep")


@bp.post("/api/bench/sweeps/<sid>/delete")
def delete_sweep(sid):
    return jsonify({"ok": True}) if store.delete_sweep(sid) else fail(404, "bench.no_sweep")


@bp.get("/api/bench/compare")
def compare():
    a, b = store.sweep(request.args.get("a", "")), store.sweep(request.args.get("b", ""))
    if not a or not b:
        return fail(404, "bench.no_sweep")
    hi = a.get("hi_hz") or a["lo_hz"] + a["step_hz"] * (len(a.get("bins") or []) - 1)
    marks = _marks(a["lo_hz"], hi, _settings())                  # any range, a preset's or a custom one
    return jsonify(dict(sweep.compare(a, b, marks=marks), marks=marks))


# ---- TUNE records

_FIELDS = {"at": "bench.field.at", "decoder": "bench.field.decoder", "environment": "bench.field.environment",
           "fir": "bench.field.fir", "freq_hz": "bench.field.freq_hz", "gain": "bench.field.gain",
           "label": "bench.field.label", "level": "bench.field.level", "model": "bench.field.model",
           "per_min": "bench.field.per_min", "ppm": "bench.field.ppm", "record": "bench.field.record",
           "serial": "bench.field.serial", "vol": "bench.field.vol"}


def _bad_record(exc):
    """store's ValueError as the reply: "records" is the file, "oasis_bench" the import's shape, else a field."""
    why = str(exc)
    if why == "records":
        return fail(409, "bench.records_file")
    if why == "oasis_bench":
        return fail(400, "bench.bad_import")
    return fail(400, "bench.bad_record", field_text=_FIELDS.get(why, "bench.field.record"))


@bp.get("/api/bench/records")
def records():
    return jsonify({"ok": True, "records": store.records()})


@bp.post("/api/bench/records")
def save_record():
    try:
        return jsonify({"ok": True, "record": store.save_record(_body())})
    except ValueError as exc:
        return _bad_record(exc)


@bp.post("/api/bench/records/<rid>/delete")
def delete_record(rid):
    try:
        found = store.delete_record(rid)
    except ValueError as exc:
        return _bad_record(exc)
    return jsonify({"ok": True}) if found else fail(404, "bench.no_record")


@bp.get("/api/bench/records/export")
def export():
    return Response(json.dumps(store.export(), indent=2), mimetype="application/json",
                    headers={"Content-Disposition": 'attachment; filename="oasis-bench-records.json"'})


@bp.post("/api/bench/records/import")
def import_records():
    try:
        return jsonify({"ok": True, "imported": store.import_(request.get_json(silent=True))})
    except ValueError as exc:
        return _bad_record(exc)


# ---- APPLY

def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


@bp.post("/api/bench/apply")
def apply():
    body = _body()
    serial, gain, ppm = body.get("serial"), body.get("gain"), body.get("ppm")
    # FEED's other two, the SDR's too (an older page sends neither): FIR None is OFF.
    extra = {}
    if "fir" in body:
        fir = body["fir"]
        if fir is not None and (not isinstance(fir, int) or isinstance(fir, bool) or not 0 <= fir <= 9):
            return fail(400, "bench.bad_param", param_text="bench.param.fir")
        extra["fir"] = "off" if fir is None else str(fir)
    if "vol" in body:
        vol = body["vol"]
        if not _is_number(vol) or not 0.05 <= vol <= 8.0:
            return fail(400, "bench.bad_param", param_text="bench.param.vol")
        extra["vol"] = round(float(vol), 2)
    if not isinstance(ppm, int) or isinstance(ppm, bool) or not PPM_RANGE[0] <= ppm <= PPM_RANGE[1]:
        return fail(400, "bench.bad_param", param_text="bench.param.ppm")
    rows, why = _call("devices", {})
    if why:
        return why
    split = tuners.split(rows, _plugged())
    dongle = next((t for t in split["free"] + split["held"] if t["serial"] == serial), None)
    if dongle is None:
        return fail(404, "bench.unknown_dongle", serial=serial)
    if dongle["kind"] == "pluto":
        # Gain and ppm only: the Pluto has no FIR and no volume.
        if gain != "auto" and (not _is_number(gain) or gain not in tune.PLUTO_GAINS):
            return fail(400, "bench.bad_param", param_text="bench.param.gain")
        params = {"gain": gain if gain == "auto" else str(int(gain)), "ppm": ppm}
        if "rx" in body:                # the receive port; absent keeps the stored one
            if body["rx"] not in (1, 2):
                return fail(400, "bench.bad_param", param_text="bench.param.rx")
            params["rx"] = str(body["rx"])
        result, why = _call("set_params", {"device": dongle["device"], "params": params})
        return why or jsonify({"ok": True, "params": result})
    if gain != "auto" and (not _is_number(gain) or gain != tune.snap_gain(gain)):
        return fail(400, "bench.bad_param", param_text="bench.param.gain")
    gain = gain if gain == "auto" else f"{gain:.1f}"
    result, why = _call("set_params", {"device": dongle["device"], "params": {"gain": gain, "ppm": ppm, **extra}})
    return why or jsonify({"ok": True, "params": result})
