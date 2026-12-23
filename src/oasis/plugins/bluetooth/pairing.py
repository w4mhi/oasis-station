"""Pairing a Bluetooth radio from the operator's page: scan, pair (answering
what the radio asks), trust, remove; and for an audio device (headphones, a
speaker) connect and disconnect, a connected one made the desktop's sound
output (what the station's own screen plays: the kiosk or the Web Dashboard). oasis-detect provides these as calls
through oasis-state (state/server.py: provide/request/answer) and reports what
happens as events, so a page follows a pairing it did not start.

Why a terminal. Old oasis ran `bluetoothctl pair <mac>` once: nothing in that
process could answer the radio, so only pairing that asks nothing worked, and a
radio that wanted its passkey confirmed or a PIN typed could not be paired.
Here one bluetoothctl runs for the whole pairing on a pseudo-terminal, as the
station's pairing agent (KeyboardDisplay: it can show a number and take one),
and every question it is asked becomes a prompt on the page:

    confirm     "Confirm passkey 123456 (yes/no)"   the radio shows the same number
    accept      "Accept pairing (yes/no)"
    authorize   "Authorize service <uuid> (yes/no)"
    pin         "Enter PIN code"                    legacy pairing: the radio's PIN
    passkey     "Enter passkey (number in 0-999999)"
    show        "Passkey: 123456" / "PIN code: 0000"    type this on the radio

Measured on .46 (bluetoothctl 5.82, 2026-10-01): as the operator, no root, an
agent registers and becomes the default; a scan finds what is near. A
bluetoothctl fed commands through a plain pipe also registered, once it had had
time to reach bluetoothd: commands sent before that are lost, so a session
waits for "Agent registered" before it says anything.

A scan or a pairing first lifts a Bluetooth soft block (rfkill): switched off
from the desktop, it survives reboots and power on fails (.28, 2026-10-29). The
desktop user may write /dev/rfkill (systemd's uaccess); headless, the block is
named instead. A scan powers the adapter on first (Pi OS may leave it off:
discovery then fails NotReady), and names what it heard from BlueZ's own record: a device
BlueZ already knows (a scan with bluetoothctl by hand) is heard again only as
signal strength, never by name.

Only one operation at a time: a scan and a pairing share the controller.
"""
import os
import queue
import re
import select
import shutil
import struct
import sys
import threading
import time
from pathlib import Path

from oasis.plugins.bluetooth import detect as bluetooth
from oasis.state.client import Refused

MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
SCAN_S = 10
START_S = 5         # bluetoothctl reaching bluetoothd and registering its agent
FIND_S = 20         # looking for a radio BlueZ has forgotten since the scan
PAIR_S = 120        # the whole pairing, prompts included
ANSWER_S = 60       # the operator answering one prompt
TRUST_S = 10
REPEAT_S = 3        # a prompt redrawn by the terminal is not a new question
PIN = re.compile(r"^[0-9A-Za-z]{1,16}$")
CONNECT_S = 30      # bluetoothctl connect: a headset answers in a few seconds
SINK_S = 10         # PipeWire making the connected device a sink
BUSY_TEXT = {"scan": "bluetooth.busy.scan", "pair": "bluetooth.busy.pair", "remove": "bluetooth.busy.remove",
             "connect": "bluetooth.busy.connect", "disconnect": "bluetooth.busy.disconnect"}
