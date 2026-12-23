"""The GPS reading, from gpsd, and what keeps the clock, from chrony. Runs in
oasis-detect (manifest "provides"), publishes:

  gps.fix      retained: the reading now; cleared when oasis-detect goes
  gps.fix_changed, gps.clock_changed   logged: the history SYSLOG shows

gpsd speaks JSON on 127.0.0.1:2947; plain Python, no gpsd client library.

gpsd's output is not a reading until it is gated. Three rules, each found on
pi5draws' real receiver (old oasis, 2026-08-30), invisible to fixtures:

  - hdop 0.0 is gpsd's NO-VALUE sentinel, not an ideal fix: shown only with
    mode >= 2 and hdop > 0.
  - gpsd keeps sending the last lat/lon after the fix drops: a position only
    with mode >= 2 (altitude with 3), never from a dead fix.
  - Most SKY reports carry no satellite counts: the last counts are carried
    forward with their own age, at most SKY_KEEP_S, never as fresh.

A receiver that hears no satellite at all is told apart from one still
acquiring (hears_nothing): the first means the antenna, and waiting will not
fix it. It is either a satellite list that is empty (a receiver that sends GSV
with none in view) or SKY reports flowing for SKY_KEEP_S with no list at all:
the DRAWS board's SkyTraq sends no GSV until it hears one (.46, 2026-10-02:
every SKY bare, no fix, the receiver's own date still its 2006 default).

A fix change is logged only once it has held for HOLD_S, so a receiver at the
edge of a fix does not fill the history.
"""
import json
import shutil
import socket
import subprocess
import threading
import time

from oasis.state.client import Refused

HOST, PORT = "127.0.0.1", 2947
RETRY_S = 5
SKY_KEEP_S = 60
TPV_KEEP_S = 10         # no TPV for this long: the mode is no longer known
HOLD_S = 5
CLOCK_HOLD_S = 90       # chrony takes ~30 s to sync after a boot: "never set" then is not news
CLOCK_EVERY_S = 30
HEARTBEAT_S = 10
FIXES = {3: "3d", 2: "2d"}

# What SYSLOG says (keys in the plugin's language file) and how much it matters.
FIX_SYSLOG = {"3d": ("gps.syslog.fix_3d", "info"), "2d": ("gps.syslog.fix_2d", "info"),
              "none": ("gps.syslog.no_fix", "warning")}
CLOCK_SYSLOG = {"pps": ("gps.syslog.clock_pps", "info"), "gps": ("gps.syslog.clock_gps", "info"), "ntp": ("gps.syslog.clock_ntp", "info"),
                "holdover": ("gps.syslog.clock_holdover", "info"),
                "none": ("gps.syslog.clock_none", "warning")}


def parse_sources(text):
    """chrony's selected source from `chronyc -n -c sources`: "pps" (a GPS's
    pulse, the second's edge), "gps" (its NMEA time), "ntp" (a server or
    peer), or None when none is selected."""
    for line in (text or "").splitlines():
        fields = line.split(",")
        if len(fields) > 2 and fields[1] == "*":
            if fields[0] != "#":
                return "ntp"
            return "pps" if fields[2] == "PPS" else "gps"
    return None


def parse_tracking(text):
    """True when `chronyc -c tracking` says the clock was ever synchronised."""
    fields = (text or "").strip().split(",")
    return bool(fields) and fields[-1].strip() != "Not synchronised" and fields[0] not in ("", "00000000")


def time_source(run):
    """pps, gps, ntp, holdover (synchronised once, no source now: running free, which
    an offline station is supposed to do), none, or None when chrony cannot be
    asked."""
    sources = run(["chronyc", "-n", "-c", "sources"])
    if sources is None:
        return None
    selected = parse_sources(sources)
    if selected:
        return selected
    return "holdover" if parse_tracking(run(["chronyc", "-c", "tracking"])) else "none"


def _run(argv, timeout=5):
    if shutil.which(argv[0]) is None:
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _sans_age(data):
    return None if data is None else {k: v for k, v in data.items() if k != "sats_age_s"}


# The station's order on a tie: DRAWS, L76X (gpsd opens the UART by its kernel
# name), USB, then a radio's GPS (the cat plugin's name), which is never first
# while another has as good a fix.
ORDER = (("/dev/ttySC",), ("/dev/ttyS0", "/dev/ttyAMA0"), None, ("/dev/oasis-cat-gps",))


