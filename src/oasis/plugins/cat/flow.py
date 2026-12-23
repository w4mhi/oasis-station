"""CAT's flow: whether each radio answers its oasis-cat (one per slot). Runs in
oasis-detect (manifest "provides"); publishes cat.flow per radio, naming its
service (cat@<device>), so oasis-state judges each (activity: cleared when
oasis-detect goes).

  flowing   True while the radio answers, False once oasis-cat has had no
            answer for its MISSES looks, None when oasis-cat cannot be asked
            (not running) or has not asked yet.
  level     the S-meter, S0 (-54 dB from S9) to S9+60 dB, as 0..1.
  reading   the frequency and the mode."""
import json
import threading
import time
import urllib.request

from oasis.common import hardware
from oasis.plugins.cat import daemon

POLL_S = 5
HEARTBEAT_S = 30
TOPIC = "cat.flow"
S0_DB, TOP_DB = -54, 60


def level(strength_db):
    if not isinstance(strength_db, (int, float)):
        return None
    return round(min(1.0, max(0.0, (strength_db - S0_DB) / (TOP_DB - S0_DB))), 2)


def from_status(status):
    """The flow contract from oasis-cat's /status (or None: it could not be asked)."""
    out = {"flowing": None, "level": None, "lead": None, "reading": None, "quality": None}
    if not isinstance(status, dict):
        return out
    radio = status.get("radio") or {}
    out["flowing"] = status.get("answering")
    if out["flowing"] and isinstance(radio.get("freq_hz"), int):
        out["level"] = level(radio.get("strength_db"))
        out["reading"] = {"key": "cat.reading", "vars": {"mhz": f"{radio['freq_hz'] / 1e6:.4f}".rstrip("0").rstrip("."),
                                                         "mode": radio.get("mode") or ""}}
    elif out["flowing"] is False:
        out["level"] = 0.0
    return out


def status_url(slot=0):
    return f"http://127.0.0.1:{daemon.port(slot)}/status"


def ask(url=status_url(0), timeout=2):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


class Flow:
    """The provider: ask every slot every POLL_S, publish each radio on change
    and every HEARTBEAT_S. A slot is known by the device its oasis-cat names;
    one that stops answering reads unknown (None), never silent."""

    def __init__(self, kinds, publish, watcher=None, ask=ask, start=True):
        self.publish, self.ask = publish, ask
        self.last, self.sent_at, self.service = {}, {}, {}      # per slot
        self.lock = threading.Lock()
        if start:
            threading.Thread(target=self._run, daemon=True, name="cat-flow").start()

    def handle(self, call, args, source):
        from oasis.state.client import Refused
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        with self.lock:
            self.sent_at = {}
        self.tick()

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        for slot in range(hardware.SLOTS):
            status = self.ask(status_url(slot))
            device = status.get("device") if isinstance(status, dict) else None
            with self.lock:
                if device:
                    self.service[slot] = f"cat@{device}"
                sid = self.service.get(slot)
                if sid is None:
                    continue                        # nothing ever ran in this slot
                data = dict(from_status(status), service=sid)
                sent = self.sent_at.get(slot)
                if data != self.last.get(slot) or sent is None or now - sent >= HEARTBEAT_S:
                    self.last[slot], self.sent_at[slot] = data, now
                    self.publish(TOPIC, data)

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as exc:              # a failed look is skipped, never fatal
                print(f"oasis-detect: cat flow: {exc!r}", flush=True)
            time.sleep(POLL_S)
