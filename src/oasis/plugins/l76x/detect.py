"""The L76X, seen through gpsd (detect method "gpsd"). Nothing enumerates a
GPS on the header's UART: the port is there whether or not a HAT is, and
probing it would fight gpsd for its bytes. So the L76X is present when gpsd
has the UART /dev/oasis-l76x names and has recognised a receiver on it (its
DEVICE carries a "driver" only once NMEA came through), absent when gpsd
answers without it, unknown while gpsd does not answer.

gpsd pushes DEVICES and DEVICE as they change (?WATCH): no polling. Plain
Python, no gpsd client library, as the gps plugin's reader.
"""
import json
import os
import socket
import threading
import time

HOST, PORT = "127.0.0.1", 2947
RETRY_S = 5
LINK = "/dev/oasis-l76x"


def node(link=LINK):
    """The device gpsd opens for the L76X (/dev/ttyS0 on a Pi 4), or None without the UART."""
    return os.path.realpath(link) if os.path.exists(link) else None


class Seen:
    """gpsd's device reports in, whether the L76X is there out: True, False, None."""

    def __init__(self, node_fn=node):
        self.node_fn = node_fn
        self.devices = None             # path -> driver (None until identified); None until gpsd answers

    def feed(self, msg):
        kind = msg.get("class")
        if kind == "DEVICES":
            self.devices = {d["path"]: d.get("driver") for d in msg.get("devices", []) if d.get("path")}
        elif kind == "DEVICE" and msg.get("path"):
            self.devices = dict(self.devices or {})
            if msg.get("activated"):
                self.devices[msg["path"]] = msg.get("driver") or self.devices.get(msg["path"])
            else:
                self.devices.pop(msg["path"], None)

    def answer(self):
        if self.devices is None:
            return None
        here = self.node_fn()
        return bool(here) and bool(self.devices.get(here))


class Watcher:
    method = "gpsd"

    def __init__(self, kinds, connect=None, clock=time.monotonic):
        self.kinds = [k for k, s in kinds.items() if "gpsd" in s.get("detect", {})]
        self.seen = Seen()
        self.connect = connect or (lambda: socket.create_connection((HOST, PORT), timeout=10))
        self.clock = clock
        self.lock = threading.Lock()
        self.rfd, self.wfd = os.pipe()
        self.last = None

    # -- the detector's side --------------------------------------------------------

    def wanted(self):
        return bool(self.kinds)

    def fileno(self):
        return self.rfd

    def drain(self):
        try:
            os.read(self.rfd, 4096)
        except OSError:
            pass

    def unknown_kinds(self):
        with self.lock:
            return set(self.kinds) if self.seen.answer() is None else set()

    def sightings(self):
        """[(kind, identity, info)]: the L76X is one per station (fixed)."""
        with self.lock:
            here = self.seen.answer()
            return [(k, None, {"tty": self.seen.node_fn()}) for k in self.kinds] if here else []

    # -- the reading thread ---------------------------------------------------------------

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="l76x-gpsd").start()
        return self

    def _changed(self):
        answer = self.seen.answer()
        if answer != self.last:
            self.last = answer
            os.write(self.wfd, b"!")

    def feed_line(self, line):
        """One line from gpsd; also called directly by tests."""
        try:
            msg = json.loads(line)
        except ValueError:
            return
        with self.lock:
            self.seen.feed(msg)
        self._changed()

    def _run(self):
        while True:
            try:
                with self.connect() as s:
                    s.sendall(b'?WATCH={"enable":true,"json":true};\n?DEVICES;\n')
                    buf = b""
                    while True:
                        chunk = s.recv(65536)
                        if not chunk:
                            break
                        buf += chunk
                        while b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            self.feed_line(line.decode("utf-8", "replace"))
            except OSError:
                pass
            with self.lock:
                self.seen.devices = None        # gpsd gone: unknown, never absent
            self._changed()
            time.sleep(RETRY_S)
