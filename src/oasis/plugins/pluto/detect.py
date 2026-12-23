"""Hardware reached over a network: today the Pluto on eth0 (or on its USB
network adapter). Nothing enumerates it, so it is probed: when a network link
changes (the kernel says so over netlink, no polling), every 5 s for 90 s
after one (a replugged Pluto boots its IIO server after its link), and every
60 s while it answers (the one-poller-per-source watchdog, decision #14).

The probe speaks the radio's own IIO server protocol (iiod, port 30431) in plain
Python: no libiio, no subprocess. Three answers, and the third is the point
(old oasis paid for it):

    True    it answered: present
    False   refused, unreachable, or the name does not resolve: absent
    None    nothing came back in time: unknown, and unknown changes nothing

A probe never runs on the detector's main loop: a stalled radio must never
delay a USB event.
"""
import os
import select
import socket
import threading
import time

NETLINK_ROUTE = 0
RTMGRP_LINK = 1
RTM_NEWLINK, RTM_DELLINK = 16, 17
TIMEOUT_S = 2.0
WATCHDOG_S = 60
AFTER_LINK_S = 2.0
RETRY_S = (5, 10, 20, 30, 60)       # while it does not answer yet (a Pluto boots in 20-30 s)
QUICK_S, QUICK_EVERY_S = 90, 5      # after a link change: every 5 s for 90 s, then RETRY_S


SIOCGIFADDR = 0x8915


def _iface_addresses():
    """{IPv4 address: interface name} for this machine (Linux ioctl; {} elsewhere)."""
    import fcntl
    import struct
    out = {}
    for _, name in socket.if_nameindex():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            raw = fcntl.ioctl(s.fileno(), SIOCGIFADDR, struct.pack("256s", name.encode()[:15]))
            out[socket.inet_ntoa(raw[20:24])] = name
        except OSError:
            pass
        finally:
            s.close()
    return out


def _on_usb(iface, sys_net="/sys/class/net"):
    return "/usb" in os.path.realpath(f"{sys_net}/{iface}/device")


def link_of(local_ip, ifaces=None, on_usb=_on_usb):
    """Which cable a connection went out on: "usb" when the interface is a USB
    device (the Pluto's USB network adapter is the same cable as its USB
    enumeration), "ethernet" for any other wired port."""
    iface = (ifaces if ifaces is not None else _iface_addresses()).get(local_ip)
    if iface is None:
        return "ethernet"
    return "usb" if on_usb(iface) else "ethernet"


def _ask(address, port, timeout):
    """(answer, local address, server version) for one address."""
    try:
        s = socket.create_connection((address, port), timeout=timeout)
    except socket.timeout:
        return None, None, None
    except OSError:
        return False, None, None
    try:
        with s:
            local = s.getsockname()[0]
            s.settimeout(timeout)
            s.sendall(b"VERSION\r\n")
            line = s.makefile("rb").readline()
    except socket.timeout:
        return None, None, None
    except OSError:
        return False, None, None
    return (True, local, line.decode("latin-1").strip()) if line else (False, None, None)


def probe(host, port, timeout=TIMEOUT_S, ask=_ask, link=link_of):
    """(answer, info). Every address the name resolves to is asked: a Pluto on
    both cables answers on its Ethernet address and on its USB adapter's, and
    each answer says which link it came by. info: the first address that
    answered, the server's version, and links ["ethernet", "usb"]."""
    try:
        addresses = sorted({ai[4][0] for ai in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)})
    except (socket.gaierror, UnicodeError):
        return False, {}
    answered, unknown = [], False
    for address in addresses:
        answer, local, version = ask(address, port, timeout)
        if answer:
            answered.append((address, local, version))
        elif answer is None:
            unknown = True
    if answered:
        address, _, version = answered[0]
        links = sorted({link(local) for _, local, _ in answered})
        return True, {"address": address, "iiod": version, "links": links}
    return (None, {}) if unknown else (False, {})


