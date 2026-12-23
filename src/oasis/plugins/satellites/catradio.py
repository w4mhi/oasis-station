"""oasis-satellites' source for a CAT radio (the IC-705, a DigiRig with a radio):
the radio demodulates, OASIS follows the Doppler by retuning it through
oasis-cat (never rigctld: oasis-cat owns the radio) and hears the card's
shared capture, never oasis-cat's squelched stream (SSTV needs it whole).

The calls the Listener uses of radio/engine.py's Engine, so the tracker, the
recorder and the decoders are the same: set_mode, start, stop, tune,
tuned_hz, subscribe / unsubscribe ((rate, float32 audio) items), chain.audio_rate,
status. Receive only: it never keys the radio.

While it listens oasis-cat holds the radio for satellites (RADIO reads
SATELLITES; the hold lapses unless renewed, RENEW_S here against its lease).
"""
import collections
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

RATE = 48_000
CHUNK = 4_800                  # 0.1 s a read
TOLERANCE_HZ = {"FM": 500, "USB": 20, "LSB": 20, "CW": 20}
MIN_GAP_S = 0.25               # at most 4 writes a second
RENEW_S = 10                   # oasis-cat's lease is 30 s
STATUS_S = 1.0
STALL_S = 3.0
RADIO_MODE = {"NFM": "FM", "USB": "USB", "LSB": "LSB", "CW": "CW"}
S0_DB, TOP_DB = -54, 60        # rigctld's STRENGTH: dB from S9; S0 to S9+60 fills SIGNAL
QUEUE = 8


class Subscriber:
    """Bounded: a stalled reader drops the oldest audio, never grows memory."""

    def __init__(self):
        self._q, self._ev = collections.deque(maxlen=QUEUE), threading.Event()

    def push(self, item):
        self._q.append(item)
        self._ev.set()

    def get(self, timeout=1.0):
        if not self._q and not self._ev.wait(timeout):
            return None
        self._ev.clear()
        return self._q.popleft() if self._q else None


def control(port, timeout=3):
    """POST /control to oasis-cat on loopback: the body back, {"ok": False, "error"} on a failure."""
    def post(body):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/control", method="POST",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                return json.loads(exc.read() or b"{}")
            except ValueError:
                return {"ok": False, "error": f"HTTP {exc.code}"}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
    return post


def reader(port, timeout=2):
    def get():
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except (OSError, ValueError):
            return {}
    return get


