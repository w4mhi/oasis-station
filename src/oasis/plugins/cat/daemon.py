"""oasis-cat's state and HTTP surface (0.0.0.0:8094 + its slot: one oasis-cat per radio).

The one poller of the radio (decision 14): every FAST_S, the slow settings
every 10th look. Browsers read /status and the /events stream straight from
here, as RADIO's :8090; a change (POST /control) is taken only from this
machine and never with an Origin: oasis-web passes the console's."""
import ipaddress
import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from oasis.plugins.cat import audio, radio as radiomod, rig as rigctl

PORT = 8094                 # slot 0's; a radio in slot n is served on PORT + n
BIND = "0.0.0.0"


def port(slot=0):
    return PORT + int(slot)
FAST_S = 0.2
MISSES = 3                  # looks without an answer before the radio reads silent
HEARTBEAT_S = 15
QUEUE = 64                  # a subscriber this far behind is dropped; it reconnects to the whole picture


class State:
    """What the radio said last, and whether it is answering (None: not asked yet)."""

    def __init__(self, device="", clock=time.monotonic):
        self.device, self.clock = device, clock
        self.answering, self.misses, self.error = None, 0, None
        self.radio, self.heard_at = {}, None
        self.subscribers = set()
        self.lock = threading.Lock()

    def snapshot(self):
        with self.lock:
            return self._snapshot()

    def _snapshot(self):
        age = None if self.heard_at is None else round(self.clock() - self.heard_at, 1)
        return {"device": self.device, "answering": self.answering, "error": self.error,
                "age_s": age, "radio": dict(self.radio)}

    def heard(self, values):
        with self.lock:
            changed = {k: v for k, v in values.items() if self.radio.get(k) != v}
            self.radio.update(values)
            self.heard_at, self.misses, self.error = self.clock(), 0, None
            if self.answering is not True:
                self.answering = True
                changed["answering"] = True
            if changed:
                self._send({"radio": {k: v for k, v in changed.items() if k != "answering"},
                            "answering": self.answering})

    def missed(self, error):
        with self.lock:
            self.misses += 1
            self.error = str(error)
            if self.misses >= MISSES and self.answering is not False:
                self.answering = False
                self._send({"answering": False, "error": self.error})

    def subscribe(self):
        q = queue.Queue(QUEUE)
        with self.lock:
            q.put(self._snapshot())
            self.subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subscribers.discard(q)

    def _send(self, event):
        for q in list(self.subscribers):
            try:
                q.put_nowait(event)
            except queue.Full:
                self.subscribers.discard(q)     # its handler sees it gone and closes


def poll(state, radio, stop, fast_s=FAST_S, sleep=time.sleep):
    look = 0
    while not stop.is_set():
        try:
            state.heard(radio.look(look))
        except rigctl.RigError as exc:
            state.missed(exc)
            if exc.gone:
                radio.rigctld_gone()
        look += 1
        sleep(fast_s)


def is_local(host):
    try:
        addr = ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return False
    return (getattr(addr, "ipv4_mapped", None) or addr).is_loopback


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-cat/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _cors(self):
        """Reads only, and only for this station's own pages (another port of this host)."""
        origin = self.headers.get("Origin")
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        try:
            other = urlparse(origin).hostname if origin else None
        except ValueError:
            other = None
        if other and host and other == host:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/", "/status"):
            return self._json(self.server.state.snapshot())
        if path == "/events":
            return self._events()
        if path == "/audio":
            return self._audio()
        if path == "/scope":
            return self._scope()
        return self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not is_local(self.client_address[0]) or self.headers.get("Origin"):
            return self._json({"ok": False, "error": "control is oasis-web's"}, 403)
        if (urlparse(self.path).path.rstrip("/") or "/") != "/control":
            return self._json({"ok": False, "error": "not found"}, 404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(length, 4096)) or b"{}") if length > 0 else {}
            result = self.server.radio.control(str(body.get("op", "")), body)
        except (radiomod.Refused, ValueError, TypeError) as exc:
            return self._json({"ok": False, "error": str(exc)}, 400)
        except rigctl.RigError as exc:
            return self._json({"ok": False, "error": str(exc)}, 503)
        return self._json({"ok": True, **self.server.state.snapshot(), **({"result": result} if result is not None else {})})

    def _scope(self):
        """The radio's scope lines as NDJSON (as RADIO's /spectrum): {mode, center_hz, span_hz, out_of_range, bins}."""
        scope = self.server.scope
        if scope is None:
            return self._json({"ok": False, "error": "no scope"}, 404)
        q = scope.watch()
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                try:
                    data = q.get(timeout=HEARTBEAT_S)
                except queue.Empty:
                    data = b"\n"                       # a beat: the radio may be quiet, the stream is not dead
                self.wfile.write(data)
                self.wfile.flush()
        except OSError:
            pass
        finally:
            scope.leave(q)

    def _audio(self):
        capture = self.server.capture
        q = capture.listen() if capture is not None else None
        if q is None:
            return self._json({"ok": False, "error": "no sound card beside the radio"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "audio/L16")
        self.send_header("X-Audio-Rate", str(audio.RATE))
        self.send_header("Access-Control-Expose-Headers", "X-Audio-Rate")
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                try:
                    chunk = q.get(timeout=5)
                except queue.Empty:
                    return                              # the capture stalled: the player redials
                if chunk is None:
                    return
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError:
            pass
        finally:
            capture.leave(q)

    def _events(self):
        state = self.server.state
        q = state.subscribe()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                try:
                    event = q.get(timeout=HEARTBEAT_S)
                except queue.Empty:
                    self.wfile.write(b": beat\n\n")
                else:
                    self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()
                if q not in state.subscribers:
                    return                          # dropped: too slow
        except OSError:
            pass
        finally:
            state.unsubscribe(q)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, state, addr=(BIND, PORT), radio=None, capture=None, scope=None):
        self.state, self.radio, self.capture, self.scope = state, radio, capture, scope
        super().__init__(addr, Handler)
