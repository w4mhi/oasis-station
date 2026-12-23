"""The receiver's own HTTP surface: a stdlib ThreadingHTTPServer on 0.0.0.0:8090.

The browser fetches the two streams (chunked NDJSON spectrum, raw L16 audio)
directly from here, so they never hold Flask's few threads; _same_host_origin()
limits who may read them. Control POSTs come only from Flask, server-to-server.
The daemon owns the spectrum frame rate and samples the engine's latest frame
on its own clock, since librtlsdr delivers blocks in bursts.
"""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from oasis.plugins.radio import chain, levels
from oasis.plugins.receiver import channel_audio
from oasis.plugins.receiver import last_station
from oasis.plugins.receiver import memories as rxm
from oasis.plugins.receiver import activity as activity_mod
from oasis.plugins.receiver import monitor as monitor_mod
from oasis.plugins.receiver import settings as rx_settings
from oasis.plugins.receiver import summary as summary_mod

import numpy as np

# Defined in ports.py so routes.py can read them without importing numpy.
# Re-exported for `rxd.API_PORT`.
from oasis.plugins.receiver.ports import API_PORT, BIND, is_local      # noqa: F401

SPECTRUM_BINS = 512        # what the card draws; 4096 would be 8x the bytes for
                           # detail no one can see on a 1686px canvas
# Ten because ten is what the radio delivers: librtlsdr hands spectra over in
# bursts of two ~110 ms apart (~9 distinct per second). 100 ms coalesces each
# burst into one evenly spaced frame; asking for 15 gave an uneven 11, which
# looks worse on a scrolling display.
SPECTRUM_FPS = 10
AUDIO_CHUNK_TIMEOUT = 1.0
MONITOR_FPS = 4             # MONITOR's levels; a second closed goes with the next frame
HEARD_MAX = 60              # HEARD's rows on the stream, the newest (the list keeps up to 200)
MEMORIES_EVERY_S = 5        # the memories re-read (by the file's time) for MONITOR's channels
MAX_BODY = 64 * 1024


def _reduce(bins, out_n):
    """Fold an FFT down to the display width by taking the MAXIMUM of each group.

    Maximum, not mean: averaging buries a one-bin carrier in the noise floor.
    """
    n = bins.size
    if out_n >= n:
        return bins
    group = n // out_n
    return bins[:group * out_n].reshape(out_n, group).max(axis=1)


