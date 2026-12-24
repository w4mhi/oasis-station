"""The link to a packet radio on a USB serial cable (an RT-950 Pro running
Ferrite), the one process that opens it. Run by oasis-serkiss as the operator,
no root. Its ends: a pty for kissattach (oasis-serkiss-attach: the kernel AX.25
port `ser`, Winlink), a socket of KISS frames for APRS (oasis-aprs-kiss), and a
rigctld for Pat (rig.py). Which mode the radio is in and who has it: radio.py.

    python3 -m oasis.plugins.ax25.serkiss        # what the unit runs

The cable is the device ax25-configure recorded for the port (DEVICE_FILE), by
its USB socket. It may drop off USB while the radio transmits: the link stays,
with its pty, and opens the cable again when it is back. What was to be sent
meanwhile is dropped, never sent later. It puts nothing of its own on the air.
Stdlib only.
"""
import fcntl
import json
import os
import queue
import select
import signal
import socket
import sys
import termios
import threading
import time
import tty

from oasis.common import db, usbaudio
from oasis.plugins.ax25 import radio as radios
from oasis.plugins.ax25 import rig
from oasis.plugins.ax25.kisspty import publish

PORT = "ser"
DEVICE_FILE = f"/run/oasis-ax25/{PORT}.device"
LINK = "/run/oasis-serkiss/kiss"
SPEED = termios.B115200
LOOK_S = 0.5            # how often a missing cable is looked for
WRITE_S = 5             # a port that takes nothing for this long is lost
FRAME_MAX = 1024        # an AX.25 frame of 330 bytes, every byte escaped, and room
FEND, FESC = b"\xc0", b"\xdb"
TOPIC = "ax25.serial"
STATE_TOPIC = "ax25.radio"          # retained: what the radio is and does, for STATION's checklist
APRS_LINK = "/run/oasis-serkiss/aprs"
STEP_S, IDLE_STEP_S = 0.05, 0.2
SAY_S = 2                           # the live state, at most this often
SETTING_S = 30                      # the station's APRS frequency is read again
GOODBYE_S = 1.5


def socket_of(path=DEVICE_FILE):
    with open(path, encoding="utf-8") as f:
        return str(json.load(f).get("identity") or "")


def well_formed(raw):
    """True for one KISS data frame (between its FENDs) that holds an AX.25 one:
    channel 0, 2 to 10 addresses of letters and digits, a control byte."""
    if not raw.startswith(b"\x00"):
        return False
    body = raw[1:].replace(FESC + b"\xdc", b"\xc0")
    if FESC in body.replace(FESC + b"\xdd", b""):
        return False                                    # an escape of nothing
    body = body.replace(FESC + b"\xdd", FESC)
    end = next((i for i, b in enumerate(body[:70]) if b & 1), None)
    if end is None or end % 7 != 6 or end < 13 or len(body) < end + 2:
        return False
    calls = (body[i:i + 6] for i in range(0, end, 7))
    return all(chr(b >> 1).isascii() and (chr(b >> 1).isalnum() or b == 0x40) for call in calls for b in call)


def kiss(frame):
    return FEND + b"\x00" + frame.replace(FESC, FESC + b"\xdd").replace(FEND, FESC + b"\xdc") + FEND


def frames_of(whole):
    """The AX.25 frames in Frames' output."""
    return [p[1:].replace(FESC + b"\xdc", FEND).replace(FESC + b"\xdd", FESC) for p in whole.split(FEND) if p]


class Frames:
    """The radio's bytes in, its well-formed frames out. While it transmits the
    port carries junk (0xff mostly, measured 2026-12-23), which ends here."""

    def __init__(self):
        self.buf, self.skip = b"", False

    def feed(self, data):
        out = []
        *whole, rest = data.split(FEND)
        for piece in whole:
            raw, skipped = self.buf + piece, self.skip
            self.buf, self.skip = b"", False
            if not skipped and len(raw) <= FRAME_MAX and well_formed(raw):
                out.append(FEND + raw + FEND)
        self.buf += rest
        if len(self.buf) > FRAME_MAX:
            self.buf, self.skip = b"", True             # no frame is this long: junk until the next FEND
        return b"".join(out)


