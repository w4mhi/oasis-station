"""oasis-dmr: DMR on MONITOR (the receiver.dmr option), port 8085.

    python3 -m oasis.plugins.receiver.dmr

Kept running by the reconciler while the option is installed. It follows the
receiver's /spectrum for the mode; while MONITOR is in DMR it runs DSD-FME on the
receiver's /audio (the discriminator, never muted) and serves what it decodes:

  GET /audio?ts=1|2|both  the voice, raw s16le at 8 kHz (X-Audio-Rate), silence between calls
  GET /events             SSE: "hello" (slots, last calls, names), "slots", "call" (one finished)
  GET /status             JSON

No POST: nothing here is changed from a page. Standard library only. Names come from
the operator's files (dmr_ids), looked up once per call; DSD-FME never gets them.
"""
import array
import http.client
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from oasis.plugins.receiver import dmr_calls, dmr_ids
from oasis.plugins.receiver.ports import API_PORT, BIND, DMR_PORT

DSD = os.environ.get("OASIS_DMR_DSD", "/usr/local/lib/oasis-dmr/dsd-fme")
RX_HOST = "127.0.0.1"
RATE = 8000
BLOCK = RATE // 20                  # 50 ms
BACKLOG = RATE * 4 * 2              # stereo bytes: never more than 2 s behind
CALLS_KEPT = 50
NAMES_EVERY_S = 30
SLOTS_EVERY_S = 1.0