def _remember(eng, repo_root):
    """Write down where the radio is now, so a restart comes back here.

    Read off the engine after the call, so a clamped or refused tune is not
    remembered. One write per operator action; a continuous tuning gesture
    would need rate-limiting here. Never raises.
    """
    # No root, no write: without one the daemon does not know which station it is.
    if not repo_root:
        return
    try:
        last_station.remember(eng.tuned_hz, eng.chain.mode, repo_root)
    except Exception:                                       # noqa: BLE001
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-receiver/1.0"
    protocol_version = "HTTP/1.1"

    # ── plumbing ─────────────────────────────────────────────────────────
    @property
    def engine(self):
        return self.server.engine

    def log_message(self, fmt, *args):
        """Silence: every audio chunk would otherwise be a log line."""

    def _same_host_origin(self):
        """The request's Origin if it is this very box, else None.

        Never a wildcard: the grant allows another port of this host (the
        dashboard) and nothing else.
        """
        origin = self.headers.get("Origin")
        if not origin:
            return None
        try:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            other = urlparse(origin).hostname
        except ValueError:
            return None
        return origin if (other and host and other == host) else None

    def _cors(self):
        """Grant the read to this station's own dashboard. READS ONLY."""
        origin = self._same_host_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
        # Vary regardless: the answer depends on Origin even when refused.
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

    def _status(self):
        """The engine's status, as is."""
        return self.engine.status()

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0 or length > MAX_BODY:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, OSError):
            return {}

    # ── GET ──────────────────────────────────────────────────────────────
    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/", "/status"):
            return self._json(self._status())
        if path == "/spectrum":
            return self._stream_spectrum()
        if path == "/audio":
            return self._stream_audio()
        if path == "/channel-audio":
            return self._channel_audio()
        if path == "/monitor":
            return self._stream_monitor()
        if path == "/activity":
            eng = self.engine
            return self._json({"center_hz": eng.center_hz, "span_hz": eng.sample_rate,
                               "signals": self.server.activity.list()})
        self._json({"error": "not found", "path": path}, 404)

    def _stream_spectrum(self):
        """Newline-delimited JSON frames at SPECTRUM_FPS (~2.5 KB a frame)."""
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        # A deadline, not a sleep after the work, and measured from the EMIT,
        # not the previous deadline: a deadline already in the past lets a
        # burst's second spectrum out 10 ms behind the first, which stutters.
        period = 1.0 / SPECTRUM_FPS
        slice_s = period / 8.0
        not_before = 0.0
        last_seq = -1
        try:
            while not self.server.stopping:
                eng = self.engine
                if time.monotonic() >= not_before and eng.spectrum_seq != last_seq:
                    last_seq = eng.spectrum_seq
                    st = eng.status()
                    bins = _reduce(np.asarray(eng.spectrum), SPECTRUM_BINS)
                    frame = {
                        "seq": last_seq,
                        "center_hz": st["center_hz"],
                        "tuned_hz": st["tuned_hz"],
                        "span_hz": st["sample_rate"],
                        "mode": st["mode"],
                        "channel_dbfs": st["channel_dbfs"],
                        "squelch_dbfs": st["squelch_dbfs"],
                        "squelch_open": st["squelch_open"],
                        "over_db": st["over_db"],
                        "floor_db": st["floor_db"],              # the noise, in the bins' units: the scope's 0 dB
                        "input_dbfs": st["input_dbfs"],
                        "input_clip_pct": st["input_clip_pct"],
                        "gain_db": st["gain_db"],
                        "stalled": st["stalled"],
                        "rds": st["rds"],
                        "bins": [int(round(v)) for v in bins],
                    }
                    self._write_chunk((json.dumps(frame) + "\n").encode("utf-8"))
                    # From the emit; see above.
                    not_before = time.monotonic() + period
                time.sleep(slice_s)
            self._write_chunk(b"")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass                       # the tab closed; that is not an error

    def _stream_monitor(self):
        """MONITOR (monitor.py), NDJSON: first the last HISTORY_S seconds and the
        marks, then MONITOR_FPS frames a second: the levels now, the squelch,
        the marks, and the seconds closed since the last frame."""
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        srv, mon = self.server, self.server.monitor
        discover = parse_qs(urlparse(self.path).query).get("channels") == ["1"]
        previous = None
        try:
            history = mon.seconds(fm=discover)
            last = history[-1][0] if history else None
            self._write_chunk((json.dumps({"history": history, "marks": srv.marks, "scan": srv.scan,
                                           "sql_db": self.engine.squelch_db,
                                           "heard": srv.activity.list()[:HEARD_MAX]}) + "\n").encode("utf-8"))
            n = 0
            while not srv.stopping:
                time.sleep(1.0 / MONITOR_FPS)
                new = mon.seconds(last, fm=discover)
                if new:
                    last = new[-1][0]
                frame = {"levels": {str(hz): db for hz, db in mon.levels(fm=discover).items()},
                         "over_db": self.engine.over_db and round(float(self.engine.over_db), 1),
                         "sql_db": self.engine.squelch_db, "marks": srv.marks, "scan": srv.scan, "seconds": new}
                if discover:
                    frame["time"] = int(time.time())
                    state = self.engine.wideband_state()
                    current = state, srv.banks, srv.scan
                    if current != previous:
                        frame["channels"] = list(srv.channels.rows(state).values())
                        frame["available"] = bool(state)
                        previous = current
                n += 1
                if n % MONITOR_FPS == 0:           # HEARD once a second
                    frame["heard"] = srv.activity.list()[:HEARD_MAX]
                self._write_chunk((json.dumps(frame) + "\n").encode("utf-8"))
            self._write_chunk(b"")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _channel_audio(self):
        if self.headers.get("Origin") and not self._same_host_origin():
            return self._json({"error": "origin"}, 403)
        channels = self.server.channels
        try:
            params = parse_qs(urlparse(self.path).query, strict_parsing=True, max_num_fields=2)
            key = int(params["hz"][0]), params["mode"][0]
            sub = channels.subscribe(key)
        except (ValueError, KeyError):
            return self._json({"error": "unavailable channel"}, 400)
        except OverflowError:
            return self._json({"error": "channel capacity"}, 503)
        try:
            self.connection.settimeout(3)
            self._stream_audio(key, sub)
        finally:
            channels.unsubscribe(key, sub)
            self.close_connection = True

    def _stream_audio(self, key=None, sub=None):
        """Raw mono s16le at the mode's audio rate. No codec: 96 KB/s at most.

        The rate is in a header and cannot change mid-stream; a mode change
        ends the stream and the client redials.
        """
        rate = chain.mode_info(key[1])["audio_rate"] if key else self.engine.chain.audio_rate
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "audio/L16")
        self.send_header("X-Audio-Rate", str(rate))
        # The rate must be readable cross-origin or the page cannot know it.
        self.send_header("Access-Control-Expose-Headers", "X-Audio-Rate")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        if not key:
            sub = self.engine.subscribe()
        try:
            while not self.server.stopping:
                item = sub.get(timeout=0.25 if key else AUDIO_CHUNK_TIMEOUT)
                if key and not self.server.channels.valid(key, sub):
                    break
                if key and item is None:
                    continue
                if item is None:
                    # Silence, never an empty chunk: zero length ends a chunked
                    # stream. Silence also keeps the browser's clock running.
                    self._write_chunk(np.zeros(rate // 10, dtype="<i2").tobytes())
                    continue
                block_rate, audio = item
                if block_rate != rate:
                    break                    # mode changed: let the client redial
                pcm = np.clip(audio * 32767.0, -32768, 32767).astype("<i2")
                self._write_chunk(pcm.tobytes())
            self._write_chunk(b"")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            if not key:
                self.engine.unsubscribe(sub)

    def _write_chunk(self, payload):
        self.wfile.write(b"%X\r\n" % len(payload) + payload + b"\r\n")
        self.wfile.flush()

    # ── POST ─────────────────────────────────────────────────────────────
    def do_POST(self):
        # Control is oasis-web's: from this machine only, and never a browser (a
        # text/plain POST needs no preflight, so any website could retune the
        # receiver). oasis-web's proxied calls come from loopback with no Origin.
        if not is_local(self.client_address[0]) or self.headers.get("Origin"):
            return self._json({"ok": False, "error": "control goes through the "
                               "station's own API, not this port"}, 403)
        path = urlparse(self.path).path.rstrip("/") or "/"
        body = self._read_json()
        eng = self.engine
        try:
            if path == "/tune":
                retuned = eng.tune(int(body["hz"]))
                _remember(eng, getattr(self.server, 'repo_root', None))
                return self._json({"ok": True, "retuned": retuned,
                                   **eng.status()})
            if path == "/mode":
                eng.set_mode(str(body["mode"]))
                _remember(eng, getattr(self.server, 'repo_root', None))
                return self._json({"ok": True, **eng.status()})
            if path == "/gain":
                eng.set_gain(str(body.get("gain", "auto")))
                return self._json({"ok": True, **eng.status()})
            if path == "/span":
                # An illegal rate raises ValueError -> 400 naming the legal set.
                changed = eng.set_sample_rate(int(body["hz"]))
                return self._json({"ok": True, "changed": changed,
                                   **eng.status()})
            if path == "/window":
                # The lower edge; outside the radio's reach raises ValueError -> 400.
                changed = eng.set_window(int(body["lo_hz"]))
                _remember(eng, getattr(self.server, 'repo_root', None))
                return self._json({"ok": True, "changed": changed,
                                   **eng.status()})
            if path == "/deemphasis":
                eng.set_deemphasis(bool(body["on"]))
                return self._json({"ok": True, **eng.status()})
            if path == "/squelch":
                db = body["db"]
                if not rx_settings.valid_db(db):
                    raise ValueError(f"squelch {db!r}: 0..{rx_settings.SQL_MAX_DB} dB in steps of {rx_settings.SQL_STEP_DB}")
                eng.set_squelch_db(db)
                rx_settings.save(self.server.repo_root, squelch_db=db)       # remembered across restarts
                return self._json({"ok": True, **eng.status()})
            if path == "/marks":
                marks = rx_settings.clean_marks(body["marks"])
                if marks is None:
                    raise ValueError("marks: a list of frequencies in Hz")
                self.server.marks = rx_settings.save(self.server.repo_root, marks=marks)["marks"]
                return self._json({"ok": True, "marks": self.server.marks})
            if path == "/scan/choices":
                scan = rx_settings.clean_scan(body["kept"], body["ignored"])
                if scan is None:
                    raise ValueError(f"scan: kept, {rx_settings.MAX_MARKS} Hz at most; ignored, [{{hz, ringed}}]")
                saved = rx_settings.save(self.server.repo_root, scan_kept=scan[0], scan_ignored=scan[1])
                self.server.set_scan(saved["scan_kept"], saved["scan_ignored"])
                return self._json({"ok": True, "scan": self.server.scan})
            if path == "/activity/clear":
                self.server.activity.clear()
                return self._json({"ok": True})
            if path == "/start":
                eng.start()
                return self._json({"ok": True, **eng.status()})
            if path == "/stop":
                eng.stop()
                return self._json({"ok": True, **eng.status()})
        except (KeyError, TypeError):
            # A malformed body is a client fault: 400.
            return self._json({"ok": False, "error": f"bad body for {path}"}, 400)
        except (ValueError, KeyError) as exc:
            return self._json({"ok": False, "error": str(exc)}, 400)
        self._json({"ok": False, "error": "not found", "path": path}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, engine, addr=(BIND, API_PORT), repo_root=None):
        super().__init__(addr, Handler)
        self.engine = engine
        self.stopping = False
        # Which station this is; without it the dial is not recorded.
        self.repo_root = repo_root
        # The squelch and MONITOR's marks, as the station left them.
        saved = rx_settings.load(repo_root)
        engine.set_squelch_db(saved["squelch_db"])
        self.marks = saved["marks"]
        # MONITOR: every memory inside the window, fed from each block's spectrum.
        self.monitor = monitor_mod.Monitor()
        # ACTIVITY: whoever transmits anywhere in the window, on the same measure.
        self.activity = activity_mod.Activity()
        # The kiosk's card: the dial at a glance, published every few seconds (summary.py).
        self.summary = summary_mod.Summary()
        self.banks = {}
        self.channels = channel_audio.Channels(self)
        self._memory_channels = []
        self.set_scan(saved["scan_kept"], saved["scan_ignored"])

        def heard(spec, center, span, floor):
            state = engine.wideband_state()
            fm = self.channels.rows(state) if state and state[:2] == (center, span) else ()
            self.monitor.feed(spec, center, span, engine.squelch_over_db, fm)
            self.summary.feed(engine.over_db, engine.squelch_open)
            if engine.chain.mode != "WFM":
                self.activity.feed(spec, center, span, engine.squelch_over_db)
        engine.on_spectrum = heard
        self._memories_mtime = None
        threading.Thread(target=self._watch_memories, name="rx-memories", daemon=True).start()

    def _watch_memories(self):
        """MONITOR's channels: the memories, read again when their file changes."""
        while not self.stopping:
            try:
                mtime = os.path.getmtime(rxm.path(self.repo_root)) if self.repo_root else None
            except OSError:
                mtime = None
            if mtime != self._memories_mtime:
                self._memories_mtime = mtime
                banks = rxm.load_banks(self.repo_root) if self.repo_root else {}
                self.banks = banks
                self._memory_channels = monitor_mod.channels_from(banks)
                self._set_channels()
                self.activity.set_known(hz for hz, _ in self._memory_channels)
            time.sleep(MEMORIES_EVERY_S)

    def set_scan(self, kept, ignored):
        """SCAN's choices: ACTIVITY follows them, MONITOR measures the kept (its SCAN view)."""
        self.scan = {"kept": list(kept), "ignored": list(ignored)}
        self.activity.set_choices(kept, [it["hz"] for it in ignored])
        self._set_channels()

    def _set_channels(self):
        mine = {hz for hz, _ in self._memory_channels}
        self.monitor.set_channels(self._memory_channels + [(hz, levels.BANDWIDTH["NFM"]) for hz in self.scan["kept"] if hz not in mine])


def serve(engine, port=API_PORT, bind=BIND, repo_root=None, publish=True):
    """Run until interrupted. Returns the Server so a test can shut it down.

    `repo_root` (the data directory) lets a tune be remembered; omitted, the
    radio works and forgets.
    """
    srv = Server(engine, (bind, port), repo_root=repo_root)
    t = threading.Thread(target=srv.serve_forever, name="rx-http", daemon=True)
    t.start()
    if publish:
        threading.Thread(target=summary_mod.publish_forever, args=(srv.summary, engine, lambda: srv.stopping),
                         name="rx-summary", daemon=True).start()
    return srv