RFKILL_DEV, RFKILL_SYS = "/dev/rfkill", "/sys/class/rfkill"
RFKILL_BLUETOOTH, RFKILL_OP_CHANGE_ALL = 2, 3      # linux/rfkill.h
UNBLOCK_S = 2       # bluetoothd taking the adapter back after the block goes
HEXDUMP = re.compile(r"^([0-9a-f]{2} ){2,}")         # advertising data a scan prints: not worth the journal

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][0-9A-Za-z]|[\x01\x02\x07\x08]")
SHELL_PROMPT = re.compile(r"^\s*(\[[^\]\n]*\][>#]\s*)+")
# First match wins, so the order matters: "Enter PIN code:" also contains
# "PIN code:", and a prompt must be read as a prompt.
PROMPTS = [
    ("confirm", re.compile(r"Confirm passkey (\d+) \(yes/no\)")),
    ("accept", re.compile(r"Accept pairing \(yes/no\)")),
    ("authorize", re.compile(r"Authorize service (\S+) \(yes/no\)")),
    ("pin", re.compile(r"Enter PIN code")),
    ("passkey", re.compile(r"Enter passkey")),
]
LINES = PROMPTS + [
    ("show", re.compile(r"(?:^|\] )(?:Passkey|PIN code): (\S+)")),
    ("paired", re.compile(r"Pairing successful")),
    ("failed", re.compile(r"Failed to pair: (\S+)")),
    ("canceled", re.compile(r"Request canceled")),
    ("not_available", re.compile(r"Device ([0-9A-F:]{17}) not available")),
    ("info", re.compile(r"^Device ([0-9A-F:]{17}) \((public|random)\)")),
    ("trusted", re.compile(r"trust succeeded")),
    ("new", re.compile(r"\[NEW\] Device ([0-9A-F:]{17}) (.*)$")),
    ("name", re.compile(r"\[CHG\] Device ([0-9A-F:]{17}) (?:Name|Alias): (.*)$")),
    ("rssi", re.compile(r"\[CHG\] Device ([0-9A-F:]{17}) RSSI: (?:\S+ \()?(-?\d+)\)?$")),
    ("agent", re.compile(r"Agent registered|Agent is already registered")),
    ("powered", re.compile(r"Changing power on succeeded")),
    ("not_ready", re.compile(r"org\.bluez\.Error\.(?:NotReady|Blocked)")),
]
# What BlueZ says went wrong, as the operator reads it (bluetooth.reason.*).
REASONS = {
    "org.bluez.Error.AuthenticationFailed": "auth_failed",
    "org.bluez.Error.AuthenticationCanceled": "canceled_by_radio",
    "org.bluez.Error.AuthenticationRejected": "rejected",
    "org.bluez.Error.AuthenticationTimeout": "radio_timeout",
    "org.bluez.Error.ConnectionAttemptFailed": "no_connection",
    "org.bluez.Error.InProgress": "in_progress",
}


# Each reason as the operator reads it. The key travels in the events
# (reason_text), so the Setup section and SYSLOG word it the same way.
REASON_TEXT = {
    "no_agent": "bluetooth.reason.no_agent", "not_found": "bluetooth.reason.not_found",
    "canceled": "bluetooth.reason.canceled", "canceled_by_radio": "bluetooth.reason.canceled_by_radio",
    "rejected": "bluetooth.reason.rejected", "auth_failed": "bluetooth.reason.auth_failed",
    "radio_timeout": "bluetooth.reason.radio_timeout", "no_connection": "bluetooth.reason.no_connection",
    "in_progress": "bluetooth.reason.in_progress", "no_answer": "bluetooth.reason.no_answer",
    "timeout": "bluetooth.reason.timeout", "bluez_error": "bluetooth.reason.bluez_error",
    "adapter_off": "bluetooth.reason.adapter_off", "no_sound": "bluetooth.reason.no_sound",
    "not_reached": "bluetooth.reason.not_reached", "blocked": "bluetooth.reason.blocked",
}


def blocked(sysfs=RFKILL_SYS):
    """Whether a Bluetooth radio is soft-blocked."""
    for r in Path(sysfs).glob("rfkill*"):
        try:
            if (r / "type").read_text().strip() == "bluetooth" and (r / "soft").read_text().strip() == "1":
                return True
        except OSError:
            pass
    return False


def unblock(dev=RFKILL_DEV):
    """Lift every Bluetooth soft block (an rfkill_event, op CHANGE_ALL). False when refused."""
    try:
        with open(dev, "wb", buffering=0) as f:
            f.write(struct.pack("=IBBBB", 0, RFKILL_BLUETOOTH, RFKILL_OP_CHANGE_ALL, 0, 0))
        return True
    except OSError:
        return False


