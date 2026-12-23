"""oasis-satellites: listening to a satellite pass (the satellites plugin's
listen option), HTTP on :8092. Runs while an SDR is connected to SATELLITES in
STATION; the radio is opened only while someone listens.

    python3 -m oasis.plugins.satellites.satellites      # what the unit runs

  GET  /status            what it listens to, the Doppler, the trim, the recording, the decoders
  GET  /audio             mono s16le, X-Audio-Rate (as RADIO's :8090)
  GET  /audiospec         the audio's spectrum, 0..3 kHz, NDJSON at 10 a second (the bench's waterfall)
  GET  /sstv.png          the SSTV picture under way, else the last one
  POST /listen {norad, downlink}   /stop   /trim {hz}   /record {on}   /live {kind, on}
                          from this machine only, through oasis-web

What the downlink carries is decoded only while its LIVE is on (decode.py:
packets by direwolf, SSTV pictures), off again at every LISTEN. A recording
that ends is decoded by its own process when the station says so
(settings decode_after: auto). Meteor's LRPT is decoded only from its IQ (the
240 kHz IF, .cs8), recorded by itself once the pass window opens (an SDR
only: a CAT radio gives audio), unless REC is pressed off.

Doppler: ten times a second the range rate from SGP4 (predict.py) moves the
engine's channel to f(1 - rate/c) + trim; inside the window that is the
rotator only, never the dongle. Listening stops by itself at LOS + 10 s (30
minutes with no pass ahead), and so does a recording.
"""
import json
import os
import signal
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from oasis.common import db, flowfile, paths
from oasis.plugins.satellites import decode, decode_file, doppler, listen_api, predict, recordings, roster, settings
from oasis.plugins.satellites import flow as satflow

TRACK_S = 0.1
AFTER_LOS_S = 10
NO_PASS_S = 30 * 60
REC_EARLY_S = 5 * 60              # a recording may start this long before AOS
REC_MAX_S = 30 * 60
PASS_AHEAD_H = 2
AUDIO_CHUNK_TIMEOUT = 1.0
MAX_BODY = 4096
TRIM_FILE = ("satellites", "trim.json")
SPEC_HZ = 3000                    # the waterfall: the audio up to here
SPEC_BINS = 150
SPEC_EVERY_S = 0.1


class Declined(Exception):
    """A request the listener will not do, with a code the page shows."""


