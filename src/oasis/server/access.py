"""Who may do what from any screen (station access, specs/2026-10-22-station-access-spec.md).

Levels of a request, decided before its handler:

  open      reading anything; operating: tune, the net log, compose
  approved  transmitting and ICS forms: an approved device (common/station_access.py),
            the station's own screen, or a master session
  master    Setup and whatever changes the station: the station PIN

Every GET is open but the device list (CORE). A write's level is declared: core's here (CORE), a plugin's
or a country pack's in its manifest ("access": {"POST /api/x": "open"}). A
write declared nowhere is master: a new route is closed until someone says
otherwise (tests/test_access.py fails on it).

The PIN opens a master session: a cookie for this browser, held in this
process only (a restart locks everyone), IDLE_S without a request, MAX_S at
most. No PIN set yet: master only from the station's own screen (loopback),
never "the first browser sets it". The PIN itself is checked by oasis-pin
(root, its own count of wrong tries); this process never sees its hash.
"""
import hashlib
import ipaddress
import secrets
import subprocess
import threading
import time

import sqlite3

from oasis.common import features, privileges, station_access, station_pin

OPEN, APPROVED, MASTER = "open", "approved", "master"
LEVELS = {OPEN, APPROVED, MASTER}
WRITES = {"POST", "PUT", "PATCH", "DELETE"}
COOKIE = "oasis_master"
DEVICE_COOKIE = "oasis_device"          # an approved device's secret (or its request's, while it waits)
DEVICE_MAX_S = 365 * 86400
IDLE_S = 15 * 60
MAX_S = 2 * 3600
CHECK_TIMEOUT_S = 10

CORE = {
    "POST /api/access/unlock": OPEN,
    "POST /api/access/lock": OPEN,
    "POST /api/access/request": OPEN,
    "GET /api/access/requests": MASTER,        # who asked, from where: the master's
    "POST /api/access/requests/<int:rid>/<answer>": MASTER,
    "DELETE /api/access/devices/<int:did>": MASTER,
    "DELETE /api/access/devices": MASTER,
    "POST /api/safety/cancel": OPEN,           # an operator must stop a countdown in an emergency
    "POST /api/safety/battery-clock": MASTER,  # the battery clock back to 0: the PIN, or a new battery
    "POST /api/net-log": OPEN,
    "POST /api/forms/save": OPEN,              # an ICS form's kind: approved, with approved devices (step 4)
    "POST /api/hardware/intent": APPROVED,     # START/STOP: an approved device or the PIN; reading STATION stays open (2026-10-23)
    "POST /api/hardware/connect": MASTER,
    "POST /api/hardware/drop": MASTER,
    "POST /api/hardware/params": MASTER,
    "POST /api/diag/verify": OPEN,             # VERIFY and READ only read (the maintainer, 2026-10-23)
    "POST /api/diag/storage": OPEN,
    "POST /api/diag/report": MASTER,
    "PUT /api/announcements/<owner>/<rid>": MASTER,
    "DELETE /api/announcements/<owner>/<rid>": MASTER,
    "POST /api/data/refresh": MASTER,
    "PUT /api/station": MASTER,
    "PUT /api/maps/<source>/<name>.pmtiles": MASTER,
    "POST /api/wifi/connect": MASTER,
    "POST /api/wifi/forget": MASTER,
    "POST /api/setup/queue": MASTER,
    "POST /api/setup/queue/run": MASTER,
    "POST /api/setup/update": MASTER,
    "POST /api/setup/reboot": MASTER,
    "POST /api/setup/factory-reset": MASTER,
    "POST /api/setup/plan": MASTER,
    "POST /api/setup/features": MASTER,
}


def level(method, rule, owner=None, manifest=None):
    """The level of a request: method, its URL rule ("/api/x/<id>"), and the
    plugin or country pack whose route it is (None for core)."""
    key = f"{method} {rule}"
    if owner is None and key in CORE:
        return CORE[key]
    if method not in WRITES:
        return OPEN
    if owner is None:
        return MASTER
    declared = ((manifest or features.manifest)(owner) or {}).get("access") or {}
    found = declared.get(key)
    return found if found in LEVELS else MASTER


def loopback(addr):
    """The station's own screen (the kiosk, a browser on the station itself)."""
    try:
        return ipaddress.ip_address(addr or "").is_loopback
    except ValueError:
        return False


class Sessions:
    """Master sessions: the cookie's SHA-256 -> (opened, last seen)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.open = {}

    @staticmethod
    def _key(token):
        return hashlib.sha256(str(token or "").encode()).hexdigest()

    def new(self):
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self.lock:
            self.open[self._key(token)] = (now, now)
        return token

    def valid(self, token, touch=True):
        if not token:
            return False
        key, now = self._key(token), self.clock()
        with self.lock:
            got = self.open.get(key)
            if got is None:
                return False
            opened, seen = got
            if now - seen > IDLE_S or now - opened > MAX_S:
                del self.open[key]
                return False
            if touch:
                self.open[key] = (opened, now)
            return True

    def end(self, token):
        with self.lock:
            self.open.pop(self._key(token), None)


SESSIONS = Sessions()


NO_PIN, NEEDS_PIN, NEEDS_DEVICE = "no_pin", "needs_pin", "needs_device"


def allowed(lvl, addr, token, pin_set=None, sessions=SESSIONS, device=None):
    """None when the request may go on, else why not: NO_PIN (none set, and not
    the station's own screen), NEEDS_PIN (no master session) or NEEDS_DEVICE
    (approved: not an approved device). device: the approved device's name, or None."""
    if lvl == OPEN:
        return None
    if lvl == APPROVED:
        if device or loopback(addr) or sessions.valid(token):
            return None
        return NEEDS_DEVICE
    pin_set = station_pin.is_set() if pin_set is None else pin_set
    if not pin_set:
        return None if loopback(addr) else NO_PIN
    return None if sessions.valid(token) else NEEDS_PIN


def check_pin(pin, run=subprocess.run):
    """("ok"|"wrong"|"wait"|"unset"|"error", seconds to wait): oasis-pin --check, the PIN on stdin."""
    try:
        r = run(["sudo", "-n", str(privileges.helper_path("pin")), "--check"], input=f"{pin}\n",
                capture_output=True, text=True, timeout=CHECK_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError, privileges.NotAllowed):
        return "error", 0
    word, _, wait = (r.stdout or "").strip().partition(" ")
    if word not in ("ok", "wrong", "wait", "unset"):
        return "error", 0
    return word, int(wait) if wait.isdigit() else 0


def device_of(secret, addr):
    """The approved device's name for this secret (its last use noted), or None."""
    if not secret:
        return None
    try:
        conn = station_access.connect()
    except (sqlite3.Error, OSError):
        return None
    try:
        dev = station_access.device(conn, secret)
        if dev:
            station_access.touch(conn, dev, addr)
        return dev["name"] if dev else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def who():
    """Who pressed, for a transmission's event (in the station's language): the
    approved device's name, the station's own screen, or the address that holds
    a master session. Only inside a request."""
    from flask import g, request
    from oasis.common import texts
    if getattr(g, "access_device", None):
        return g.access_device
    if loopback(request.remote_addr):
        return texts.render("access.by.station")
    return texts.render("access.by.master", address=request.remote_addr or "?")
