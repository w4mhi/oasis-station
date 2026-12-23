"""A radio daemon's flow through a small file in /run: the daemon counts its
samples (Writer), its plugin's provider in oasis-detect reads them (measure,
Provider) and publishes the flow contract (aprs.flow's: flowing, device, the
meter). A file, not the daemon's HTTP: a hung daemon does not answer, which
would read unknown and freeze the ladder; a file it stopped writing says stalled.

  flowing  True: samples arrive; False: none, or the file older than STALE_S
           (hung); None: not running, idle (nothing asked of the radio), or
           no rate yet. None never makes SILENT.
"""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

WRITE_S = 2
POLL_S = 5
STALE_S = 15
HEARTBEAT_S = 30


class Writer:
    """In the daemon: count() is the samples read so far, or None while idle."""

    def __init__(self, path, count, device=None, nominal=None, clock=time.time):
        self.path, self.count, self.device, self.nominal, self.clock = Path(path), count, device, nominal, clock
        self.prev = None

    def tick(self):
        now, total = self.clock(), self.count()
        nominal = self.nominal() if callable(self.nominal) else self.nominal
        doc = {"at": now, "device": self.device, "nominal": nominal}
        if total is None:
            self.prev = None
            doc["idle"] = True
        else:
            rate = None
            if self.prev is not None and now > self.prev[0] and total >= self.prev[1]:
                rate = round((total - self.prev[1]) / (now - self.prev[0]))
            self.prev = (now, total)
            doc["samples_per_s"] = rate
        try:
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".flow.")
            with os.fdopen(fd, "w") as f:
                json.dump(doc, f)
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        except OSError:
            pass                            # no /run directory (an old unit): no flow, never a crash

    def run(self, stop):
        """Until stop (a threading.Event) is set."""
        while not stop.wait(WRITE_S):
            self.tick()

    def start(self, stop):
        threading.Thread(target=self.run, args=(stop,), name="flow-writer", daemon=True).start()


def measure(path, now=None):
    now = time.time() if now is None else now
    out = {"flowing": None, "device": None, "level": None, "lead": None, "reading": None, "quality": None}
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return out                                  # not running
    out["device"] = doc.get("device")
    if now - doc.get("at", 0) > STALE_S:
        return dict(out, flowing=False, level=0.0)
    sps = doc.get("samples_per_s")
    if doc.get("idle") or sps is None:
        return out
    nominal = doc.get("nominal") or 0
    level = min(1.0, round(sps / nominal, 2)) if nominal else None
    return dict(out, flowing=sps > 0, level=level,
                reading={"key": "flow.msps", "vars": {"msps": round(sps / 1e6, 2)}})


class Provider:
    """In oasis-detect: publishes the topic on a change, and every HEARTBEAT_S."""

    def __init__(self, topic, path, publish, start=True):
        self.topic, self.path, self.publish = topic, path, publish
        self.last, self.sent_at = None, None
        self.lock = threading.Lock()
        if start:
            threading.Thread(target=self._run, daemon=True, name=f"{topic}-flow").start()

    def handle(self, call, args, source):
        from oasis.state.client import Refused
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        with self.lock:
            self.sent_at = None
        self.tick()

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        data = measure(self.path)
        with self.lock:
            if data != self.last or self.sent_at is None or now - self.sent_at >= HEARTBEAT_S:
                self.last, self.sent_at = data, now
                self.publish(self.topic, data)

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as exc:
                print(f"oasis-detect: {self.topic}: {exc!r}", flush=True)
            time.sleep(POLL_S)