class Reader:
    """bluetoothctl's terminal output in, (kind, groups) out.

    A terminal redraws: lines end in \\r as often as \\n, and every line is
    preceded by the shell's own prompt. A question the agent asks is the
    prompt itself and never ends in a newline, so the unfinished tail is read
    for questions too; once read it is dropped, or the same question would be
    read again when the answer's echo completes the line."""

    def __init__(self, transcript=None):
        self.tail = ""
        self.transcript = transcript

    def feed(self, data):
        text = ANSI.sub("", self.tail + data.decode("utf-8", "replace"))
        parts = re.split(r"[\r\n]", text)
        self.tail = parts.pop()
        out = []
        for part in parts:
            line = SHELL_PROMPT.sub("", part).strip()
            if line:
                if self.transcript:
                    self.transcript(line)
                out += self._match(line, LINES)
        line = SHELL_PROMPT.sub("", self.tail).strip()
        asked = self._match(line, PROMPTS) if line else []
        if asked:
            if self.transcript:
                self.transcript(line)
            out += asked
            self.tail = ""
        return out

    @staticmethod
    def _match(line, patterns):
        for kind, rx in patterns:
            m = rx.search(line)
            if m:
                return [(kind, m.groups())]
        return []


class Shell:
    """One bluetoothctl on a pseudo-terminal."""

    ARGV = ("bluetoothctl", "--agent", "KeyboardDisplay")

    def __init__(self, argv=ARGV):
        self.argv = list(argv)
        self.pid = self.fd = None
        self.reader = Reader(transcript=self._log)
        self.pending = []
        self.secrets = set()            # a PIN or passkey typed this session: never in the journal

    @staticmethod
    def available():
        return shutil.which("bluetoothctl") is not None

    def _log(self, line):
        """The conversation, to the journal (stderr: stdout is the detector's
        JSON lines). [CHG] lines and the advertising data's hex are a scan's
        churn: left out. bluetoothctl echoes what it is sent: a PIN or passkey
        typed is written hidden."""
        if line.startswith("[CHG]") or HEXDUMP.match(line):
            return
        if any(secret in line for secret in self.secrets):
            line = "(answer hidden)"
        print(f"bluetoothctl: {line}", file=sys.stderr, flush=True)

    def start(self):
        import pty
        pid, fd = pty.fork()
        if pid == 0:                                    # the child
            try:
                os.environ["TERM"] = "dumb"
                os.execvp(self.argv[0], self.argv)
            finally:
                os._exit(127)
        self.pid, self.fd = pid, fd

    def send(self, line, secret=False):
        if secret and line:
            self.secrets.add(line)
        try:
            os.write(self.fd, line.encode() + b"\r")
        except OSError:
            pass

    def next(self, timeout):
        """The next (kind, groups), or None when nothing came in time (or the
        process is gone: the caller's deadline ends it)."""
        end = time.monotonic() + timeout
        while not self.pending:
            left = end - time.monotonic()
            if left <= 0:
                return None
            if not select.select([self.fd], [], [], left)[0]:
                return None
            try:
                data = os.read(self.fd, 4096)
            except OSError:
                data = b""
            if not data:
                time.sleep(min(left, 0.2))
                return None
            self.pending += self.reader.feed(data)
        return self.pending.pop(0)

    def close(self):
        if self.pid is None:
            return
        self.send("quit")
        for _ in range(20):
            done, _ = os.waitpid(self.pid, os.WNOHANG)
            if done:
                break
            time.sleep(0.05)
        else:
            try:
                os.kill(self.pid, 9)
                os.waitpid(self.pid, 0)
            except OSError:
                pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.pid = None


def _unnamed(mac, name):
    """BlueZ names a device that gave no name by its address, with dashes."""
    return not name or name.replace("-", ":").upper() == mac


