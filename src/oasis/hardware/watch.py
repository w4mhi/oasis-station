"""Turn scans into events, and scan when the kernel says something changed.

Edges, not levels, are what consumers react to, but a missed edge must never
leave anyone wrong. So every event comes from comparing one whole scan with
the last one, and the first scan (and the first after the detector could not
look) is also sent whole, as a snapshot: a consumer that just connected learns
everything that is present, and that anything it knows of and is not listed is
absent.

Events (one JSON object per line on the way out):

    {"event": "snapshot", "present": [{kind, identity, info}, ...], "unknown": [kind, ...]}
                                                           kinds not looked for yet: left as they were
    {"event": "settled", "kinds": [kind, ...]}             looked for at last: what is not present is absent
    {"event": "present", "kind", "identity", "info"}       new, or its info changed
    {"event": "absent", "kind", "identity"}
    {"event": "duplicate", "kind", "identity", "ports"}    seen, but not usable
    {"event": "unknown", "source", "error"}                could not look; nothing changes
"""
import errno
import json
import os
import select
import socket
import time
from datetime import datetime, timezone

from oasis.hardware import match, scan

NETLINK_KOBJECT_UEVENT = 15
SUBSYSTEMS = {b"usb", b"sound"}
SETTLE_S = 0.5          # a plug is a burst of events; scan once it is over


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sighting(s):
    out = {"kind": s.kind, "identity": s.identity, "info": s.info}
    if "model" in s.info:
        out["model"] = s.info["model"]      # a Bluetooth TNC's model, kept on its device row
    return out


class Tracker:
    """What was present at the last scan, and the events a new scan makes."""

    def __init__(self):
        self.present = None             # None: no scan yet, or the last one could not look
        self.duplicates = {}
        self.unknown = set()            # kinds a source has not looked for yet

    def update(self, sightings, duplicates, unknown=()):
        now = {s.key: s for s in sightings}
        dups = {(d.kind, d.identity): d for d in duplicates}
        unknown = set(unknown)
        events = []
        if self.present is None:
            # A network radio not probed yet is unknown, never absent: absent
            # stopped RADIO on the Pluto at every oasis-detect start.
            events.append({"event": "snapshot", "present": [_sighting(s) for s in sightings],
                           "unknown": sorted(unknown)})
        else:
            for key, s in now.items():
                old = self.present.get(key)
                if old is None or old.info != s.info:
                    events.append({"event": "present", **_sighting(s)})
            for key in self.present.keys() - now.keys():
                events.append({"event": "absent", "kind": key[0], "identity": key[1]})
        for key, d in dups.items():
            if key not in self.duplicates or self.duplicates[key].ports != d.ports:
                events.append({"event": "duplicate", "kind": d.kind, "identity": d.identity, "ports": d.ports})
        settled = self.unknown - unknown
        if settled and self.present is not None:
            events.append({"event": "settled", "kinds": sorted(settled)})
        self.present, self.duplicates, self.unknown = now, dups, unknown
        return events

    def cannot_look(self, source, error):
        self.present = None
        return [{"event": "unknown", "source": source, "error": str(error)}]


def scan_once(sys_root="/sys", extra=(), dt_root="/proc/device-tree"):
    return match.match(scan.usb_devices(sys_root), scan.sound_cards(sys_root), extra=extra,
                       hat=scan.hat(dt_root))


def _extra(sources):
    return [(k, i, info, s.method) for s in sources or () for k, i, info in s.sightings()]


def _unknown(sources):
    """The kinds a source has not looked for yet (unknown_kinds(), when it has one)."""
    return set().union(*(s.unknown_kinds() for s in sources or () if hasattr(s, "unknown_kinds")))


def step(tracker, sys_root="/sys", sources=()):
    try:
        sightings, duplicates = scan_once(sys_root, _extra(sources))
    except scan.CannotLook as exc:
        return tracker.cannot_look("sysfs", exc)
    return tracker.update(sightings, duplicates, _unknown(sources))


def emit(events, out):
    for e in events:
        out.write(json.dumps({**e, "at": _now()}) + "\n")
    out.flush()


def _uevent_socket():
    sock = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, NETLINK_KOBJECT_UEVENT)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind((0, 1))                   # group 1: the kernel's own events, no root needed
    return sock


def _relevant(message):
    for field in message.split(b"\0"):
        if field.startswith(b"SUBSYSTEM="):
            return field[len(b"SUBSYSTEM="):] in SUBSYSTEMS
    return False


def watch(out, sys_root="/sys", publisher=None, sources=(), on_connect=None):
    """Scan now, then again after every burst of USB or sound events. Runs
    until killed. Linux only: the kernel's hotplug events come over netlink.

    With a publisher (oasis-state's socket), every event also goes there, and
    each (re)connection starts with a fresh snapshot: whatever was missed while
    oasis-state was down is in it. on_connect() runs after each one too: a
    provider's retained state (the paired Bluetooth devices) is sent again.

    The publisher's socket also brings requests for the calls oasis-detect
    provides; publisher.read() answers them here, on this loop, so a request
    handler must only start work, never wait for it."""
    tracker = Tracker()

    def flush(events):
        emit(events, out)
        if publisher is not None:
            for e in events:
                if not publisher.send("hardware.detect", e):
                    break           # down: the snapshot on reconnect covers what is lost

    def resync():
        nonlocal tracker
        tracker = Tracker()
        flush(step(tracker, sys_root, sources))
        if on_connect is not None and publisher is not None and publisher.connected:
            on_connect()

    if publisher is not None:
        publisher.connect()
    resync()
    sock = _uevent_socket()
    while True:
        waiting = publisher is not None and not publisher.connected
        # The publisher's own socket is watched too: oasis-state going away
        # must be noticed now, not at the next plug (on .46 a restart went
        # unnoticed for three minutes, and the first plug after it was lost).
        watched = [sock] + ([publisher.sock] if publisher is not None and publisher.connected else []) \
            + list(sources)
        ready, _, _ = select.select(watched, [], [], publisher.wait() if waiting else None)
        if publisher is not None and publisher.connected and publisher.sock in ready:
            publisher.read()
            continue
        woken = [s for s in sources if s in ready]
        if woken:
            for s in woken:
                s.drain()               # a polled device came or went
            flush(step(tracker, sys_root, sources))
            continue
        if waiting and publisher.due() and publisher.connect():
            resync()
        if sock not in ready:
            continue
        dirty = False
        deadline = None
        while True:
            timeout = None if deadline is None else max(0.0, deadline - time.monotonic())
            ready, _, _ = select.select([sock], [], [], timeout)
            if not ready:
                break
            try:
                if _relevant(sock.recv(65536)):
                    dirty = True
            except OSError as exc:
                if exc.errno != errno.ENOBUFS:
                    raise
                dirty = True            # events were lost: only a full scan is safe
            deadline = time.monotonic() + SETTLE_S
        if dirty:
            flush(step(tracker, sys_root, sources))


def available():
    return hasattr(socket, "AF_NETLINK") and os.path.isdir("/sys/bus/usb")
