"""BENCH's audio on :8093: what TUNE's direwolf hears, read by the browser.

  GET /audio   mono s16le at 48 kHz, chunked, X-Audio-Rate (as RADIO's :8090)

GET only: control stays with oasis-web. A slow listener loses blocks, never the decoders.
"""
import logging
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = 8093
BIND = "0.0.0.0"            # the browser reads it from the LAN, as RADIO's :8090
RATE = 48000
MAX_LISTENERS = 4
DEPTH = 20                  # 2 s of 0.1 s blocks per listener, then dropped
WAIT_S = 0.5
END = None
log = logging.getLogger(__name__)


class Taps:
    """The run's audio, open while TUNE runs, and its listeners. put() never blocks."""

    def __init__(self):
        self._lock = threading.Lock()
        self._open = False
        self._subs = set()

    def open(self):
        with self._lock:
            self._open = True

    def close(self):
        """No run: every listener's stream ends."""
        with self._lock:
            self._open = False
            gone, self._subs = self._subs, set()
        for q in gone:
            _push(q, END)

    def is_open(self):
        with self._lock:
            return self._open

    def subscribe(self):
        with self._lock:
            if not self._open or len(self._subs) >= MAX_LISTENERS:
                return None
            q = queue.Queue(DEPTH)
            self._subs.add(q)
            return q

    def unsubscribe(self, q):
        with self._lock:
            self._subs.discard(q)

    def put(self, data):
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(data)
            except queue.Full:
                pass


def _push(q, item):
    """put_nowait, making room first: END must arrive even on a full queue."""
    try:
        q.put_nowait(item)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        q.put_nowait(item)


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-bench/1.0"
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

    def _empty(self, code, allow=False):
        self.send_response(code)
        self._cors()
        if allow:
            self.send_header("Allow", "GET")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _refuse(self):
        self._empty(405, allow=True)

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse     # noqa: N815

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        if (u.path.rstrip("/") or "/") != "/audio":
            return self._empty(404)
        taps = self.server.taps
        q = taps.subscribe()
        if q is None:
            return self._empty(503 if taps.is_open() else 404)
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "audio/L16")
        self.send_header("X-Audio-Rate", str(RATE))
        self.send_header("Access-Control-Expose-Headers", "X-Audio-Rate")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            while not self.server.stopping:
                try:
                    data = q.get(timeout=WAIT_S)
                except queue.Empty:
                    data = bytes(RATE // 10 * 2)          # silence keeps the browser's clock running
                if data is END:
                    break
                self._chunk(data)
            self._chunk(b"")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            taps.unsubscribe(q)

    def _chunk(self, payload):
        self.wfile.write(b"%X\r\n" % len(payload) + payload + b"\r\n")
        self.wfile.flush()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, taps, addr=(BIND, PORT)):
        super().__init__(addr, Handler)
        self.taps, self.stopping = taps, False


def serve(taps, addr=(BIND, PORT)):
    """The server on its own thread, or None when the port cannot be bound (logged)."""
    try:
        srv = Server(taps, addr)
    except OSError as e:
        log.warning("bench audio: cannot listen on %s:%s (%s)", addr[0], addr[1], e)
        return None
    threading.Thread(target=srv.serve_forever, name="bench-audio", daemon=True).start()
    return srv
