"""oasis-scribe: SCRIBE, MONITOR's dial written as text (the receiver.scribe option), port 8086.

    python3 -m oasis.plugins.receiver.scribe

Kept running by the reconciler while the option is installed; it writes only when
the operator has pressed START and MONITOR is in any mode but DMR. Off at first;
START holds until STOP or a reboot (the maintainer, 2026-10-22: "a reboot will stop
it, clean cut"): a restart of this daemon alone, in the same boot, keeps it. It follows the receiver's /spectrum for the
squelch, the dial and the mode, reads its /audio, cuts each transmission into
pieces of at most 10 s (scribe_cut) and writes each with Whistle (`needle`, a
static program, one piece at a time, niced). English only, text only (decided
2026-10-22): the audio is never kept.

  GET  /events      SSE: "hello" (on, mode, today's last lines, the over heard, those ended
                    and still being written), "open" and "end" (an over, by its line's id: the
                    squelch, a courtesy tone or STOP ended it), "piece" (a line growing),
                    "line" (one finished), "fix", "state"
  GET  /status      JSON
  POST /control     {"on": bool}             loopback, no Origin (oasis-web's route)
  POST /correct     {"id", "text"[, "word"]} the same; a line still being heard: "word" only
  POST /clear       {}                       the same: today's lines deleted, on every screen and in
                                             the file, the transmission being heard dropped with them
  POST /delete      {"id"}                   the same: one line deleted

CLEAR is all or nothing (the maintainer, 2026-10-22): today's lines go, and the
transmission being heard with every piece of it still to come. STOP (or DMR, or the
receiver gone) ends the transmission being heard where it is and keeps it: what was
left unwritten is its last piece (on .46 a STOP on an open squelch had dropped all).

Standard library and numpy (the receiver's).
"""
import datetime
import http.client
import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import numpy as np

from oasis.common import jsonfile, paths, sysinfo
from oasis.plugins.receiver import scribe_cut, scribe_glossary, scribe_store, scribe_words
from oasis.plugins.receiver.ports import API_PORT, BIND, SCRIBE_PORT, is_local

HOME = os.environ.get("OASIS_SCRIBE_DIR", "/usr/local/lib/oasis-scribe")
RX_HOST = "127.0.0.1"
LINES_SENT = 200                    # today's last lines in "hello"
PRUNE_EVERY_S = 3600
NEEDLE_TIMEOUT_S = 120
PIECE_PREFIX = "oasis-scribe-"     # a piece's WAV for Whistle, deleted once read


def state_path():
    return paths.data_dir() / "receiver" / "scribe-state.json"


def line_id(started, tx):
    return f"{started:%Y-%m-%d-%H%M%S}-{tx}"


def to16k(x, rate):
    """48 kHz (FM, AM) by a low-pass and every third sample; 12 kHz (SSB) by interpolation."""
    if rate == 16000 or not len(x):                 # a piece cut to nothing (the tone's trim): no words
        return x
    if rate % 16000 == 0:
        k = rate // 16000
        n = np.arange(-48, 49)
        h = np.sinc(n / k) * np.hamming(len(n))
        return np.convolve(x, h / h.sum(), "same")[::k].astype(np.float32)
    t = np.arange(0, len(x) / rate, 1 / 16000)
    return np.interp(t, np.arange(len(x)) / rate, x).astype(np.float32)


def sweep_pieces(folder=None):
    """Pieces a stopped daemon left behind (stopped while Whistle read one): SCRIBE
    keeps no audio. Returns how many went."""
    folder = folder or tempfile.gettempdir()
    gone = 0
    for name in os.listdir(folder):
        if name.startswith(PIECE_PREFIX) and name.endswith(".wav"):
            try:
                os.unlink(os.path.join(folder, name))
                gone += 1
            except OSError:
                pass
    return gone


def needle(pcm16k, home=HOME, run=subprocess.run):
    """Whistle's words for 16 kHz audio: [{word, start, end, probability}]."""
    with tempfile.NamedTemporaryFile(prefix=PIECE_PREFIX, suffix=".wav") as tmp:
        w = wave.open(tmp.name, "wb")
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(np.clip(pcm16k * 32767, -32768, 32767).astype("<i2").tobytes())
        w.close()
        try:
            out = run(["nice", "-n", "10", f"{home}/needle", "--model", f"{home}/whistle.cact", "--audio", tmp.name,
                       "--threads", "2", "--audio-language", "en", "--audio-word-timestamps"],
                      capture_output=True, text=True, timeout=NEEDLE_TIMEOUT_S)
            return (json.loads(out.stdout.strip().splitlines()[-1]).get("words") or [])
        except (OSError, subprocess.SubprocessError, IndexError, ValueError):
            return []