class Pairing:
    """The calls (handle) and the work behind them (threads)."""

    def __init__(self, kinds, publish, watcher=None, shell=Shell, run=bluetooth._run, clock=time.monotonic,
                 rfkill=(blocked, unblock)):
        self.models = next((s.get("models") for s in kinds.values() if "bluetooth" in s.get("detect", {})), {})
        self.publish = publish                  # (topic, data, level=None)
        # A radio just paired or removed is probed now, not at its turn.
        self.on_change = watcher.nudge if watcher is not None else (lambda mac: None)
        self.shell, self.run, self.clock = shell, run, clock
        self.blocked, self.unblock = rfkill
        self.lock = threading.Lock()
        self.busy = None                        # "scan" | "pair" | "remove"
        self.answers = queue.Queue()
        self.cancelled = threading.Event()
        self.asking = None                      # the prompt waiting for the operator
        self.names = {}                         # mac -> the name a scan saw
        self.bonds = []
        self.thread = None

    # -- calls, on oasis-detect's loop: start work, never wait for it ----------------

    def handle(self, call, args, source):
        if call == "bluetooth.answer":
            return self._answer(args)
        if call == "bluetooth.refresh":
            self.republish()
            return {"refreshing": True}
        if call == "bluetooth.cancel":
            if self.busy != "pair":
                raise Refused("bluetooth.nothing_to_cancel")
            self.cancelled.set()
            return {"cancelling": True}
        if not self.shell.available():
            raise Refused("bluetooth.no_bluetoothctl")
        if call == "bluetooth.scan":
            return self._start("scan", self._scan)
        mac = str(args.get("mac", "")).upper()
        if not MAC.match(mac):
            raise Refused("bluetooth.bad_mac", mac=mac[:32])
        if call == "bluetooth.pair":
            return self._start("pair", self._pair, mac)
        if call == "bluetooth.remove":
            return self._start("remove", self._remove, mac)
        if call in ("bluetooth.connect", "bluetooth.disconnect"):
            if not any(b["mac"] == mac and b.get("audio") for b in self.bonds):
                raise Refused("bluetooth.not_audio", mac=mac)
            what = call.partition(".")[2]
            return self._start(what, self._connect if what == "connect" else self._disconnect, mac)
        raise Refused("state.unknown_call", name=call)

    def _start(self, what, fn, *args):
        with self.lock:
            if self.busy:
                raise Refused("bluetooth.busy", what_text=BUSY_TEXT[self.busy])
            self.busy = what
        self.cancelled.clear()
        while not self.answers.empty():
            self.answers.get_nowait()

        def work():
            try:
                fn(*args)
            finally:
                with self.lock:
                    self.busy = None
        self.thread = threading.Thread(target=work, daemon=True, name=f"bluetooth-{what}")
        self.thread.start()
        return {"started": what}

    def _answer(self, args):
        asking = self.asking
        if asking is None:
            raise Refused("bluetooth.nothing_to_answer")
        value = args.get("value")
        if asking in ("confirm", "accept", "authorize"):
            if not isinstance(value, bool):
                raise Refused("bluetooth.bad_answer")
            reply = "yes" if value else "no"
        elif asking == "pin":
            reply = str(value or "")
            if not PIN.match(reply):
                raise Refused("bluetooth.bad_pin")
        else:                                               # passkey
            reply = str(value or "")
            if not reply.isdigit() or int(reply) > 999999:
                raise Refused("bluetooth.bad_passkey")
            reply = str(int(reply))
        self.answers.put(reply)
        return {"answered": asking}

    # -- what is paired ----------------------------------------------------------------

    def refresh_bonds(self):
        """Every paired device, published (retained) as bluetooth.bonds."""
        paired = self.run(["bluetoothctl", "devices", "Paired"])
        if paired is None:
            return
        bonds = []
        for mac, name in bluetooth.parse_paired(paired):
            info = self.run(["bluetoothctl", "info", mac])
            facts = bluetooth.parse_info(info)
            bonds.append({"mac": mac, "name": name, "model": bluetooth.model_of(name, self.models),
                          "serial_port": bluetooth.offers_serial_port(info),
                          "audio": facts["audio"], "connected": facts["connected"]})
        self.bonds = bonds
        self.publish("bluetooth.bonds", bonds)

    def republish(self):
        """After oasis-state (re)connects: what is paired, and that nothing is
        running (a scan or pairing in progress republishes itself as it goes).
        Off the detector's loop: bluetoothctl may be slow to answer."""
        threading.Thread(target=self.refresh_bonds, daemon=True, name="bluetooth-bonds").start()

    # -- the radio switched off (rfkill) ------------------------------------------------

    def _switched_on(self):
        """A person asked for Bluetooth: lift a soft block. False when it stays."""
        if not self.blocked():
            return True
        refused = not self.unblock()
        end = self.clock() + UNBLOCK_S
        while self.blocked():
            if refused or self.clock() >= end:
                return False
            time.sleep(0.1)
        time.sleep(0.5)                 # bluetoothd re-registering the adapter
        self.publish("bluetooth.unblocked", {"syslog": "bluetooth.syslog.unblocked"}, "info")
        return True

    # -- scan ----------------------------------------------------------------------------

    def _ready(self, sh):
        end = self.clock() + START_S
        while self.clock() < end:
            ev = sh.next(end - self.clock())
            if ev and ev[0] == "agent":
                return True
        return False

    def _scan(self):
        data = {"stage": "running", "seconds": SCAN_S, "devices": []}
        self.publish("bluetooth.scan", data)
        if not self._switched_on():
            self.publish("bluetooth.scan", {"stage": "failed", "reason": "blocked",
                                            "reason_text": REASON_TEXT["blocked"], "devices": []})
            return
        sh = self.shell()
        nearby, rssi = set(), {}
        try:
            sh.start()
            if not self._ready(sh):
                self.publish("bluetooth.scan", {"stage": "failed", "reason": "no_agent",
                                                "reason_text": REASON_TEXT["no_agent"], "devices": []})
                return
            sh.send("power on")                 # off, discovery fails NotReady
            sh.send("scan on")
            scanning = True
            end = self.clock() + SCAN_S
            while self.clock() < end:
                ev = sh.next(end - self.clock())
                if ev is None:
                    continue
                kind, g = ev
                if kind == "not_ready":
                    self.publish("bluetooth.scan", {"stage": "failed", "reason": "adapter_off",
                                                    "reason_text": REASON_TEXT["adapter_off"], "devices": []})
                    return
                if kind in ("new", "name"):
                    self.names[g[0]] = g[1].strip()
                if kind == "new" and scanning:
                    nearby.add(g[0])
                elif kind == "rssi":
                    nearby.add(g[0])
                    rssi[g[0]] = int(g[1])
            sh.send("scan off")
        finally:
            sh.close()
        self.refresh_bonds()
        paired = {b["mac"] for b in self.bonds}
        found = []
        for mac in nearby:
            # One BlueZ already knew is heard only by its signal: its name is in its record.
            facts = bluetooth.parse_info(self.run(["bluetoothctl", "info", mac]))
            if _unnamed(mac, self.names.get(mac, "")) and facts["name"]:
                self.names[mac] = facts["name"]
            name = self.names.get(mac, "")
            if _unnamed(mac, name):
                continue                # nothing a person could pick
            found.append({"mac": mac, "name": name, "model": bluetooth.model_of(name, self.models),
                          "paired": mac in paired, "rssi": rssi.get(mac), "audio": facts["audio"]})
        # Radios oasis knows first, then the strongest.
        found.sort(key=lambda d: (d["model"] is None, -(d["rssi"] if d["rssi"] is not None else -999), d["name"]))
        self.publish("bluetooth.scan", {"stage": "done", "devices": found})

    # -- pair -----------------------------------------------------------------------------

    def _pair(self, mac):
        who = {"mac": mac, "name": self.names.get(mac) or mac,
               "model": bluetooth.model_of(self.names.get(mac), self.models)}
        state = dict(who, stage="starting")

        def say(**changes):
            state.update(changes)
            self.publish("bluetooth.pairing", dict(state))

        def fail(reason, detail=None):
            self.asking = None
            reason_text = REASON_TEXT[reason]
            say(stage="failed", reason=reason, reason_text=reason_text, detail=detail)
            # BlueZ's own words when it is an error oasis does not know.
            syslog = "bluetooth.syslog.pair_failed_bluez" if reason == "bluez_error" else "bluetooth.syslog.pair_failed"
            self.publish("bluetooth.pair_failed", dict(who, reason=reason, reason_text=reason_text, detail=detail,
                                                       syslog=syslog), "warning")

        say()
        if not self._switched_on():
            return fail("blocked")
        sh = self.shell()
        try:
            sh.start()
            if not self._ready(sh):
                return fail("no_agent")
            sh.send("default-agent")
            found = self._find(sh, mac, say)
            if not found:
                return fail("canceled" if self.cancelled.is_set() else "not_found")
            say(stage="pairing")
            sh.send(f"pair {mac}")
            outcome = self._converse(sh, mac, say)
            if found == "scanning":
                sh.send("scan off")
            if outcome is not True:
                return fail(*outcome)
            say(stage="trusting")
            sh.send(f"trust {mac}")
            trusted = self._wait_for(sh, "trusted", TRUST_S)
            self.asking = None
            say(stage="done", trusted=trusted)
            # Untrusted, a reconnect waits for an authorization nobody is there
            # to give: paired, but it will not work unattended.
            self.publish("bluetooth.paired", dict(who, trusted=trusted, syslog="bluetooth.syslog.paired" if trusted
                                                  else "bluetooth.syslog.paired_untrusted"),
                         "info" if trusted else "warning")
        finally:
            self.asking = None
            sh.close()
            self.refresh_bonds()
            self.on_change(mac)
        # Headphones paired are meant to play: connect them at once.
        if state.get("stage") == "done" and any(b["mac"] == mac and b.get("audio") for b in self.bonds):
            self._connect(mac)

    def _find(self, sh, mac, say):
        """BlueZ forgets a device it has not seen for a while: look again.
        True, or "scanning" for a Low Energy device on a random address (a
        Victron): BlueZ connects to it only on a fresh advertisement, so the
        scan stays on through the pairing (off, ConnectionAttemptFailed, .46
        2026-10-19); the caller turns it off. False when not heard."""
        sh.send(f"info {mac}")
        end, le = self.clock() + 3, False
        while self.clock() < end:
            ev = sh.next(end - self.clock())
            if ev and ev[0] == "info" and ev[1][0] == mac:
                if ev[1][1] != "random":
                    return True
                le = True
                break
            if ev and ev[0] == "not_available":
                break
        say(stage="searching")
        sh.send("scan on")
        keep = False
        try:
            end = self.clock() + FIND_S
            while self.clock() < end:
                if self.cancelled.is_set():
                    return False
                ev = sh.next(min(0.5, end - self.clock()))
                if ev and ev[0] in ("new", "name", "rssi") and ev[1][0] == mac:
                    if ev[0] != "rssi":
                        self.names.setdefault(mac, ev[1][1].strip())
                    keep = le or self._address_type(sh, mac) == "random"
                    return "scanning" if keep else True
            return False
        finally:
            if not keep:
                sh.send("scan off")

    def _address_type(self, sh, mac):
        """"public" or "random" as BlueZ has it now, or None."""
        sh.send(f"info {mac}")
        end = self.clock() + 3
        while self.clock() < end:
            ev = sh.next(end - self.clock())
            if ev and ev[0] == "info" and ev[1][0] == mac:
                return ev[1][1]
            if ev and ev[0] == "not_available":
                break
        return None

    def _converse(self, sh, mac, say):
        """Pairing, answering what the radio asks. True, or (reason, detail)."""
        end = self.clock() + PAIR_S
        asked_at, last = None, None
        while self.clock() < end:
            if self.cancelled.is_set():
                sh.send(f"cancel-pairing {mac}")
                return "canceled", None
            if self.asking is not None:
                try:
                    reply = self.answers.get_nowait()
                except queue.Empty:
                    reply = None
                if reply is not None:
                    sh.send(reply, secret=self.asking in ("pin", "passkey"))
                    last = (self.asking, self.clock())
                    self.asking = None
                    say(stage="pairing", prompt=None)
                elif self.clock() - asked_at > ANSWER_S:
                    sh.send("no" if self.asking in ("confirm", "accept", "authorize") else "")
                    return "no_answer", None
            ev = sh.next(0.2)
            if ev is None:
                continue
            kind, g = ev
            if kind in ("confirm", "accept", "authorize", "pin", "passkey"):
                if self.asking == kind or (last and last[0] == kind and self.clock() - last[1] < REPEAT_S):
                    continue            # the terminal redrew the question
                self.asking, asked_at = kind, self.clock()
                say(stage="asking", prompt=kind, passkey=g[0] if kind == "confirm" else None)
            elif kind == "show":
                say(stage="showing", prompt="show", passkey=g[0])
            elif kind == "paired":
                return True
            elif kind == "failed":
                if g[0] == "org.bluez.Error.AlreadyExists":
                    return True         # already paired: trust it all the same
                return REASONS.get(g[0], "bluez_error"), g[0]
            elif kind == "canceled":
                return "canceled_by_radio", None
            elif kind == "not_available":
                return "not_found", None
        return "timeout", None

    def _wait_for(self, sh, kind, seconds):
        end = self.clock() + seconds
        while self.clock() < end:
            ev = sh.next(end - self.clock())
            if ev and ev[0] == kind:
                return True
        return False

    # -- an audio device: connect, the desktop's sound output; disconnect -----------------

    def _wpctl(self, *args):
        """wpctl in the operator's desktop session (this daemon is a system unit)."""
        return self.run(["env", f"XDG_RUNTIME_DIR=/run/user/{os.getuid()}", "wpctl", *args])

    def _sink_id(self, mac):
        """PipeWire's node id of the device's output, or None while it has none."""
        m = re.search(rf"(\d+)\.\s+bluez_output\.{mac.replace(':', '_')}\S*", self._wpctl("status", "-n") or "")
        return m.group(1) if m else None

    def _connect(self, mac):
        who = self._who(mac)
        out = self.run(["bluetoothctl", "connect", mac], timeout=CONNECT_S) or ""
        ok = "Connection successful" in out
        sink = None
        if ok:
            end = self.clock() + SINK_S
            while sink is None and self.clock() < end:
                sink = self._sink_id(mac)
                if sink is None:
                    time.sleep(0.5)
            if sink is not None:
                self._wpctl("set-default", sink)
        if ok and sink is not None:
            self.publish("bluetooth.connected", dict(who, syslog="bluetooth.syslog.connected"), "info")
        else:
            # Connected with no sink: no desktop session's PipeWire to play through.
            reason = "no_sound" if ok or "profile-unavailable" in out else "not_reached"
            detail = None if ok else out.strip()[-200:] or None
            self.publish("bluetooth.connect_failed", dict(who, reason=reason, reason_text=REASON_TEXT[reason],
                                                          detail=detail, syslog="bluetooth.syslog.connect_failed"),
                         "warning")
        self.refresh_bonds()

    def _disconnect(self, mac):
        self.run(["bluetoothctl", "disconnect", mac], timeout=CONNECT_S)
        self.publish("bluetooth.disconnected", dict(self._who(mac), syslog="bluetooth.syslog.disconnected"), "info")
        self.refresh_bonds()            # PipeWire goes back to the output it had

    def _who(self, mac):
        bond = next((b for b in self.bonds if b["mac"] == mac), {})
        return {"mac": mac, "name": bond.get("name") or self.names.get(mac) or mac, "model": bond.get("model")}

    # -- remove ---------------------------------------------------------------------------

    def _remove(self, mac):
        who = self._who(mac)
        out = self.run(["bluetoothctl", "remove", mac], timeout=20)
        ok = out is not None and "has been removed" in out
        self.publish("bluetooth.unpaired", dict(who, ok=ok, detail=None if ok else (out or "").strip()[-200:],
                                                syslog="bluetooth.syslog.unpaired" if ok else "bluetooth.syslog.unpair_failed"),
                     "info" if ok else "warning")
        self.refresh_bonds()
        self.on_change(mac)