def link_events(message):
    """True when a netlink route message carries a link change."""
    offset = 0
    while offset + 16 <= len(message):
        length = int.from_bytes(message[offset:offset + 4], "little")
        kind = int.from_bytes(message[offset + 4:offset + 6], "little")
        if kind in (RTM_NEWLINK, RTM_DELLINK):
            return True
        if length < 16:
            break
        offset += (length + 3) & ~3
    return False


class Target:
    """One host to probe and what the last probe said."""

    def __init__(self, kind, host, port):
        self.kind, self.host, self.port = kind, host, port
        self.answer, self.info = None, {}
        self.failures = 0


class Watcher:
    """Probes every network kind in the catalogue on its own thread, and wakes
    the detector's loop (through fileno()) when an answer changes."""

    method = "network"

    def __init__(self, kinds, probe_fn=probe, clock=time.monotonic):
        self.targets = [Target(k, s["detect"]["network"]["host"], s["detect"]["network"]["port"])
                        for k, s in kinds.items() if "network" in s.get("detect", {})]
        self.probe_fn, self.clock = probe_fn, clock
        self.lock = threading.Lock()
        self.rfd, self.wfd = os.pipe()
        self.next_at = 0.0          # probe at once on start
        self.quick_until = 0.0      # a link changed: probe often until then
        self.stopping = False
        self.thread = None

    # -- the detector's side --------------------------------------------------------

    def wanted(self):
        return bool(self.targets)

    def fileno(self):
        return self.rfd

    def drain(self):
        try:
            os.read(self.rfd, 4096)
        except OSError:
            pass

    def unknown_kinds(self):
        """The kinds not answered yes or no yet (a radio still booting, or not probed)."""
        with self.lock:
            return {t.kind for t in self.targets if t.answer is None}

    def sightings(self):
        """[(kind, identity, info)] for every target that answered. A network
        kind is one per station (fixed): no identity."""
        with self.lock:
            return [(t.kind, None, dict(t.info, uri=f"ip:{t.host}")) for t in self.targets if t.answer is True]

    # -- the probe thread -------------------------------------------------------------

    def start(self, netlink=True):
        sock = None
        if netlink and hasattr(socket, "AF_NETLINK"):
            sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_ROUTE)
            sock.bind((0, RTMGRP_LINK))
        self.thread = threading.Thread(target=self._run, args=(sock,), daemon=True, name="network-probe")
        self.thread.start()
        return self

    def _run(self, sock):
        while not self.stopping:
            wait = max(0.0, self.next_at - self.clock())
            ready = select.select([sock], [], [], wait)[0] if sock else (time.sleep(wait) or [])
            if ready:
                try:
                    if link_events(sock.recv(65536)):
                        self.link_changed()
                except OSError:
                    self.next_at = self.clock() + AFTER_LINK_S     # lost messages: look again
                continue
            self.probe_all()

    def link_changed(self):
        now = self.clock()
        self.next_at = min(self.next_at, now + AFTER_LINK_S)
        self.quick_until = now + QUICK_S

    def probe_all(self):
        """Probe every target once, schedule the next probe, wake the detector
        if any answer changed. Also called directly by tests."""
        changed, answered = False, False
        for t in self.targets:
            answer, info = self.probe_fn(t.host, t.port)
            with self.lock:
                if answer is None:
                    t.failures += 1               # unknown: keep the last answer
                elif answer != t.answer or (answer and info.get("address") != t.info.get("address")):
                    t.answer, t.info, changed = answer, info, True
                if answer:
                    t.failures, answered = 0, True
                elif answer is False:
                    t.failures += 1
        if answered:
            self.next_at = self.clock() + WATCHDOG_S
        elif self.clock() < self.quick_until:
            self.next_at = self.clock() + QUICK_EVERY_S
        else:
            worst = max((t.failures for t in self.targets), default=1)
            self.next_at = self.clock() + RETRY_S[min(worst, len(RETRY_S)) - 1]
        if changed:
            os.write(self.wfd, b"!")
        return changed
