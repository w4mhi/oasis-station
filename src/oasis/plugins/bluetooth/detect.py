"""Bluetooth KISS TNCs: paired devices that offer the Serial Port profile.

Nothing announces a radio being switched on, so this source polls, one poller
for the whole source (decision #14), each device on its own schedule:

  - absent: every 20 s. A radio that is off or out of range pays nothing (the
    page times out on the Pi's side), so it is found soon after it comes on;
  - present: every 120 s, because each query wakes a battery TNC. Switching
    it off shows within two minutes while idle (and at once once a service
    holds its link, when services exist).

  - Known: paired devices whose UUIDs include Serial Port (0x1101), from
    bluetoothctl. Re-read only when it can have changed: after a pairing or
    removal through OASIS (nudge), and every PAIRED_S for one done by hand.
    A radio's services are read once, the first time it is in the list (they
    used to be re-read for every paired radio every cycle, at least every 20 s).
  - Present: an SDP query finds the Serial Port record; its RFCOMM channel is
    live info, never a setting (TH-D75: 2, its Headset service is on 1;
    Mobilinkd TNC3: 6). Two tries: on .46 one query was refused and the next
    one in the same second answered.
  - Absent: refused or host down, twice. Unknown: no answer in time, or
    bluetoothctl could not be asked; unknown changes nothing.

Services open the RFCOMM link themselves, as the operator: on .46 a plain
Python socket connected to both radios with no rfcomm binding and no root.
"""
import os
import re
import shutil
import subprocess
import threading
import time

SERIAL_PORT_UUID = "00001101-0000-1000-8000-00805f9b34fb"
PRESENT_S = 120
ABSENT_S = 20
TIMEOUT_S = 15
PAIRED_S = 300          # a radio paired by hand, outside OASIS, is seen within this


def _run(argv, timeout=TIMEOUT_S):
    """stdout, or None when the tool is missing or did not answer in time."""
    if shutil.which(argv[0]) is None:
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout + r.stderr


def parse_paired(text):
    """[(mac, name)] from `bluetoothctl devices Paired`."""
    return [(m.group(1).upper(), m.group(2).strip())
            for m in re.finditer(r"^Device ([0-9A-Fa-f:]{17}) (.*)$", text or "", re.M)]


def offers_serial_port(info_text):
    return SERIAL_PORT_UUID in (info_text or "").lower()


AUDIO_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"     # A2DP sink: it plays what it is sent


def parse_info(text):
    """{"name", "audio", "connected"} from `bluetoothctl info <mac>`: audio is a
    device that plays sound (an A2DP sink, or BlueZ's audio-* icon); a radio's
    Headset AG is the other side and is not. The name is "" when only the
    alias stands in for it."""
    text = text or ""
    field = lambda k: (re.search(rf"^\s*{k}: (.*)$", text, re.M) or [None, ""])[1].strip()   # noqa: E731
    return {"name": field("Name"), "audio": AUDIO_SINK_UUID in text.lower() or field("Icon").startswith("audio-"),
            "connected": field("Connected") == "yes"}


def parse_sdp(text):
    """The RFCOMM channel of the Serial Port record in `sdptool browse` output,
    True/False/None-style: (answer, channel).

    answer True: the device answered (channel may still be None if it offers no
    Serial Port record); False: refused or host down; None: nothing to judge."""
    if not text:
        return None, None
    channel = None
    for record in re.split(r"\n\s*\n", text):
        classes = re.search(r"Service Class ID List:(.*?)(?:\n\S|\Z)", record, re.S)
        if classes and "(0x1101)" in classes.group(1):
            m = re.search(r"Channel: (\d+)", record)
            if m:
                channel = int(m.group(1))
                break
    if channel is not None or "Service Name" in text or "Service RecHandle" in text:
        return True, channel
    if re.search(r"Connection refused|Host is down|No route to host|Connection timed out", text):
        return False, None
    return None, None


def model_of(name, models):
    """The catalogue model whose match is in the device name (case-insensitive)."""
    for key, spec in (models or {}).items():
        if spec.get("match", "").lower() in (name or "").lower():
            return key
    return None