def open_port(path):
    """The serial port, raw at 115200 8N1, ours alone. Raises OSError."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        a = termios.tcgetattr(fd)
        a[0] = a[1] = a[3] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = SPEED
        a[6][termios.VMIN], a[6][termios.VTIME] = 1, 0
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)
    except termios.error as exc:
        os.close(fd)
        raise OSError(*exc.args) from exc
    except OSError:
        os.close(fd)
        raise
    return fd


def _send(fd, data, wait_s=WRITE_S):
    end = time.monotonic() + wait_s
    while data:
        if not select.select([], [fd], [], max(0, end - time.monotonic()))[1]:
            raise OSError("the port takes nothing")
        try:
            data = data[os.write(fd, data):]
        except BlockingIOError:
            continue


class Link:
    """The pty on one side, the cable on the other when it is there.
    find() gives the port's path or None; say(up) hears each change. aprs_hz():
    the radio is asked for its mode, and APRS and Winlink share it (radio.py);
    without it, a KISS radio and nothing more."""

    def __init__(self, master, find, say=lambda up: None, look_s=LOOK_S, aprs_hz=None, rig_at=None, aprs_at=None,
                 changed=lambda: None):
        self.master, self.find, self.say, self.look_s = master, find, say, look_s
        self.radio = radios.Radio(self._to_radio, aprs_hz, self._heard, changed) if aprs_hz else None
        self.rig = rig.Server(self.radio, rig_at) if self.radio and rig_at else None
        self.aprs = Aprs(aprs_at) if self.radio and aprs_at else None
        self.kernel = Frames()
        self.port, self.frames, self.said, self.next = None, Frames(), None, 0.0
        os.set_blocking(master, False)

    def _tell(self, up):
        if up != self.said:
            self.said = up
            self.say(up)

    def _open(self):
        self.next = time.monotonic() + self.look_s
        path = self.find()
        try:
            self.port = open_port(path) if path else None
        except OSError:                                 # there, not ready yet (udev gives it its group after)
            self.port = None
        self.frames = Frames()
        if self.port is not None and self.radio:
            self.radio.start(time.monotonic())
        self._tell(self.port is not None)

    def _lost(self):
        os.close(self.port)
        self.port, self.next = None, time.monotonic() + self.look_s
        self._tell(False)

    def step(self, wait_s=None):
        """One look at every side."""
        if self.port is None and time.monotonic() >= self.next:
            self._open()
        if self.port is None:
            wait_s = min(self.look_s if wait_s is None else wait_s, max(0, self.next - time.monotonic()))
        ends = [e for e in (self.rig, self.aprs) if e]
        ready, _, _ = select.select([fd for fd in (self.master, self.port, *(x for e in ends for x in e.fds()))
                                     if fd is not None], [], [], wait_s)
        now = time.monotonic()
        if self.port in ready:
            self._from_radio(now)
        if self.master in ready:
            self._from_kernel(now)
        if self.radio:
            if self.port is not None:
                self._guarded(self.radio.tick, now)
            if self.aprs:
                for frame in self.aprs.step(ready):
                    self.radio.transmit(radios.APRS, frame, now)
            if self.rig:
                self.rig.step(ready, now, self.port is not None)

    def _guarded(self, act, *args):
        try:
            act(*args)
        except OSError:
            self._lost()

    def _from_radio(self, now):
        try:
            data = os.read(self.port, 4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            return self._lost()
        if self.radio is None:
            return self._to_kernel(self.frames.feed(data))
        self._guarded(self.radio.feed, data, now)
        if self.radio.mode == radios.KISS:
            passed = self.frames.feed(data)
            if passed:
                self.radio.kiss_heard(now)
                self._to_kernel(passed)

    def _from_kernel(self, now):
        try:
            data = os.read(self.master, 4096)
        except OSError:
            return
        if not data or self.port is None:                   # no cable: dropped, never kept for later
            return
        if self.radio is None or self.radio.mode == radios.KISS:
            if self.radio:
                self.radio.kiss_frame(now)
            self._guarded(self._to_radio, data)
            return
        for frame in frames_of(self.kernel.feed(data)):
            self.radio.transmit(radios.WINLINK, frame, now)

    def _to_radio(self, data):
        _send(self.port, data)

    def _heard(self, owner, frame):
        if owner == radios.WINLINK:
            self._to_kernel(kiss(frame))
        elif self.aprs:
            self.aprs.send(kiss(frame))

    def pace(self):
        """How long step() may wait."""
        r = self.radio
        return STEP_S if r and self.port is not None and (r.flying or r.queue or r.waiting) else IDLE_STEP_S

    def goodbye(self):
        """Stopped while Winlink had it: the APRS frequency back, if the radio takes it in time."""
        r = self.radio
        if r is None or self.port is None or r.mode != radios.HYBRID or r.owner != radios.WINLINK:
            return
        done, end = [], time.monotonic() + GOODBYE_S
        self._guarded(r.tune, r.aprs_hz(), radios.APRS, done.append)
        while self.port is not None and not done and time.monotonic() < end:
            self.step(STEP_S)

    def _to_kernel(self, frames):
        try:
            if frames:
                os.write(self.master, frames)
        except BlockingIOError:
            pass                                        # nobody reads the pty yet: nothing to hear it


class Aprs:
    """APRS's end: a socket of KISS frames, one client at a time, the latest."""

    def __init__(self, path):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        os.chmod(path, 0o600)                               # whoever writes here keys the radio
        self.srv.listen(1)
        self.client, self.frames = None, Frames()

    def fds(self):
        return [s for s in (self.srv, self.client) if s is not None]

    def _drop(self):
        if self.client is not None:
            self.client.close()
        self.client, self.frames = None, Frames()

    def step(self, ready):
        """The frames APRS wants sent."""
        if self.client is not None and self.client in ready:
            try:
                data = self.client.recv(4096)
            except BlockingIOError:
                data = None
            except OSError:
                data = b""
            if data:
                return frames_of(self.frames.feed(data))
            if data == b"":
                self._drop()
        if self.srv in ready:
            self._drop()
            self.client, _ = self.srv.accept()
            self.client.setblocking(False)
        return []

    def send(self, data):
        if self.client is not None:
            try:
                self.client.sendall(data)
            except OSError:
                self._drop()


