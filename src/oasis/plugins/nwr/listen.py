"""Listening to a channel: oasis-nwr's audio on port 8089 (old oasis's NWR port),
for the WEATHER panel (a tap on a channel's bar) and the kiosk.

    GET /audio?hz=162550000   raw mono s16le at 22,050 Hz (X-Audio-Rate), chunked

The browser reads it straight from here, as RADIO's /audio on 8090: a stream
never holds oasis-web's few threads. A read only, granted to this station's own
pages (the same host); nothing here changes the watch. The channel the decoder
follows is heard from its own audio, at no cost; any other is demodulated only
while someone listens to it (capture.Chain). A slow listener loses blocks,
never stalls the watch.

The squelch: a channel standing less than SQUELCH_DB above the median of the
others (the margin the bars show) is sent as silence, so an empty channel is
not a full-scale hiss (measured on .46: an empty WX1 at RMS 8424, a third of
full scale). It opens at SQUELCH_DB and closes a HYSTERESIS_DB below, so a
channel near the line does not flutter. The decoder's own audio is never
squelched; this is the listeners' only.
"""
import queue
import statistics
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = 8089
AUDIO_HZ = 22_050                 # capture.AUDIO_HZ; capture (numpy) is imported where it runs
BIND = "0.0.0.0"
CHANNELS_HZ = (162_400_000, 162_425_000, 162_450_000, 162_475_000, 162_500_000, 162_525_000, 162_550_000)
SQUELCH_DB = 3.0
HYSTERESIS_DB = 1.0
QUEUE_BLOCKS = 20                 # 2 s of 0.1 s blocks: a listener further behind loses the oldest
SILENCE_S = 1.0


class Listeners:
    """Who listens to which channel; the main loop feeds them each block."""

    def __init__(self):
        self.lock = threading.Lock()
        self.by_hz = {}               # hz -> set of queues
        self.chains = {}              # hz -> capture.Chain, for a channel the decoder does not follow
        self.open = {}                # hz -> the squelch open (True) or shut

    def add(self, hz):
        q = queue.Queue(QUEUE_BLOCKS)
        with self.lock:
            self.by_hz.setdefault(hz, set()).add(q)
        return q

    def remove(self, hz, q):
        with self.lock:
            qs = self.by_hz.get(hz, set())
            qs.discard(q)
            if not qs:
                self.by_hz.pop(hz, None)
                self.chains.pop(hz, None)
                self.open.pop(hz, None)

    def wanted(self):
        with self.lock:
            return list(self.by_hz)

    def squelch(self, hz, powers):
        """Whether the channel is heard: open at SQUELCH_DB above the others, shut
        HYSTERESIS_DB below that; shut while the band is not measured yet."""
        m = margin(powers, hz)
        was = self.open.get(hz, False)
        now = m is not None and (m >= SQUELCH_DB or (was and m >= SQUELCH_DB - HYSTERESIS_DB))
        self.open[hz] = now
        return now

    def feed(self, iq, followed_hz, followed_pcm, rate, lo, powers=None):
        """One block to every listener: the decoder's audio for its channel, a
        chain's for any other (made on the first block it is wanted); silence of
        the same length while the channel's squelch is shut."""
        for hz in self.wanted():
            if hz == followed_hz and followed_pcm:
                data = followed_pcm
            else:
                chain = self.chains.get(hz)
                if chain is None:
                    from oasis.plugins.nwr import capture
                    chain = self.chains[hz] = capture.Chain(hz, rate, lo)
                data = chain(iq)
            if powers is not None and not self.squelch(hz, powers):
                data = bytes(len(data))
            with self.lock:
                qs = list(self.by_hz.get(hz, ()))
            for q in qs:
                if q.full():
                    try:
                        q.get_nowait()        # behind: drop the oldest
                    except queue.Empty:
                        pass
                try:
                    q.put_nowait(data)
                except queue.Full:
                    pass


def margin(powers, hz):
    """dB the channel stands above the median of the others (capture.margin), or None."""
    others = [p for h, p in (powers or {}).items() if h != hz]
    if hz not in (powers or {}) or not others:
        return None
    return powers[hz] - statistics.median(others)


def same_host_origin(headers):
    """The request's Origin if it is this very box (another port of it), else None."""
    origin = headers.get("Origin")
    if not origin:
        return None
    try:
        host = (headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        other = urlparse(origin).hostname
    except ValueError:
        return None
    return origin if (other and host and other == host) else None


def handler(listeners):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _cors(self):
            origin = same_host_origin(self.headers)
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

        def _chunk(self, payload):
            self.wfile.write(b"%X\r\n" % len(payload) + payload + b"\r\n")
            self.wfile.flush()

        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            try:
                hz = int(parse_qs(url.query).get("hz", ["0"])[0])
            except ValueError:
                hz = 0
            if url.path.rstrip("/") != "/audio" or hz not in CHANNELS_HZ:
                self.send_response(404)
                self._cors()
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "audio/L16")
            self.send_header("X-Audio-Rate", str(AUDIO_HZ))
            self.send_header("Access-Control-Expose-Headers", "X-Audio-Rate")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            q = listeners.add(hz)
            silence = bytes(int(AUDIO_HZ * SILENCE_S) * 2)
            try:
                while True:
                    try:
                        data = q.get(timeout=SILENCE_S)
                    except queue.Empty:
                        data = silence            # never an empty chunk: that ends the stream
                    self._chunk(data)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass                              # the page stopped listening
            finally:
                listeners.remove(hz, q)
    return Handler


def serve(listeners, port=PORT):
    """The audio server in a thread; returns it (tests stop it)."""
    server = ThreadingHTTPServer((BIND, port), handler(listeners))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True, name="nwr-listen").start()
    return server