class Watcher:
    """Probes every paired Serial Port device on its own thread and wakes the
    detector's loop (fileno()) when one comes or goes."""

    method = "bluetooth"

    def __init__(self, kinds, run=_run, clock=time.monotonic):
        self.kinds = {k: s for k, s in kinds.items() if "bluetooth" in s.get("detect", {})}
        self.run, self.clock = run, clock
        self.lock = threading.Lock()
        self.found = {}             # mac -> (kind, info)
        self.due = {}               # mac -> when it is next probed
        self.paired = None          # [(mac, name)] offering Serial Port, or None: read it
        self.paired_at = None
        self.serial = {}            # mac -> offers Serial Port (read once per radio)
        self.rfd, self.wfd = os.pipe()
        self.wake = threading.Event()
        self.thread = None
        self.looked = False         # until the first full look, nothing found is not absent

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
        return set() if self.looked else set(self.kinds)

    def sightings(self):
        with self.lock:
            return [(kind, mac, dict(info)) for mac, (kind, info) in self.found.items()]

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="bluetooth-probe")
        self.thread.start()
        return self

    def _run(self):
        while True:
            self.probe_all()
            now = self.clock()
            # Wake for the next device due, and at least every ABSENT_S (the
            # paired list itself is read only when due, see _paired).
            self.wake.wait(max(1.0, min([d - now for d in self.due.values()] + [ABSENT_S])))
            self.wake.clear()

    def nudge(self, mac=None):
        """Probe now, not at its turn: a radio just paired or removed. The
        paired list is read again too."""
        self.paired = None
        if mac is None:
            self.due.clear()
        else:
            self.due.pop(mac, None)
            self.serial.pop(mac, None)          # a re-paired radio: read its services again
        self.wake.set()

    def _paired(self, now):
        """The paired Serial Port radios, read when due; None if bluetoothctl
        could not be asked (nothing changes then)."""
        if self.paired is not None and now - self.paired_at < PAIRED_S:
            return self.paired
        text = self.run(["bluetoothctl", "devices", "Paired"])
        if text is None:
            return None
        paired = []
        for mac, name in parse_paired(text):
            if mac not in self.serial:
                info = self.run(["bluetoothctl", "info", mac])
                if info is None:
                    continue                    # ask again next time
                self.serial[mac] = offers_serial_port(info)
            if self.serial[mac]:
                paired.append((mac, name))
        self.paired, self.paired_at = paired, now
        return paired

    def _probe(self, mac):
        for _ in range(2):
            answer, channel = parse_sdp(self.run(["sdptool", "browse", mac]))
            if answer:
                return True, channel
        return answer, None

    def probe_all(self):
        """One cycle: every paired Serial Port device, probed. Returns whether
        anything changed (and wakes the detector if so)."""
        kind = next(iter(self.kinds), None)
        if kind is None:
            return False
        now = self.clock()
        paired = self._paired(now)
        if paired is None:
            return False                         # could not ask: nothing changes
        found = dict(self.found)
        known = set()
        for mac, name in paired:
            known.add(mac)
            if now < self.due.get(mac, 0.0):
                continue                         # not its turn
            answer, channel = self._probe(mac)
            present = answer is True and channel is not None
            self.due[mac] = now + (PRESENT_S if present else ABSENT_S)
            if present:
                info = {"name": name, "channel": channel}
                model = model_of(name, self.kinds[kind].get("models"))
                if model:
                    info["model"] = model
                found[mac] = (kind, info)
            elif answer is False or (answer is True and channel is None):
                found.pop(mac, None)
        for mac in set(found) - known:
            found.pop(mac)                       # unpaired
        for mac in set(self.due) - known:
            self.due.pop(mac)
        with self.lock:
            changed = found != self.found
            self.found = found
        first, self.looked = not self.looked, True
        if changed or first:                     # the first look settles the kinds, found or not
            os.write(self.wfd, b"!")
        return changed