class Listener:
    """One radio, one downlink at a time. engine: radio/engine.py's Engine
    (injected, so a test needs no dongle); identity: whose trim this is."""

    def __init__(self, engine, data_dir, identity="", clock=time.time, station=None, decoder=decode.Decoder,
                 sstv=decode.Sstv, spawn=decode_file.spawn):
        self.engine, self.data_dir, self.identity, self.clock = engine, os.fspath(data_dir), identity or "", clock
        self._station = station                 # a test's site; else from state.db at each LISTEN
        self.lock = threading.RLock()
        self.target = None                      # {norad, name, downlink, nominal_hz, mode, sat, site}
        self.pass_ = None
        self.stop_at = None
        self.doppler_hz = 0.0
        self.trim_hz = self._trims().get(self.identity, 0)
        self.writer, self.rec_stop_at, self._rec_sub = None, None, None
        self._rec_unsub = None
        self._rec_off = False                   # REC pressed off while an IQ downlink is heard: no auto-record
        self._make = {"packets": lambda: decoder(self.engine),
                      "sstv": lambda: sstv(self.engine, recordings.pictures(self.data_dir), self._stem, clock=self.clock)}
        self.live = {}                          # kind -> its decoder, while its LIVE is on
        self._spawn = spawn
        self.error = None

    # ── what it is told ──────────────────────────────────────────────────
    def _trims(self):
        try:
            with open(os.path.join(self.data_dir, *TRIM_FILE), encoding="utf-8") as f:
                doc = json.load(f)
            return {k: int(v) for k, v in doc.items()} if isinstance(doc, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _site(self):
        if self._station:
            return self._station
        try:
            conn = db.connect_readonly(os.path.join(self.data_dir, "state.db"))
            try:
                v = db.station_settings(conn)
            finally:
                conn.close()
            return predict.site(float(v["latitude"]), float(v["longitude"]))
        except (sqlite3.Error, OSError, KeyError, TypeError, ValueError):
            raise Declined("no_station") from None

    def listen(self, norad, index):
        doc = roster.load(os.path.join(self.data_dir, "satellites", "roster.json"))
        entry = next((s for s in (doc or {}).get("satellites", []) if s.get("norad") == norad), None)
        if not entry:
            raise Declined("unknown_satellite")
        downs = entry.get("downlinks") or []
        if not isinstance(index, int) or not 0 <= index < len(downs):
            raise Declined("unknown_downlink")
        mode = listen_api.mode_for(downs[index].get("mode"))
        if not mode:
            raise Declined("not_demodulable")
        iq = listen_api.records_iq(downs[index].get("mode"))
        if iq and not hasattr(self.engine, "subscribe_iq"):
            raise Declined("needs_sdr")             # a CAT radio demodulates: no IQ to record
        site, sat = self._site(), predict.satrec(entry)
        now = self.clock()
        ahead = [p for p in predict.passes(sat, site, now, PASS_AHEAD_H, 0.0) if p["los"] > now]
        with self.lock:
            self.stop_recording()
            self._stop_live()
            self.target = {"norad": norad, "name": entry.get("designator") or entry.get("name") or str(norad),
                           "downlink": index, "nominal_hz": int(round(downs[index]["freq_mhz"] * 1e6)),
                           "mode": mode, "sat": sat, "site": site, "downlink_mode": downs[index].get("mode") or "",
                           "decoders": listen_api.decoders(downs[index].get("mode")), "iq": iq}
            self._rec_off = False
            self.pass_ = ahead[0] if ahead else None
            self.stop_at = self.pass_["los"] + AFTER_LOS_S if self.pass_ else now + NO_PASS_S
            self.engine.set_mode(mode)
            self._follow(now)
            self.engine.start()
            self.error = None

    def stop(self):
        with self.lock:
            self.stop_recording()
            self._stop_live()
            self.target, self.pass_, self.stop_at = None, None, None
            self.engine.stop()

    # ── LIVE ─────────────────────────────────────────────────────────────
    def set_live(self, kind, on):
        with self.lock:
            if not self.target:
                raise Declined("not_listening")
            if kind not in self.target["decoders"]:
                raise Declined("not_this_downlink")
            if bool(on) == (kind in self.live):
                return
            if on:
                d = self._make[kind]()
                d.start()
                self.live[kind] = d
            else:
                self.live.pop(kind).stop()

    def _stop_live(self):
        live, self.live = self.live, {}
        for d in live.values():
            d.stop()

    def _stem(self):
        """What a live picture is named after: the recording under way, else the satellite and the time."""
        if self.writer:
            return self.writer.name[:-4]
        return recordings.file_name(self.target["name"] if self.target else "", self.clock())[:-4]

    def set_trim(self, hz):
        hz = int(hz)
        if abs(hz) > listen_api.TRIM_MAX_HZ:
            raise Declined("bad_trim")
        with self.lock:
            self.trim_hz = hz
            trims = self._trims()
            trims[self.identity] = hz
            path = os.path.join(self.data_dir, *TRIM_FILE)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(trims, f)
            os.replace(tmp, path)
            if self.target:
                self._follow(self.clock())

    # ── recording ────────────────────────────────────────────────────────
    def record(self, on):
        with self.lock:
            if self.target and self.target.get("iq"):
                self._rec_off = not on
            if not on:
                return self.stop_recording()
            if self.writer:
                return None
            now, p = self.clock(), self.pass_
            if not self.target:
                raise Declined("not_listening")
            if not p or not p["aos"] - REC_EARLY_S <= now <= p["los"]:
                raise Declined("no_pass_now")
            folder = recordings.folder(self.data_dir)
            os.makedirs(folder, exist_ok=True)
            if not recordings.room(folder):
                raise Declined("disk_full")
            t = self.target
            meta = {"norad": t["norad"], "name": t["name"], "mode": t["mode"], "downlink": t["downlink"],
                    "downlink_mode": t["downlink_mode"], "freq_hz": t["nominal_hz"], "trim_hz": self.trim_hz,
                    "aos": p["aos"], "los": p["los"]}
            name = recordings.file_name(t["name"], now)
            if t.get("iq"):
                self.writer = recordings.IqWriter(folder, name[:-4] + "." + listen_api.IQ_FORMAT,
                                                  self.engine.chain.channel_rate, meta, clock=self.clock)
                self._rec_sub, self._rec_unsub = self.engine.subscribe_iq(), self.engine.unsubscribe_iq
            else:
                self.writer = recordings.Writer(folder, name, self.engine.chain.audio_rate, meta, clock=self.clock)
                self._rec_sub, self._rec_unsub = self.engine.subscribe(), self.engine.unsubscribe
            self.rec_stop_at = min(p["los"] + AFTER_LOS_S, now + REC_MAX_S)
            threading.Thread(target=self._record_loop, args=(self._rec_sub, self.writer), name="sat-rec", daemon=True).start()
            return None

    def _record_loop(self, sub, writer):
        while True:
            with self.lock:
                if self.writer is not writer:
                    return
            item = sub.get(timeout=AUDIO_CHUNK_TIMEOUT)
            if item is None:
                continue
            rate, block = item
            if rate != writer.rate:
                continue                        # a mode change mid-recording: not this file's rate
            if isinstance(writer, recordings.IqWriter):
                with self.lock:
                    if self.writer is writer:
                        writer.write(block)
                continue
            import numpy as np                  # the daemon's; never oasis-web's
            with self.lock:
                if self.writer is writer:
                    writer.write(np.clip(block * 32767.0, -32768, 32767).astype("<i2").tobytes())

    def stop_recording(self):
        with self.lock:
            w, sub, unsub = self.writer, self._rec_sub, self._rec_unsub
            self.writer, self._rec_sub, self._rec_unsub, self.rec_stop_at = None, None, None, None
        if sub is not None:
            unsub(sub)
        if w is not None:
            w.close()
            recordings.prune(recordings.folder(self.data_dir))
            auto = settings.load(os.path.join(self.data_dir, "satellites", settings.FILE))["decode_after"] == "auto"
            if auto and decode_file.kinds_for(w.meta):
                try:
                    self._spawn(w.name)
                except OSError:
                    pass                        # DECODE by hand still can

    # ── following the satellite ──────────────────────────────────────────
    def _follow(self, now):
        t = self.target
        rate = doppler.range_rate(t["sat"], t["site"], now)
        if rate is None:
            return
        heard = doppler.heard_hz(t["nominal_hz"], rate)
        self.doppler_hz = heard - t["nominal_hz"]
        want = int(round(heard + self.trim_hz))
        if want != self.engine.tuned_hz:
            self.engine.tune(want)

    def tick(self):
        """One look: follow the Doppler, end what has run its time."""
        now = self.clock()
        with self.lock:
            if not self.target:
                return
            if self.rec_stop_at and now >= self.rec_stop_at:
                self.stop_recording()
                self._rec_off = True            # the pass is recorded: never a second file for it
            p = self.pass_
            if (self.target.get("iq") and not self.writer and not self._rec_off and p
                    and p["aos"] - REC_EARLY_S <= now <= p["los"]):
                try:
                    self.record(True)
                except (Declined, OSError) as exc:
                    self.error, self._rec_off = str(exc), True     # said once, never retried each tick
            if now >= self.stop_at:
                self.stop()
                return
            try:
                self._follow(now)
            except ValueError as exc:            # out of the tuner's range
                self.error = str(exc)

    def status(self):
        with self.lock:
            t, p, eng = self.target, self.pass_, self.engine.status()
            return {"ok": True, "listening": bool(t),
                    "norad": t and t["norad"], "name": t and t["name"], "downlink": t and t["downlink"],
                    "mode": t and t["mode"], "downlink_mode": t and t["downlink_mode"], "nominal_hz": t and t["nominal_hz"],
                    "doppler_hz": round(self.doppler_hz) if t else None, "trim_hz": self.trim_hz,
                    "tuned_hz": eng["tuned_hz"] if t else None, "channel_dbfs": eng["channel_dbfs"],
                    "signal": eng.get("signal"), "radio": eng.get("radio"),
                    "aos": p and p["aos"], "los": p and p["los"], "stop_at": self.stop_at,
                    "recording": ({"file": self.writer.name, "seconds": round(self.writer.seconds, 1),
                                   "iq": isinstance(self.writer, recordings.IqWriter)} if self.writer else None),
                    "decoders": t["decoders"] if t else [], "live": sorted(self.live),
                    "decode": self.live["packets"].status() if "packets" in self.live else None,
                    "sstv": self.live["sstv"].status() if "sstv" in self.live else None,
                    "source": eng["source"], "serial": eng["serial"], "audio_rate": eng["audio_rate"],
                    "stalled": eng["stalled"], "data_seen": eng["data_seen"],
                    "last_error": self.error or eng["last_error"], "config_errors": eng["config_errors"]}


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-satellites/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        """Quiet: every audio chunk would be a line."""

    def _cors(self):
        """Reads only, and only for this very host's pages (another port of it)."""
        origin = self.headers.get("Origin")
        try:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            other = urlparse(origin).hostname if origin else None
        except ValueError:
            other = None
        if other and host and other == host:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/", "/status"):
            return self._json(self.server.listener.status())
        if path == "/audio":
            return self._audio()
        if path == "/audiospec":
            return self._audiospec()
        if path == "/sstv.png":
            return self._sstv_png()
        return self._json({"ok": False, "code": "not_found"}, 404)

    def _sstv_png(self):
        d = self.server.listener.live.get("sstv")
        data = d.png() if d else None
        if not data:
            return self._json({"ok": False, "code": "not_found"}, 404)
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "image/png")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _audiospec(self):
        """The audio's spectrum up to SPEC_HZ, SPEC_BINS dB values a line, every SPEC_EVERY_S."""
        import numpy as np
        eng = self.server.listener.engine
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        sub = eng.subscribe()
        buf, rate, due = np.zeros(0, np.float32), None, 0.0
        try:
            while not self.server.stopping:
                item = sub.get(timeout=AUDIO_CHUNK_TIMEOUT)
                if item is None:
                    continue
                block_rate, audio = item
                if block_rate != rate:
                    rate, buf = block_rate, np.zeros(0, np.float32)
                n = 1 << int(np.log2(rate / 12))          # ~85 ms: 4096 at 48 kHz
                buf = np.concatenate([buf, audio.astype(np.float32)])[-n:]
                now = time.monotonic()
                if buf.size < n or now < due:
                    continue
                due = now + SPEC_EVERY_S
                mag = np.abs(np.fft.rfft(buf * np.hanning(n)))
                top = int(SPEC_HZ * n / rate)
                bins = np.maximum.reduceat(mag[:top + 1], np.linspace(0, top, SPEC_BINS, endpoint=False).astype(int))
                db = np.clip(20 * np.log10(bins / n + 1e-9), -120, 0)
                self._chunk((json.dumps({"hz": SPEC_HZ, "bins": [int(v) for v in db]}) + "\n").encode())
            self._chunk(b"")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            eng.unsubscribe(sub)

    def _audio(self):
        import numpy as np
        eng = self.server.listener.engine
        rate = eng.chain.audio_rate
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "audio/L16")
        self.send_header("X-Audio-Rate", str(rate))
        self.send_header("Access-Control-Expose-Headers", "X-Audio-Rate")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        sub = eng.subscribe()
        try:
            while not self.server.stopping:
                item = sub.get(timeout=AUDIO_CHUNK_TIMEOUT)
                if item is None:                 # silence keeps the browser's clock running
                    self._chunk(np.zeros(rate // 10, dtype="<i2").tobytes())
                    continue
                block_rate, audio = item
                if block_rate != rate:
                    break                        # the mode changed: the page dials again
                self._chunk(np.clip(audio * 32767.0, -32768, 32767).astype("<i2").tobytes())
            self._chunk(b"")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            eng.unsubscribe(sub)

    def _chunk(self, payload):
        self.wfile.write(b"%X\r\n" % len(payload) + payload + b"\r\n")
        self.wfile.flush()

    def do_POST(self):  # noqa: N802
        if not listen_api.is_local(self.client_address[0]) or self.headers.get("Origin"):
            return self._json({"ok": False, "code": "forbidden"}, 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if 0 < n <= MAX_BODY else {}
        except (ValueError, OSError):
            body = {}
        path = urlparse(self.path).path.rstrip("/")
        li = self.server.listener
        try:
            if path == "/listen":
                li.listen(int(body["norad"]), int(body["downlink"]))
            elif path == "/stop":
                li.stop()
            elif path == "/trim":
                li.set_trim(int(body["hz"]))
            elif path == "/record":
                li.record(bool(body.get("on")))
            elif path == "/live":
                li.set_live(str(body["kind"]), bool(body.get("on")))
            else:
                return self._json({"ok": False, "code": "not_found"}, 404)
        except Declined as exc:
            return self._json({"ok": False, "code": str(exc)}, 409)
        except (KeyError, TypeError, ValueError):
            return self._json({"ok": False, "code": "bad_request"}, 400)
        return self._json(li.status())


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, listener, addr=(listen_api.BIND, listen_api.PORT)):
        super().__init__(addr, Handler)
        self.listener = listener
        self.stopping = False


def main():
    try:
        import numpy                                              # noqa: F401
    except ImportError:
        print("oasis-satellites: numpy is missing (python3-numpy); reinstall the listen option", file=sys.stderr)
        return 1
    env = os.environ
    try:
        if (env.get("SOURCE") or "rtl") == "cat":
            eng, name, nominal, count = _cat_source(env.get("DEVICE") or "")
        else:
            eng, name, nominal, count = _sdr_source(env)
    except (ValueError, sqlite3.Error, OSError) as exc:
        print(f"oasis-satellites: {exc}", file=sys.stderr)
        return 2
    listener = Listener(eng, paths.data_dir(), identity=name)
    srv = Server(listener)
    threading.Thread(target=srv.serve_forever, name="sat-http", daemon=True).start()
    stop = threading.Event()
    # Idle between passes (no radio asked for anything): no flow, never SILENT.
    flowfile.Writer(satflow.PATH, lambda: count() if listener.target else None, device=name,
                    nominal=nominal).start(stop)
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    print(f"oasis-satellites: {listen_api.BIND}:{listen_api.PORT} source={name}", flush=True)
    while not stop.wait(TRACK_S):
        listener.tick()
    listener.stop()
    srv.stopping = True
    srv.shutdown()
    return 0


def _sdr_source(env):
    """(engine, name, nominal rate, samples read) of an RTL-SDR or the Pluto."""
    from oasis.plugins.radio import engine as rxe
    from oasis.plugins.radio import sources as rxs
    serial, gain, ppm = env.get("SERIAL") or None, env.get("GAIN") or "auto", int(env.get("PPM") or 0)
    src = rxs.source_for(env.get("SOURCE") or "rtl", serial=serial, gain=gain, ppm=ppm, rx=env.get("RX") or 1)
    eng = rxe.Engine(source=src, serial=serial, center_hz=145_800_000, mode="NFM", gain=gain, ppm=ppm)
    return eng, serial or src.name, lambda: eng.sample_rate, lambda: eng.blocks * rxe.BLOCK_SAMPLES


def _cat_source(device):
    """(radio, name, nominal rate, samples heard) of a CAT radio: it demodulates, OASIS retunes it."""
    from oasis.plugins.satellites import catradio
    conn = db.connect_readonly(os.path.join(paths.data_dir(), "state.db"))
    try:
        radio = catradio.for_device(conn, device)
    finally:
        conn.close()
    return radio, radio.serial, catradio.RATE, lambda: radio.blocks


if __name__ == "__main__":
    sys.exit(main())