class Setting:
    """The station's APRS frequency in Hz, read again now and then."""

    def __init__(self):
        self.hz, self.at = 144_390_000, float("-inf")

    def __call__(self):
        if time.monotonic() - self.at > SETTING_S:
            self.at = time.monotonic()
            try:
                conn = db.connect_readonly()
                try:
                    self.hz = round(float(db.station_settings(conn)["aprs_frequency"]) * 1e6)
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001 - a busy or absent database: the last one stays
                print(f"oasis-serkiss: the APRS frequency setting: {exc!r}", file=sys.stderr, flush=True)
        return self.hz


class Teller:
    """The radio's state to oasis-state, from its own thread: the link never waits for it."""

    def __init__(self, link, publish=None):
        self.link, self.box, self.last, self.at = link, queue.Queue(), None, float("-inf")
        self.publish = publish or self._publish
        threading.Thread(target=self._run, daemon=True, name="serkiss-teller").start()

    @staticmethod
    def _publish(topic, data, level):
        from oasis.state import client
        client.publish(topic, data, source="oasis-serkiss", level=level)

    def _run(self):
        while True:
            self.publish(*self.box.get())

    def tell(self, now):
        """Each change of mode, owner or hand is said at once, in SYSLOG too; the rest every SAY_S."""
        doc = dict(self.link.radio.state(), cable=self.link.port is not None)
        if not doc["cable"]:
            doc["mode"] = None
        if doc["heard"] is not None:
            doc["heard"] = round(time.time() - (now - doc["heard"]))
        if doc == self.last:
            return
        before, big = self.last or {}, ("mode", "owner", "by_hand", "cable")
        if all(doc[k] == before.get(k) for k in big) and now - self.at < SAY_S:
            return
        if any(doc[k] != before.get(k) for k in big):   # oasis-state drops a repeat; the journal has them all
            print(f"oasis-serkiss: {doc['mode']}, {doc['owner']} on {doc['hz']}{' (by hand)' if doc['by_hand'] else ''}", flush=True)
        self.last, self.at = doc, now
        self.box.put((STATE_TOPIC, doc, None))
        for topic, data, level in told(before, doc):
            self.box.put((topic, data, level))


MODE_TEXT = {radios.KISS: "ax25.syslog.radio_kiss", radios.HYBRID: "ax25.syslog.radio_hybrid",
             radios.OLD: "ax25.syslog.radio_old"}


def told(before, doc):
    """The SYSLOG lines of a change."""
    out = []
    if doc["mode"] != before.get("mode") and doc["mode"] in MODE_TEXT:
        out.append((TOPIC, {"value": doc["mode"], "version": doc["version"] or "?", "syslog": MODE_TEXT[doc["mode"]]},
                    "warning" if doc["mode"] == radios.OLD else "info"))
    mhz = f"{doc['hz'] / 1e6:.3f}" if doc["hz"] else "?"
    if doc["by_hand"] and not before.get("by_hand"):
        out.append((TOPIC, {"value": "by_hand", "mhz": mhz, "syslog": "ax25.syslog.radio_by_hand"}, "warning"))
    if doc["idled"] > before.get("idled", 0):           # its number too: a repeated value is dropped
        out.append((TOPIC, {"value": f"idle {doc['idled']}", "syslog": "ax25.syslog.radio_idle"}, "warning"))
    return out


def _say(socket_name):
    def say(up):
        print(f"oasis-serkiss: the cable on USB socket {socket_name} is {'open' if up else 'not there'}", flush=True)
        from oasis.state import client
        word, key, level = ("up", "ax25.syslog.serial_up", "info") if up else ("down", "ax25.syslog.serial_down", "warning")
        client.publish(TOPIC, {"value": word, "syslog": key}, source="oasis-serkiss", level=level)
    return say


def main():
    try:
        name = socket_of()
    except (OSError, ValueError) as exc:
        print(f"oasis-serkiss: no radio recorded for {PORT} ({exc})", file=sys.stderr)
        return 1
    if not name:
        print(f"oasis-serkiss: the device recorded for {PORT} has no USB socket", file=sys.stderr)
        return 1
    master, slave = os.openpty()                        # the slave stays open: no EIO while kissattach comes and goes
    tty.setraw(slave)
    publish(os.ttyname(slave), LINK)
    link = Link(master, lambda: usbaudio.tty_at(name), _say(name), aprs_hz=Setting(), rig_at=rig.PORT, aprs_at=APRS_LINK)
    teller, stop = Teller(link), []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    while not stop:
        link.step(link.pace())
        teller.tell(time.monotonic())
    link.goodbye()
    return 0


if __name__ == "__main__":
    sys.exit(main())