def _order(path):
    for i, prefixes in enumerate(ORDER):
        if prefixes and (path or "").startswith(prefixes):
            return i
    return ORDER.index(None)


def _rank(path, mode=None):
    """Which receiver the reading shows when there are several: the best fix
    first (3D, then 2D, then none), then the station's ORDER, then by name.

    The fix comes first for the field swap: a DRAWS GPS whose antenna has
    failed and a USB GPS plugged in beside it; the card showed the DRAWS
    one's NO FIX while the USB one had a 3D fix."""
    return (-(mode or 0), _order(path), path or "")


class Receiver:
    """One receiver's reports: two receivers' fixes must never be mixed."""

    def __init__(self):
        self.mode = None
        self.tpv = {}
        self.tpv_at = None
        self.hdop = None
        self.sats = None            # (used, seen)
        self.sky_at = None          # the last SKY with counts
        self.sky_first_at = None    # the first SKY of any kind
        self.sky_any_at = None      # the last SKY of any kind


class Fix:
    """gpsd's reports in, the gated reading of the receiver shown out."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.receivers = {}         # device path -> Receiver
        self.devices = None         # gpsd's DEVICES: the receivers it has now

    def shown(self):
        paths = self.devices if self.devices else [p for p in self.receivers if p]
        return min(paths, key=lambda p: _rank(p, self._mode(p))) if paths else None

    def _mode(self, path):
        """A receiver's fix mode now, or None when its TPV is too old to say."""
        r = self.receivers.get(path)
        if r is None or r.tpv_at is None or self.clock() - r.tpv_at >= TPV_KEEP_S:
            return None
        return r.mode

    def _receiver(self, msg):
        # A report without a device (rare) belongs to the receiver shown.
        path = msg.get("device") or self.shown() or ""
        if path and path not in self.receivers and "" in self.receivers:
            self.receivers[path] = self.receivers.pop("")   # what came before it had a name
        return self.receivers.setdefault(path, Receiver())

    def feed(self, msg):
        kind = msg.get("class")
        if kind == "TPV":
            r = self._receiver(msg)
            r.mode, r.tpv, r.tpv_at = msg.get("mode", 0), msg, self.clock()
        elif kind == "SKY":
            r = self._receiver(msg)
            now = self.clock()
            r.sky_any_at = now
            if r.sky_first_at is None:
                r.sky_first_at = now
            if msg.get("hdop") is not None:
                r.hdop = msg["hdop"]
            used, seen = msg.get("uSat"), msg.get("nSat")
            if used is None and isinstance(msg.get("satellites"), list):
                sats = msg["satellites"]
                used, seen = sum(1 for s in sats if s.get("used")), len(sats)
            if used is not None and seen is not None:
                r.sats, r.sky_at = (used, seen), now
        elif kind == "DEVICES":
            self.devices = [d.get("path") for d in msg.get("devices", []) if d.get("path")]
        elif kind == "DEVICE" and msg.get("path"):
            # One receiver came or went. gpsd says which by "activated": a
            # time while it is open, absent or 0 once it is closed. Only the
            # full DEVICES list was read before, so an unplugged u-blox stayed
            # counted on .46 (2026-10-01).
            path = msg["path"]
            devices = [p for p in (self.devices or []) if p != path]
            if msg.get("activated"):
                devices.append(path)
            else:
                self.receivers.pop(path, None)
            self.devices = devices

    def each(self):
        """Every receiver gpsd has: its fix ("3d", "2d", "none"), or None while it sends no TPV."""
        paths = self.devices if self.devices else [p for p in self.receivers if p]
        out = {}
        for p in paths:
            mode = self._mode(p)
            out[p] = None if mode is None else FIXES.get(mode, "none")
        return out

    def reading(self):
        now = self.clock()
        path = self.shown()
        r = self.receivers.get(path) or Receiver()
        mode = r.mode if r.tpv_at is not None and now - r.tpv_at < TPV_KEEP_S else None
        out = {"mode": mode, "fix": None if mode is None else FIXES.get(mode, "none"),
               "device": path or None, "receivers": len(self.devices or self.receivers),
               "sats_used": None, "sats_seen": None, "sats_age_s": None,
               "hdop": None, "lat": None, "lon": None, "alt_m": None, "hears_nothing": False,
               "each": self.each()}
        counted = r.sky_at is not None and now - r.sky_at <= SKY_KEEP_S
        if counted:
            out["sats_used"], out["sats_seen"] = r.sats
            out["sats_age_s"] = round(now - r.sky_at)
        if mode is not None and mode < 2:
            if counted:
                out["hears_nothing"] = r.sats[1] == 0
            else:
                out["hears_nothing"] = (r.sky_any_at is not None and now - r.sky_any_at < TPV_KEEP_S
                                        and now - r.sky_first_at >= SKY_KEEP_S)
        if mode is not None and mode >= 2:
            out["lat"], out["lon"] = r.tpv.get("lat"), r.tpv.get("lon")
            if r.hdop is not None and r.hdop > 0:
                out["hdop"] = r.hdop
            if mode >= 3:
                out["alt_m"] = r.tpv.get("altMSL", r.tpv.get("alt"))
        return out