def mono(stereo, ts):
    """One slot ("1" left, "2" right) or both averaged, from 8 kHz stereo s16le
    (a little-endian host: arm64 and amd64 are)."""
    a = array.array("h", stereo)
    if ts in ("1", "2"):
        return a[int(ts) - 1::2].tobytes()
    return array.array("h", ((x + y) // 2 for x, y in zip(a[0::2], a[1::2]))).tobytes()


class Station:
    """The decoder and what it heard; shared by the HTTP handlers."""

    def __init__(self, names=None, rx_port=API_PORT):
        self.rx_port = rx_port
        self.names = names or dmr_ids.Names()
        self.lock = threading.Lock()
        self.tracker = dmr_calls.Tracker()
        self.calls = []                  # the last CALLS_KEPT, newest first
        self.voice = bytearray()
        self.audio_subs, self.event_subs = [], []
        self.proc = None
        self.running = threading.Lock()  # start and stop, one at a time
        self.mode = None
        self.stopping = False

    # -- what pages get ---------------------------------------------------------
    def named(self, c):
        c = dict(c)
        who = self.names.who(c["src"])
        c.update(who or {"call": None, "name": None, "country": None})
        c["tg_name"] = self.names.talkgroup(c["tg"])
        return c

    def slots(self):
        with self.lock:
            now = self.tracker.now()
        return {str(k): (self.named(v) if v else None) for k, v in now.items()}

    def hello(self):
        with self.lock:
            calls = list(self.calls)
        return {"kind": "hello", "decoding": self.proc is not None, "mode": self.mode,
                "slots": self.slots(), "calls": calls, "names": self.names.counts}

    def publish(self, ev):
        data = f"data: {json.dumps(ev)}\n\n".encode()
        for q in list(self.event_subs):
            try:
                q.put_nowait(data)
            except queue.Full:
                pass

    def finished(self, done):
        for c in done:
            c = self.named(c)
            with self.lock:
                self.calls.insert(0, c)
                del self.calls[CALLS_KEPT:]
            self.publish({"kind": "call", "call": c})

    # -- the receiver's mode ------------------------------------------------------
    def follow(self):
        """The receiver's /spectrum, for its mode: DSD-FME runs while it is DMR."""
        while not self.stopping:
            try:
                c = http.client.HTTPConnection(RX_HOST, self.rx_port, timeout=10)
                c.request("GET", "/spectrum")
                r = c.getresponse()
                for line in r:
                    mode = json.loads(line).get("mode")
                    if mode != self.mode:
                        self.mode = mode
                        self.publish({"kind": "mode", "mode": mode})
                    if mode == "DMR" and self.proc is None:
                        self.start()
                    elif mode != "DMR" and self.proc is not None:
                        self.stop()
                    if self.stopping:
                        break
            except (OSError, ValueError, http.client.HTTPException):
                pass
            if self.proc is not None:                # no receiver: nothing to decode
                self.stop()
            self.mode = None
            time.sleep(2)

    # -- DSD-FME ---------------------------------------------------------------
    def start(self):
        with self.running:
            if self.proc is None:
                self._start()

    def _start(self):
        try:
            proc = subprocess.Popen(["nice", "-n", "10", DSD, "-fs", "-i", "-", "-o", "-"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as exc:
            print(f"oasis-dmr: cannot start {DSD}: {exc}", flush=True)
            return
        self.proc = proc
        print("oasis-dmr: decoding", flush=True)
        for target in (self._feed, self._voice, self._console):
            threading.Thread(target=target, args=(proc,), daemon=True).start()
        self.publish({"kind": "decoding", "decoding": True})

    def stop(self):
        with self.running:
            proc, self.proc = self.proc, None
        if proc is None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        with self.lock:
            done = self.tracker.tick(float("inf"))
            self.tracker = dmr_calls.Tracker()
            self.voice.clear()
        self.finished(done)
        print("oasis-dmr: stopped", flush=True)
        self.publish({"kind": "decoding", "decoding": False})

    def _feed(self, proc):
        """The receiver's /audio into DSD-FME; a mode change ends the stream."""
        try:
            c = http.client.HTTPConnection(RX_HOST, self.rx_port, timeout=10)
            c.request("GET", "/audio")
            r = c.getresponse()
            while proc.poll() is None and self.proc is proc:
                chunk = r.read(4800)
                if not chunk:
                    break
                proc.stdin.write(chunk)
        except (OSError, ValueError, http.client.HTTPException):
            pass
        if self.proc is proc:
            self.stop()

    def _voice(self, proc):
        while True:
            chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
            if not chunk:
                return
            with self.lock:
                self.voice.extend(chunk)
                del self.voice[:max(0, len(self.voice) - BACKLOG)]

    def _console(self, proc):
        for raw in proc.stderr:
            line = raw.decode("utf-8", errors="replace")
            with self.lock:
                done = self.tracker.feed(line, time.time())
            self.finished(done)

    # -- the clock ------------------------------------------------------------------
    def pace(self):
        """Every 50 ms: a block of voice (silence when none) to each listener; the
        slots once a second, and every call that ended."""
        t = time.monotonic()
        last_slots = 0.0
        while not self.stopping:
            with self.lock:
                block = bytes(self.voice[:BLOCK * 4])
                del self.voice[:BLOCK * 4]
            block += b"\0" * (BLOCK * 4 - len(block))
            for q in list(self.audio_subs):
                try:
                    q.put_nowait(block)
                except queue.Full:
                    pass
            now = time.monotonic()
            if now - last_slots >= SLOTS_EVERY_S:
                last_slots = now
                with self.lock:
                    done = self.tracker.tick(time.time())
                self.finished(done)
                self.publish({"kind": "slots", "slots": self.slots()})
            t += BLOCK / RATE
            time.sleep(max(0.0, t - time.monotonic()))

    def watch_names(self):
        while not self.stopping:
            try:
                if self.names.refresh():
                    print(f"oasis-dmr: names {self.names.counts}", flush=True)
                    self.publish({"kind": "names", "names": self.names.counts})
            except Exception as exc:                     # noqa: BLE001 - a bad file: no names, the daemon stays
                print(f"oasis-dmr: names: {exc}", flush=True)
            time.sleep(NAMES_EVERY_S)


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-dmr/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _cors(self):
        """Reads granted to this station's own pages only (the receiver's rule)."""
        origin = self.headers.get("Origin")
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        try:
            other = urlparse(origin).hostname if origin else None
        except ValueError:
            other = None
        if other and host and other == host:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")

    def _head(self, ctype, extra=()):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        for k, v in extra:
            self.send_header(k, v)

    def do_GET(self):
        url = urlparse(self.path)
        st = self.server.station
        if url.path in ("/", "/status"):
            body = json.dumps({"decoding": st.proc is not None, "mode": st.mode, "dsd": os.access(DSD, os.X_OK),
                               "names": st.names.counts}).encode()
            self._head("application/json", [("Content-Length", str(len(body)))])
            self.end_headers()
            self.wfile.write(body)
        elif url.path == "/audio":
            self._audio(st, (parse_qs(url.query).get("ts") or ["both"])[0])
        elif url.path == "/events":
            self._events(st)
        else:
            self.send_error(404)

    def _audio(self, st, ts):
        ts = ts if ts in ("1", "2") else "both"
        self._head("audio/L16", [("X-Audio-Rate", str(RATE)), ("Access-Control-Expose-Headers", "X-Audio-Rate"),
                                 ("Transfer-Encoding", "chunked")])
        self.end_headers()
        q = queue.Queue(maxsize=40)
        st.audio_subs.append(q)
        try:
            while not st.stopping:
                pcm = mono(q.get(), ts)
                self.wfile.write(b"%X\r\n" % len(pcm) + pcm + b"\r\n")
                self.wfile.flush()
        except OSError:
            pass
        finally:
            st.audio_subs.remove(q)

    def _events(self, st):
        self._head("text/event-stream", [("Transfer-Encoding", "chunked")])
        self.end_headers()
        q = queue.Queue(maxsize=200)
        st.event_subs.append(q)

        def send(data):
            self.wfile.write(b"%X\r\n" % len(data) + data + b"\r\n")
            self.wfile.flush()
        try:
            send(f"data: {json.dumps(st.hello())}\n\n".encode())
            while not st.stopping:
                try:
                    send(q.get(timeout=15))
                except queue.Empty:
                    send(b": ping\n\n")
        except OSError:
            pass
        finally:
            st.event_subs.remove(q)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, station, addr=(BIND, DMR_PORT)):
        super().__init__(addr, Handler)
        self.station = station

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):      # a page closed its stream: not news
            super().handle_error(request, client_address)


def serve(station, port=DMR_PORT, bind=BIND):
    """Start the station's threads and the HTTP server; returns the server."""
    srv = Server(station, (bind, port))
    for target in (station.follow, station.pace, station.watch_names, srv.serve_forever):
        threading.Thread(target=target, daemon=True).start()
    return srv


def main():
    st = Station()
    srv = serve(st)
    done = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    signal.signal(signal.SIGINT, lambda *_: done.set())
    print(f"oasis-dmr: {BIND}:{DMR_PORT}, DSD-FME {DSD}", flush=True)
    done.wait()
    st.stopping = True
    st.stop()
    srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
