"""A client for rigctld's network protocol, extended replies ("+f"): each
answer ends with "RPRT <n>", so a reply is never mistaken for the next one.

Measured on .46 with the IC-705 (Hamlib 4.6.2, 2026-10-16): every query
answered in 2-3 ms; get_vfo is refused (-11): the IC-705 does not say."""
import socket
import threading

PORT = 4532


def port(slot=0):
    """rigctld's port for a radio in slot n (loopback only)."""
    return PORT + int(slot)


class RigError(OSError):
    """rigctld refused (RPRT < 0) or could not be reached."""

    def __init__(self, message, code=None, gone=False):
        super().__init__(message)
        self.code, self.gone = code, gone          # gone: rigctld refuses connections (not running)


def parse(lines):
    """{field: value} from one extended reply; RigError on RPRT < 0.

    "get_freq:", "Frequency: 444525000", "RPRT 0" -> {"Frequency": "444525000"}.
    A get_level answers a bare value: "get_level: STRENGTH", "-54" -> {"value": "-54"}."""
    out = {}
    for line in lines[1:]:
        if line.startswith("RPRT"):
            code = int(line.split()[1])
            if code < 0:
                raise RigError(f"{lines[0]} RPRT {code}", code)
            return out
        key, sep, value = line.partition(": ")
        if sep:
            out[key] = value
        else:
            out["value"] = line
    raise RigError(f"{lines[0] if lines else 'reply'}: no RPRT")


class Rig:
    """One connection to rigctld; reconnects on the next call after a failure."""

    def __init__(self, host="127.0.0.1", port=PORT, timeout=2.0, connect=socket.create_connection):
        self.addr, self.timeout, self.connect = (host, port), timeout, connect
        self.f = None
        self.lock = threading.Lock()                # the poller and the controls share one connection

    def ask(self, command):
        with self.lock:
            return self._ask(command)

    def _ask(self, command):
        try:
            if self.f is None:
                self.f = self.connect(self.addr, timeout=self.timeout).makefile("rwb")
            self.f.write(f"+{command}\n".encode())
            self.f.flush()
            lines = []
            while not lines or not lines[-1].startswith("RPRT"):
                line = self.f.readline()
                if not line:
                    raise RigError("rigctld closed the connection")
                lines.append(line.decode("ascii", "replace").rstrip("\r\n"))
        except (OSError, ValueError) as exc:
            self.close()
            if isinstance(exc, RigError):
                raise
            raise RigError(f"rigctld: {exc}", gone=isinstance(exc, ConnectionRefusedError)) from exc
        return parse(lines)

    def close(self):
        if self.f is not None:
            try:
                self.f.close()
            except OSError:
                pass
        self.f = None


def number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return int(value) if value.is_integer() else value


# What the console reads through rigctld: (field, command, reply key, every n-th look).
# A look is FAST_S; the slow ones every 10 looks (2 s). The mode, the filter, the
# data mode, the squelch's state, the TSQL tone and the supply are CI-V's (sharer.py, civ.py):
# Hamlib cannot tell them for the IC-705 (its passband reads 12000 whatever the filter).
READS = (
    ("freq_hz", "f", "Frequency", 1),
    ("strength_db", "l STRENGTH", "value", 1),
    ("ptt", "t", "PTT", 1),
    ("rf_power", "l RFPOWER", "value", 10),
    ("squelch", "l SQL", "value", 10),
    ("af", "l AF", "value", 10),
    ("rf_gain", "l RF", "value", 10),
    ("shift", "r", ("Repeater Shift", "Rptr Shift"), 10),           # 4.7.2's name, then 4.6.2's
    ("offset_hz", "o", ("Repeater Offset", "Rptr Offset"), 10),
    ("tone_dhz", "c", "CTCSS Tone", 10),
    ("tone_on", "u TONE", "value", 10),
    ("tsql_on", "u TSQL", "value", 10),
)
# While the radio transmits: its meters, every look.
TX_READS = (
    ("po_w", "l RFPOWER_METER_WATTS", "value", 1),
    ("swr", "l SWR", "value", 1),
    ("alc", "l ALC", "value", 1),
)
TEXT_FIELDS = {"shift"}
SHIFT = {"None": "S", "+": "+", "-": "-"}          # Hamlib's word -> the console's
# Hamlib's "not there" answers (invalid, not implemented, rejected, not available): a query
# refused this many times running is the radio's no, whatever Hamlib's caps claimed.
REFUSALS = {-1, -4, -9, -11}
DROP_AFTER = 5


class Refusals:
    """Queries a radio keeps refusing, dropped for the session; an answer resets the count."""

    def __init__(self):
        self.count, self.dropped = {}, set()

    def no(self, command):
        self.count[command] = self.count.get(command, 0) + 1
        if self.count[command] >= DROP_AFTER:
            self.dropped.add(command)

    def yes(self, command):
        self.count.pop(command, None)


def read(rig, look=0, reads=READS, refusals=None):
    """{field: value} for this look. A refused query is left out; no
    frequency, or rigctld unreachable, raises RigError: the radio is not answering."""
    out, asked = {}, {}
    for field, command, key, every in reads:
        if look % every or (refusals and command in refusals.dropped):
            continue
        if command not in asked:
            try:
                asked[command] = rig.ask(command)
                if refusals:
                    refusals.yes(command)
            except RigError as exc:
                if exc.code is None or command == "f":      # the frequency is the radio answering at all
                    raise
                if refusals and exc.code in REFUSALS:
                    refusals.no(command)
                asked[command] = {}
        value = next((asked[command][k] for k in ((key,) if isinstance(key, str) else key) if k in asked[command]), None)
        if value is not None:
            out[field] = value if field in TEXT_FIELDS else number(value)
    if "shift" in out:
        word = SHIFT.get(out.pop("shift"))
        if word:
            out["shift"] = word
    for flag in ("ptt", "tone_on", "tsql_on"):
        if flag in out:
            out[flag] = bool(out[flag])
    return out
