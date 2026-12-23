"""The APRS feed's flow: whether the dongle's audio reaches GrayWolf, from
oasis-aprs-feed's own count (stats.json in RAM). Runs in oasis-detect
(manifest "provides"); publishes aprs.flow (activity). The flow contract, as
ADS-B's: flowing, device, and the meter (level, reading, quality).

The count is 48000 samples a second while rtl_fm streams; zero, or a file not
written for STALE_S, is a stream that stopped (rtl_fm hangs rather than
crashes): SILENT, and the reconciler restarts it.

The packets a minute are GrayWolf's own count of the frames it received on the
air (graywolf_rx_frames_total on its /metrics, port 8080, no login; every
channel summed), over the last minute. GrayWolf not answering is no figure,
never a zero.

It also says in SYSLOG when GrayWolf's position log goes off or on again
(aprs.position_log, logged): asked as CORE's row asks it (history.log_enabled,
once a minute); off at the first look is said too, on only as a change.
"""
import collections
import json
import re
import threading
import time
import urllib.request
from pathlib import Path

STATS = Path("/run/oasis-aprs-feed/stats.json")
POLL_S = 5
STALE_S = 15
HEARTBEAT_S = 30
NOMINAL = 48000
TOPIC = "aprs.flow"
METRICS = "http://127.0.0.1:8080/metrics"
WINDOW_S = 60               # the packets a minute are counted over this
MIN_SPAN_S = 30             # under this much history the figure is not said
_FRAMES_RE = re.compile(r"^graywolf_rx_frames_total(?:\{[^}]*\})?\s+([0-9.eE+]+)\s*$", re.M)
LOG_TOPIC = "aprs.position_log"
LOG_SYSLOG = {False: ("aprs.syslog.pos_db_off", "warning"), True: ("aprs.syslog.pos_db_on", "info")}


def measure(path=STATS, now=None):
    now = time.time() if now is None else now
    out = {"flowing": None, "device": None, "level": None, "lead": None, "reading": None, "quality": None}
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return out                              # not running
    out["device"] = doc.get("device")
    if now - doc.get("at", 0) > STALE_S:
        return dict(out, flowing=False, level=0.0)
    sps = doc.get("samples_per_s", 0)
    audio = doc.get("audio")
    rate = {"key": "aprs.reading", "vars": {"khz": round(sps / 1000)}}
    if isinstance(audio, int) and sps > 0:          # the audio's level (TUNE's 0-100) left, the rate right
        return dict(out, flowing=True, level=min(1.0, audio / 100), reading=rate,
                    lead={"key": "aprs.lead", "vars": {"level": audio}})
    return dict(out, flowing=sps > 0, level=min(1.0, round(sps / NOMINAL, 2)), reading=rate)


def frames(text):
    """The frames GrayWolf has received on the air, every channel, or None."""
    found = _FRAMES_RE.findall(text or "")
    try:
        return int(sum(float(v) for v in found)) if found else None
    except ValueError:
        return None


def fetch(url=METRICS, timeout=2):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return frames(r.read(1 << 20).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None


class Packets:
    """Packets a minute from a running total: what it grew over the last
    WINDOW_S. A total that went down is GrayWolf restarted: the count starts again."""

    def __init__(self):
        self.seen = collections.deque()             # (when, total)

    def add(self, total, now):
        if total is None:
            return
        if self.seen and total < self.seen[-1][1]:
            self.seen.clear()
        self.seen.append((now, total))
        while len(self.seen) > 1 and self.seen[1][0] <= now - WINDOW_S:
            self.seen.popleft()

    def clear(self):
        self.seen.clear()

    def per_min(self, now):
        """None until MIN_SPAN_S of history, or when the last total is older than that."""
        if len(self.seen) < 2 or now - self.seen[-1][0] > MIN_SPAN_S:
            return None
        (t0, n0), (t1, n1) = self.seen[0], self.seen[-1]
        return round((n1 - n0) * 60 / (t1 - t0)) if t1 - t0 >= MIN_SPAN_S else None


def with_packets(data, per_min):
    """The flow with the packets a minute as its reading; the rate joins the lead."""
    if per_min is None or not data.get("flowing"):
        return data
    rate, lead = data["reading"], data.get("lead")
    lead = {"key": "aprs.lead_rate", "vars": {**lead["vars"], **rate["vars"]}} if lead else rate
    return dict(data, lead=lead, reading={"key": "aprs.packets", "vars": {"n": per_min}})


class Flow:
    def __init__(self, kinds, publish, watcher=None, measure=measure, start=True, log_enabled=None, frames=fetch):
        self.publish, self.measure = publish, measure
        self.frames, self.packets = frames, Packets()
        self.last, self.sent_at = None, None
        if log_enabled is None:
            from oasis.plugins.aprs import history
            log_enabled = history.log_enabled
        self.log_enabled, self.log_was = log_enabled, None
        self.lock = threading.Lock()
        if start:
            threading.Thread(target=self._run, daemon=True, name="aprs-flow").start()

    def handle(self, call, args, source):
        from oasis.state.client import Refused
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        with self.lock:
            self.sent_at = None
        self.tick()

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        data = self.measure()
        if data.get("flowing"):
            self.packets.add(self.frames(), now)
            data = with_packets(data, self.packets.per_min(now))
        else:
            self.packets.clear()                # a feed that stopped starts its minute again
        with self.lock:
            if data != self.last or self.sent_at is None or now - self.sent_at >= HEARTBEAT_S:
                self.last, self.sent_at = data, now
                self.publish(TOPIC, data)

    def watch_log(self):
        """SYSLOG when the position log goes off, or on again after off."""
        now = self.log_enabled()
        if now is None or now == self.log_was or (self.log_was is None and now):
            self.log_was = now if now is not None else self.log_was
            return
        self.log_was = now
        key, level = LOG_SYSLOG[now]
        self.publish(LOG_TOPIC, {"enabled": now, "syslog": key}, level)

    def _run(self):
        while True:
            try:
                self.tick()
                self.watch_log()
            except Exception as exc:
                print(f"oasis-detect: aprs flow: {exc!r}", flush=True)
            time.sleep(POLL_S)