class CatRadio:
    def __init__(self, post, get, pcm, identity="", radio=None, spawn=subprocess.Popen, clock=time.monotonic):
        self.post, self.get, self.pcm, self.spawn, self.clock = post, get, pcm, spawn, clock
        self.serial, self.radio = identity, radio
        self.chain = SimpleNamespace(audio_rate=RATE)
        self.lock = threading.Lock()
        self.mode, self.want, self.sent, self.sent_at = "FM", None, None, None
        self.running, self.proc, self.subs = False, None, []
        self.blocks = 0                           # samples heard (the flow file's count)
        self.heard_at, self.renewed_at = None, None
        self.read_at, self.cat = None, {}
        self.kept_sql = None                      # the squelch oasis-cat will put back, sent with each renewal
        self.last_error = None

    # -- the radio -------------------------------------------------------------------
    def set_mode(self, mode):
        self.mode = RADIO_MODE.get(mode, "FM")
        if self.running:
            self._ask({"op": "sat_mode", "mode": self.mode})

    @property
    def tuned_hz(self):
        return self.want

    def tune(self, hz):
        self.want = int(hz)
        if not self.running:
            return
        now = self.clock()
        if self.sent is not None and abs(self.want - self.sent) <= TOLERANCE_HZ.get(self.mode, 20):
            return
        if self.sent_at is not None and now - self.sent_at < MIN_GAP_S:
            return
        if self._ask({"op": "sat_tune", "hz": self.want}):
            self.sent, self.sent_at = self.want, now

    def _ask(self, body):
        out = self.post(body)
        if not out.get("ok"):
            self.last_error = out.get("error") or "oasis-cat did not answer"
            return False
        if body.get("op") == "satellites" and body.get("on"):
            self.kept_sql = (out.get("result") or {}).get("sql", self.kept_sql)     # oasis-cat's answer is under result
        return True

    def _hold(self):
        body = {"op": "satellites", "on": True}
        if self.kept_sql is not None:
            body["sql"] = self.kept_sql
        return self._ask(body)

    def start(self):
        if self.running:
            return
        self.last_error, self.kept_sql = None, None
        if not self._hold():
            return                                 # Winlink holds it, or CAT is down: said in last_error
        self.renewed_at = self.clock()
        self._ask({"op": "sat_mode", "mode": self.mode})
        self.running, self.sent, self.sent_at = True, None, None
        self._stop_renew = threading.Event()
        threading.Thread(target=self._renew_loop, args=(self._stop_renew,), name="cat-hold", daemon=True).start()
        if self.want is not None:
            self.tune(self.want)
        pcm = self.pcm() if callable(self.pcm) else self.pcm     # asked at each start: the card enumerates late
        if not pcm:
            self.last_error = "no sound card beside the radio"
            return
        try:
            self.proc = self.spawn(["arecord", "-q", "-D", pcm, "-f", "S16_LE", "-r", str(RATE), "-c", "1",
                                    "-t", "raw"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.last_error = f"arecord: {exc}"
            return
        self.heard_at = self.clock()
        threading.Thread(target=self._read, args=(self.proc,), name="cat-audio", daemon=True).start()

    def renew(self):
        """Keep oasis-cat's hold (its lease lapses otherwise), page open or not."""
        now = self.clock()
        if self.running and now - (self.renewed_at or 0) >= RENEW_S and self._hold():
            self.renewed_at = now

    def _renew_loop(self, stop):
        while not stop.wait(1.0):
            self.renew()

    def stop(self):
        if getattr(self, "_stop_renew", None) is not None:
            self._stop_renew.set()
        was, self.running = self.running, False
        proc, self.proc = self.proc, None
        if proc is not None:
            proc.kill()
            try:
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if was:
            self.post({"op": "satellites", "on": False})

    # -- the audio -------------------------------------------------------------------
    def subscribe(self):
        sub = Subscriber()
        with self.lock:
            self.subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        with self.lock:
            if sub in self.subs:
                self.subs.remove(sub)

    def _read(self, proc):
        while self.proc is proc:
            raw = proc.stdout.read(CHUNK * 2)
            if not raw:
                break
            import numpy as np                     # the daemon's (the system Python's)
            audio = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
            self.blocks += len(audio)
            self.heard_at = self.clock()
            with self.lock:
                subs = list(self.subs)
            for sub in subs:
                sub.push((RATE, audio))

    # -- what it says ----------------------------------------------------------------
    def status(self):
        now = self.clock()
        if self.read_at is None or now - self.read_at >= STATUS_S:
            self.cat, self.read_at = self.get() or {}, now
        db = self.cat.get("strength_db")
        signal = None if db is None else max(0.0, min(1.0, (db - S0_DB) / (TOP_DB - S0_DB)))
        stalled = bool(self.running and self.heard_at is not None and now - self.heard_at > STALL_S)
        return {"running": self.running, "source": "cat", "serial": self.serial, "radio": self.radio,
                "tuned_hz": self.want, "audio_rate": RATE, "channel_dbfs": None, "signal": signal,
                "stalled": stalled, "data_seen": self.blocks > 0, "last_error": self.last_error,
                "config_errors": []}


def for_device(conn, device_id):
    """The CatRadio for a CAT radio's device in state.db: its oasis-cat by its slot,
    its card found beside its CAT port at each start."""
    from oasis.common import devices
    from oasis.plugins.cat import audio, daemon, models, names
    dev = devices.device(conn, device_id)
    if dev is None:
        raise ValueError(f"no device {device_id!r}")
    slot = devices.slot_of(conn, device_id)
    if slot is None:
        raise ValueError(f"{device_id}: CAT is not connected")
    known = models.profile(dev)
    radio = known["name"] if known else dev["kind"].upper()
    tty = names.cat_tty(dev)

    def pcm():
        card = audio.find_card(tty)
        return None if card is None else audio.pcm(card)
    port = daemon.port(slot)
    return CatRadio(control(port), reader(port), pcm, identity=dev["identity"] or device_id, radio=radio)
