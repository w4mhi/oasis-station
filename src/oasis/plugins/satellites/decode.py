"""What the downlink being heard carries, decoded while its LIVE is on.

Decoder: its packets, by direwolf as BENCH's TUNE runs it (radio/direwolf.py):
the engine's demodulated audio, 48 kHz NFM, to its stdin, its printed lines
parsed. Receive only: its config opens no port. The latest LAST in memory,
never written. Sstv: its pictures (sstv.py), each finished one saved.
"""
import collections
import os
import subprocess
import tempfile
import threading
import time

from oasis.plugins.radio import direwolf

LAST = 50
CHUNK_TIMEOUT = 1.0


class Decoder:
    """One direwolf for one listening. engine: radio/engine.py's (subscribe /
    unsubscribe, blocks of (rate, float audio))."""

    def __init__(self, engine, popen=subprocess.Popen, clock=time.time):
        self.engine, self._popen, self.clock = engine, popen, clock
        self.packets = collections.deque(maxlen=LAST)
        self.count, self.level, self.error = 0, None, None
        self._proc = self._sub = self._conf = None
        self._stopped = False
        self._lock = threading.Lock()

    def start(self):
        fd, self._conf = tempfile.mkstemp(prefix="oasis-sat-direwolf.", suffix=".conf")
        with os.fdopen(fd, "w") as f:
            f.write(direwolf.CONF)
        try:
            self._proc = self._popen(direwolf.argv(self._conf), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        except OSError:
            self.error = "no_direwolf"
            self._remove_conf()
            return False
        self._sub = self.engine.subscribe()
        threading.Thread(target=self._pump, name="sat-decode-pump", daemon=True).start()
        threading.Thread(target=self._read, name="sat-decode-read", daemon=True).start()
        return True

    def _pump(self):
        dst = self._proc.stdin
        try:
            while not self._stopped:
                item = self._sub.get(timeout=CHUNK_TIMEOUT)
                if item is None:
                    continue
                rate, audio = item
                if rate != direwolf.RATE:
                    continue                # not NFM's 48 kHz: nothing direwolf could read
                import numpy as np          # the daemon's; never oasis-web's
                dst.write(np.clip(audio * 32767.0, -32768, 32767).astype("<i2").tobytes())
                dst.flush()
        except (OSError, ValueError):
            pass

    def _read(self):
        out = self._proc.stdout
        try:
            for raw in iter(out.readline, b""):
                self._take(direwolf.parse(raw.decode("utf-8", "replace")))
        except (OSError, ValueError):
            pass                            # stop() closed the pipe under it

    def _take(self, ev):
        with self._lock:
            if isinstance(ev, direwolf.Packet):
                self.count += 1
                self.packets.appendleft({"at": round(self.clock(), 1), "src": ev.src, "dest": ev.dest,
                                         "path": ev.path, "payload": ev.payload})
            elif isinstance(ev, (direwolf.Level, direwolf.Stat)):
                self.level = ev.level

    def stop(self):
        self._stopped = True
        if self._sub is not None:
            self.engine.unsubscribe(self._sub)
        proc, self._proc = self._proc, None
        if proc is not None:
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._remove_conf()

    def _remove_conf(self):
        if self._conf:
            try:
                os.unlink(self._conf)
            except OSError:
                pass
            self._conf = None

    def status(self):
        with self._lock:
            return {"count": self.count, "level": self.level, "error": self.error, "packets": list(self.packets)}


class Sstv:
    """SSTV pictures from the downlink being heard (sstv.py), while LIVE is on:
    the picture under way for the page, each one finished saved as PNG in
    `folder` as <stem()>_<n>.png. A picture cut short is kept from MIN_LINES."""

    MIN_LINES = 16

    def __init__(self, engine, folder, stem, clock=time.time):
        self.engine, self.folder, self.stem, self.clock = engine, os.fspath(folder), stem, clock
        self.saved, self.error = [], None
        self.seq = 0                        # moves on with every line drawn: the page asks for the picture again
        self._dec = self._sub = None
        self._last = None                   # the last finished picture, shown until the next one starts
        self._stopped = False
        self._lock = threading.Lock()

    def start(self):
        self._sub = self.engine.subscribe()
        threading.Thread(target=self._loop, name="sat-sstv", daemon=True).start()
        return True

    def _loop(self):
        from oasis.plugins.satellites import sstv     # numpy: the daemon's, never oasis-web's
        while not self._stopped:
            item = self._sub.get(timeout=CHUNK_TIMEOUT)
            if item is None:
                continue
            rate, audio = item
            with self._lock:
                if self._dec is None or self._dec.tone.rate != rate:
                    self._dec = sstv.Decoder(rate)
                before = self._dec.lines
                for pic in self._dec.feed(audio):
                    self._keep(pic)
                if self._dec.lines != before:
                    self.seq += 1

    def _keep(self, pic):
        from oasis.plugins.satellites import sstv
        self._last = pic
        self.seq += 1
        if pic["lines"] < self.MIN_LINES:
            return
        os.makedirs(self.folder, exist_ok=True)
        name = f"{self.stem()}_{len(self.saved) + 1}.png"
        tmp = os.path.join(self.folder, f".{name}")
        with open(tmp, "wb") as f:
            f.write(sstv.png(pic["image"]))
        os.replace(tmp, os.path.join(self.folder, name))
        self.saved.append(name)

    def stop(self):
        self._stopped = True
        if self._sub is not None:
            self.engine.unsubscribe(self._sub)
        with self._lock:
            if self._dec is not None:
                for pic in self._dec.finish():
                    self._keep(pic)

    def status(self):
        with self._lock:
            d = self._dec
            if d is not None and d.mode:
                return {"mode": d.mode, "vis": d.vis, "line": d.lines, "height": d.height, "seq": self.seq,
                        "receiving": True, "pictures": list(self.saved)}
            last = self._last
            return {"mode": last and last["mode"], "vis": last and last["vis"], "line": last and last["lines"],
                    "height": None, "seq": self.seq, "receiving": False, "pictures": list(self.saved)}

    def png(self):
        """The picture under way, else the last one finished; None before any."""
        from oasis.plugins.satellites import sstv
        with self._lock:
            d = self._dec
            if d is not None and d.mode:
                return sstv.png(d.image)
            return sstv.png(self._last["image"]) if self._last else None