class Reader:
    """The provider: a thread reading gpsd, publishing on change, every
    HEARTBEAT_S regardless, and chrony's source every CLOCK_EVERY_S."""

    def __init__(self, kinds, publish, watcher=None, run=_run, clock=time.monotonic, start=True):
        self.publish, self.run, self.clock = publish, run, clock
        self.fix = Fix(clock)
        self.gpsd = None            # True: answering; False: not; None: not asked yet
        self.source = None
        self.source_at = None
        self.last = None
        self.sent_at = None
        self.logged = {"fix": None, "clock": None}
        self.pending = {}           # what -> (value, since)
        self.lock = threading.RLock()     # the reader thread and a reconnect both tick
        if start:
            threading.Thread(target=self._run, daemon=True, name="gps-reader").start()

    def handle(self, call, args, source):
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        with self.lock:
            self.sent_at = None
            self.tick()

    # -- the loop --------------------------------------------------------------------

    def _run(self):
        while True:
            try:
                with socket.create_connection((HOST, PORT), timeout=RETRY_S) as s:
                    s.sendall(b'?WATCH={"enable":true,"json":true};\n')
                    self.gpsd = True
                    self._read(s)
            except OSError:
                pass
            self.gpsd = False
            self.tick()
            time.sleep(RETRY_S)

    def _read(self, s):
        s.settimeout(1.0)
        buf = b""
        while True:
            try:
                data = s.recv(65536)
                if not data:
                    return
                buf += data
            except socket.timeout:
                pass
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    self.fix.feed(msg)
            self.tick()

    def tick(self):
        """Publish what changed; log what changed and held."""
        with self.lock:
            now = self.clock()
            if self.source_at is None or now - self.source_at >= CLOCK_EVERY_S:
                self.source, self.source_at = time_source(self.run), now
            data = dict(self.fix.reading(), gpsd=self.gpsd, time_source=self.source)
            # The counts' age changes every second: it rides along, it does not
            # make a reading new (otherwise every browser gets 1 Hz events).
            if (_sans_age(data) != _sans_age(self.last) or self.sent_at is None
                    or now - self.sent_at >= HEARTBEAT_S):
                self.last, self.sent_at = data, now
                self.publish("gps.fix", data)
            self._history("fix", data["fix"] if self.gpsd else None, data, FIX_SYSLOG, "gps.fix_changed", HOLD_S)
            self._history("clock", data["time_source"], data, CLOCK_SYSLOG, "gps.clock_changed", CLOCK_HOLD_S)

    def _history(self, what, value, data, words, topic, hold):
        if value is None:
            self.pending.pop(what, None)
            return
        if value == self.logged[what]:
            self.pending.pop(what, None)
            return
        seen, since = self.pending.get(what, (None, None))
        if seen != value:
            self.pending[what] = (value, self.clock())
            return
        if self.clock() - since < hold:
            return
        self.pending.pop(what, None)
        self.logged[what] = value
        key, level = words[value]
        sats = data.get("sats_used")
        self.publish(topic, {"value": value, "syslog": key, "sats": "—" if sats is None else sats,
                             "device": data.get("device")}, level)