class Station:
    def __init__(self, rx_port=API_PORT, store=None, write=needle, clock=time.monotonic):
        self.rx_port = rx_port
        self.store = store or scribe_store.Store()
        self.store.find = self.find
        self.words = self.load_words()
        self.write = write
        self.clock = clock
        self.lock = threading.Lock()
        self.subs = []
        self.stopping = False
        doc = jsonfile.read_json(str(state_path()), default={}) or {}
        self.on = isinstance(doc, dict) and doc.get("on") is True and doc.get("boot") == sysinfo.boot_id()
        self.mode = None
        self.hz = 0
        self.squelch = {"open": False, "since": None, "peak": 0.0}
        self.growing = {}               # tx -> the line while its transmission goes on
        self.lines_lock = threading.Lock()  # growing's lines: pieces and corrections
        self.hearing = None             # the transmission being heard, before its first piece
        self.heard_id = None            # its line's id, for the pages
        self.ended = set()              # lines whose over ended, still being written
        self.dropped = set()            # transmissions dropped half-way: their pieces are thrown away
        self.work = queue.Queue()
        self.listening = None           # the /audio connection while writing

    # -- what pages get ---------------------------------------------------------
    def publish(self, ev):
        data = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
        for q in list(self.subs):
            try:
                q.put_nowait(data)
            except queue.Full:
                pass

    def load_words(self):
        """configuration/receiver/scribe-words.json, read again at every START; a copy
        kept in data/ when it changed (an edit on the station survives an upgrade)."""
        words = scribe_words.load()
        kept = scribe_words.keep(words)
        if kept:
            print(f"oasis-scribe: words loaded ({len(words['letters'])} letters, {len(words['digits'])} digits), "
                  f"a copy in {kept}", flush=True)
        return words

    def find(self, text):
        return scribe_words.callsigns(text, self.words)

    def glossary(self):
        """The station's glossary, read again when its file changed (Setup, "+ glossary")."""
        try:
            stamp = scribe_glossary.path().stat().st_mtime
        except OSError:
            stamp = None
        if stamp != getattr(self, "_glossary_stamp", 0):
            self._glossary_stamp, self._glossary = stamp, scribe_glossary.load()
        return self._glossary

    def writing(self):
        return self.on and self.mode not in (None, "DMR")

    def hello(self):
        today = datetime.date.today().isoformat()
        with self.lines_lock:
            growing = [dict(g) for g in self.growing.values()]
        return {"kind": "hello", "on": self.on, "mode": self.mode, "writing": self.writing(),
                "words": scribe_words.for_pages(self.words),
                "lines": self.store.lines(today)[-LINES_SENT:],
                "growing": growing, "heard": self.heard_id, "ended": sorted(self.ended)}

    def set_on(self, on):
        if on and not self.on:
            self.words = self.load_words()
            self.publish({"kind": "words", "words": scribe_words.for_pages(self.words)})
        self.on = bool(on)
        self._save_state()
        self.publish({"kind": "state", "on": self.on, "writing": self.writing()})
        if not self.writing():
            self._hang_up()

    def _save_state(self):
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        jsonfile.write_json(str(path), {"on": self.on, "boot": sysinfo.boot_id()})

    def clear(self):
        """CLEAR: today's lines deleted everywhere; the transmission being heard dropped."""
        self.drop_growing(also=self.hearing)
        self.store.clear(datetime.date.today().isoformat())
        self.publish({"kind": "clear"})

    def delete(self, lid):
        if self.store.delete(lid):
            self.publish({"kind": "gone", "id": lid})
            return True
        return False

    def drop_growing(self, also=None):
        """Each transmission not finished, and every piece of it still to come: dropped."""
        with self.lines_lock:
            gone = [(tx, self.growing.pop(tx, None)) for tx in [*self.growing, *([also] if also else [])]]
            self.dropped.update(tx for tx, _ in gone)
        for _, line in gone:
            if line:
                self.publish({"kind": "line", "line": None, "id": line["id"]})

    def correct(self, lid, text, word=None):
        """A line still being heard takes word corrections only; the pieces still to
        come are added after them."""
        with self.lines_lock:
            line = next((g for g in self.growing.values() if g["id"] == lid), None)
            if line is not None:
                if word is None or not scribe_store.word_fixed(line, word, text):
                    return None
                line["calls"] = self.find(line["text"])
                line = dict(line)
        if line is not None:
            self.publish({"kind": "piece", "line": line})
            return line
        line = self.store.correct(lid, text, word)
        if line:
            self.publish({"kind": "fix", "line": line})
        return line

    # -- the receiver ------------------------------------------------------------
    def follow(self):
        """The receiver's /spectrum: the mode, the dial and the squelch, ten a second."""
        while not self.stopping:
            try:
                c = http.client.HTTPConnection(RX_HOST, self.rx_port, timeout=10)
                c.request("GET", "/spectrum")
                for raw in c.getresponse():
                    self.frame(json.loads(raw))
                    if self.stopping:
                        break
            except (OSError, ValueError, http.client.HTTPException):
                pass
            self.mode = None
            self._hang_up()
            time.sleep(2)

    def frame(self, f):
        was = self.writing()
        mode = f.get("mode")
        if mode != self.mode:
            self.mode = mode
            self.publish({"kind": "state", "on": self.on, "mode": mode, "writing": self.writing()})
        with self.lock:
            self.hz = f.get("tuned_hz") or self.hz
            sq = self.squelch
            if f.get("squelch_open"):
                if not sq["open"]:
                    sq["peak"] = 0.0
                sq["open"], sq["since"] = True, None
                sq["peak"] = max(sq["peak"], f.get("over_db") or 0)
            elif sq["open"]:
                sq["open"], sq["since"] = False, self.clock()
        if was and not self.writing():
            self._hang_up()

    def _hang_up(self):
        r, self.listening = self.listening, None
        if r is not None:
            try:
                r.close()
            except OSError:
                pass

    def listen(self):
        """While writing: the receiver's /audio, cut into pieces for the writer."""
        while not self.stopping:
            if not self.writing():
                time.sleep(0.5)
                continue
            try:
                c = http.client.HTTPConnection(RX_HOST, self.rx_port, timeout=10)
                c.request("GET", "/audio")
                r = c.getresponse()
                self.listening = c
                self._cut(r, int(r.getheader("X-Audio-Rate") or 48000))
            except (OSError, ValueError, http.client.HTTPException, AttributeError):
                pass
            self.listening = None
            time.sleep(1)

    def _cut(self, r, rate):
        cutter = scribe_cut.Cutter(rate)
        started = {}
        hz = peak = 0
        try:
            self._blocks(r, rate, cutter, started)
        except (OSError, ValueError, http.client.HTTPException, AttributeError):
            pass                                          # hung up (STOP) or the stream ended
        last = cutter.end()                               # the transmission being heard ends here, kept
        if last is not None:
            last.tx = (id(cutter), last.tx)
            with self.lock:
                hz, peak = self.hz, self.squelch["peak"]
            self.work.put((last, self._ended(last, started), hz, peak, self.mode))
        self.hearing = self.heard_id = None

    def _ended(self, piece, started):
        """An over ended: its line is written next (WRITING on the pages until it comes).
        Returns when it started, the line's id with its number."""
        when = started.get(piece.tx[1]) or datetime.datetime.now()
        lid = line_id(when, piece.tx[1])
        self.ended.add(lid)
        self.hearing = self.heard_id = None
        self.publish({"kind": "end", "id": lid})
        return when

    def _blocks(self, r, rate, cutter, started):
        while self.writing() and not self.stopping:
            chunk = r.read(rate // 10 * 2)
            if not chunk:
                return
            block = np.frombuffer(chunk[:len(chunk) // 2 * 2], "<i2").astype(np.float32) / 32768
            with self.lock:
                is_open = self.squelch["open"]
                closed = 0.0 if is_open or self.squelch["since"] is None else self.clock() - self.squelch["since"]
                hz, peak = self.hz, self.squelch["peak"]
            for kind, what in cutter.feed(block, is_open, closed):
                if kind == "open":
                    now = datetime.datetime.now()
                    started[what] = now
                    self.hearing, self.heard_id = (id(cutter), what), line_id(now, what)
                    self.publish({"kind": "open", "id": self.heard_id, "t": f"{now:%H:%M:%S}", "hz": hz / 1e6})
                else:
                    what.tx = (id(cutter), what.tx)          # a transmission's own key, across reconnects
                    when = self._ended(what, started) if not what.more else started.get(what.tx[1])
                    self.work.put((what, when or datetime.datetime.now(), hz, peak, self.mode))
                    if not what.more:
                        started.pop(what.tx[1], None)
                        if cutter.waiting is not None:              # the journal shows where tones cut
                            print(f"oasis-scribe: courtesy tone, line {what.tx[1]} ended at {what.total_s} s", flush=True)

    def writer(self):
        """Pieces in order, one at a time: each into its transmission's line."""
        while not self.stopping:
            item = self.work.get()
            try:
                self.written(*item)
            except Exception as exc:                     # noqa: BLE001 - one bad piece: the next is written
                print(f"oasis-scribe: {exc!r}", flush=True)

    def written(self, piece, started, hz, peak, mode):
        if not piece.more:
            self.ended.discard(line_id(started, piece.tx[1] if isinstance(piece.tx, tuple) else piece.tx))
        if piece.tx in self.dropped:                      # dropped half-way: all or nothing
            if not piece.more:
                self.dropped.discard(piece.tx)
            return
        x = to16k(piece.pcm, piece.rate)
        words = self.write(x) if len(x) / 16000 >= scribe_cut.MIN_S else []
        text = scribe_glossary.applied(scribe_cut.marked(words, piece.skip_s), self.glossary())
        lid = line_id(started, piece.tx[1] if isinstance(piece.tx, tuple) else piece.tx)
        with self.lines_lock:
            line = self.growing.get(piece.tx) or {"id": lid, "day": f"{started:%Y-%m-%d}", "t": f"{started:%H:%M:%S}",
                                                    "hz": round(hz / 1e6, 4), "mode": mode, "text": ""}
            line.update(text=f"{line['text']} {text}".strip(), dur=piece.total_s, db=round(peak, 1))
            if line.get("heard_marked"):                  # corrected while heard: as heard, this piece too
                line["heard_marked"] = f"{line['heard_marked']} {text}".strip()
            line["calls"] = self.find(line["text"])
            line["text"] = scribe_words.joined(line["text"], line["calls"])
            if piece.more:
                self.growing[piece.tx] = line
                line = dict(line)
            else:
                self.growing.pop(piece.tx, None)
        if piece.more:
            self.publish({"kind": "piece", "line": line})
            return
        if line["text"]:
            line = self.store.add(line)
            self.publish({"kind": "line", "line": line})
        else:
            self.publish({"kind": "line", "line": None, "id": lid})       # nothing said: no line

    def prune(self):
        while not self.stopping:
            gone = self.store.prune(scribe_store.keep_days())
            if gone:
                print(f"oasis-scribe: transcripts older than {scribe_store.keep_days()} days deleted: {gone}", flush=True)
            time.sleep(PRUNE_EVERY_S)


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-scribe/1.0"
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

    def _json(self, code, doc):
        body = json.dumps(doc, ensure_ascii=False).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        st = self.server.station
        path = urlparse(self.path).path
        if path in ("/", "/status"):
            self._json(200, {"on": st.on, "mode": st.mode, "writing": st.writing(),
                             "needle": os.access(f"{HOME}/needle", os.X_OK), "keep_days": scribe_store.keep_days()})
        elif path == "/events":
            self._events(st)
        else:
            self.send_error(404)

    def do_POST(self):
        """Changes come from oasis-web only: loopback, and no browser's Origin."""
        if not is_local(self.client_address[0]) or self.headers.get("Origin"):
            self._json(403, {"ok": False})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if 0 <= n <= 65536 else {}
        except ValueError:
            body = {}
        st = self.server.station
        path = urlparse(self.path).path
        if path == "/control" and isinstance(body.get("on"), bool):
            st.set_on(body["on"])
            self._json(200, {"ok": True, "on": st.on, "writing": st.writing()})
        elif path == "/clear":
            st.clear()
            self._json(200, {"ok": True})
        elif path == "/delete" and isinstance(body.get("id"), str):
            gone = st.delete(body["id"])
            self._json(200 if gone else 404, {"ok": gone})
        elif path == "/correct" and isinstance(body.get("id"), str):
            word = body.get("word")
            line = st.correct(body["id"], body.get("text"), word if isinstance(word, int) else None)
            self._json(200 if line else 404, {"ok": bool(line), "line": line})
        else:
            self._json(400, {"ok": False})

    def _events(self, st):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        q = queue.Queue(maxsize=200)
        st.subs.append(q)

        def send(data):
            self.wfile.write(b"%X\r\n" % len(data) + data + b"\r\n")
            self.wfile.flush()
        try:
            send(f"data: {json.dumps(st.hello(), ensure_ascii=False)}\n\n".encode())
            while not st.stopping:
                try:
                    send(q.get(timeout=15))
                except queue.Empty:
                    send(b": ping\n\n")
        except OSError:
            pass
        finally:
            st.subs.remove(q)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, station, addr=(BIND, SCRIBE_PORT)):
        super().__init__(addr, Handler)
        self.station = station

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):      # a page closed its stream: not news
            super().handle_error(request, client_address)


def serve(station, port=SCRIBE_PORT, bind=BIND):
    srv = Server(station, (bind, port))
    for target in (station.follow, station.listen, station.writer, station.prune, srv.serve_forever):
        threading.Thread(target=target, daemon=True).start()
    return srv


def main():
    if sweep_pieces():
        print("oasis-scribe: pieces left by the last run deleted", flush=True)
    st = Station()
    srv = serve(st)
    done = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    signal.signal(signal.SIGINT, lambda *_: done.set())
    print(f"oasis-scribe: {BIND}:{SCRIBE_PORT}, Whistle in {HOME}, {'on' if st.on else 'off'}", flush=True)
    done.wait()
    st.stopping = True
    st._hang_up()
    srv.shutdown()
    sweep_pieces()                      # a piece Whistle was still reading: the writer is not waited for
    return 0


if __name__ == "__main__":
    sys.exit(main())
