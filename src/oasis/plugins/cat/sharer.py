"""The CAT port-sharer: oasis-cat owns the radio's CAT port and gives rigctld a
pty in its place, so one program opens the port (the spec's rule) and
oasis-cat can still ask the radio what Hamlib cannot tell (the filter) and
keep the scope's frames.

Routing is by address (civ.py): a frame for E0 or for everyone goes to
rigctld, one for E1 to oasis-cat, a scope frame to oasis-cat's scope. Whole
frames only are written to the port, under one lock, so two senders never
interleave. While guard is set (the RMS gateway has a session: gateway.py),
a frequency set from rigctld is answered NG and never reaches the radio.

A radio that is not an Icom gets Passthrough: the same ownership, bytes copied
both ways, nothing of its own to ask.

RTS and DTR are lowered as soon as the port is open, and the port stays open:
a DigiRig keys PTT on RTS, and Linux raises both on every open (a pulse of
well under a millisecond at each start, accepted by the maintainer). HUPCL
stays on: the last close drops RTS, so oasis-cat gone never leaves a radio keyed.

ptt_line "rts"/"dtr" (an Icom with OASIS's CI-V code on a DigiRig): rigctld's
CI-V PTT (1C 00) never reaches the radio; it raises or lowers that line, and a
PTT read is answered from it. Any other radio keyed on a line is keyed by
rigctld itself (--ptt-file). Either way, rigctld gone lowers both lines: a
killed rigctld never leaves the radio keyed."""
import fcntl
import os
import select
import struct
import termios
import threading
import time
import tty as ttymod

from oasis.plugins.cat import civ

RIGCTLD_WAIT_S = 0.3
BAUDS = {1200: termios.B1200, 2400: termios.B2400, 4800: termios.B4800, 9600: termios.B9600,
         19200: termios.B19200, 38400: termios.B38400, 57600: termios.B57600, 115200: termios.B115200}
LINES = {"rts": termios.TIOCM_RTS, "dtr": termios.TIOCM_DTR}
UNATTACHED_S = 0.1          # the pty has no reader (rigctld not there): look again after this


def raw(fd, baud=None, serial="8N1", handshake="none"):
    """Raw bytes; on the radio's port also its baud and framing ("8N2": data, parity, stop)."""
    ttymod.setraw(fd)
    if baud:
        a = termios.tcgetattr(fd)
        a[4] = a[5] = BAUDS[baud]
        a[2] &= ~(termios.CSIZE | termios.PARENB | termios.PARODD | termios.CSTOPB | termios.CRTSCTS)
        a[2] |= termios.CLOCAL | termios.CREAD | termios.HUPCL | (termios.CS7 if serial[0] == "7" else termios.CS8)
        a[2] |= {"N": 0, "E": termios.PARENB, "O": termios.PARENB | termios.PARODD}[serial[1]]
        a[2] |= termios.CSTOPB if serial[2] == "2" else 0
        a[2] |= termios.CRTSCTS if handshake == "hardware" else 0
        termios.tcsetattr(fd, termios.TCSANOW, a)


def line(fd, which, on, ioctl=fcntl.ioctl):
    ioctl(fd, termios.TIOCMBIS if on else termios.TIOCMBIC, struct.pack("I", LINES[which]))


def rts(fd, on, ioctl=fcntl.ioctl):
    line(fd, "rts", on, ioctl)


def lines_down(fd, ioctl=fcntl.ioctl):
    """RTS and DTR off: a DigiRig's PTT is RTS. A pty has neither (OSError)."""
    try:
        ioctl(fd, termios.TIOCMBIC, struct.pack("I", termios.TIOCM_RTS | termios.TIOCM_DTR))
    except OSError:
        pass


class Sharer:
    """port: the radio's CAT tty; link: where rigctld finds its pty."""

    def __init__(self, port, link, baud=115200, radio=0xA4, on_scope=None, ptt_line=None, ioctl=fcntl.ioctl,
                 serial="8N1", handshake="none"):
        self.port, self.link, self.baud, self.radio = port, link, baud, radio
        self.serial, self.handshake = serial, handshake
        self.ptt_line, self.keyed, self.echoes, self.last, self.ioctl = ptt_line, False, False, None, ioctl
        self.on_scope = on_scope or (lambda body: None)
        self.write_lock, self.ask_lock = threading.Lock(), threading.Lock()
        self.reply, self.replied = None, threading.Event()
        # One exchange on the wire at a time: a question waits for the last one's answer.
        self.bus, self.rigctld_answered = threading.Lock(), threading.Event()
        self.fd = self.master = self.slave = None
        self.guard = False

    def start(self):
        self.fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY)
        lines_down(self.fd, self.ioctl)
        raw(self.fd, self.baud, self.serial, self.handshake)
        self.master, self.slave = os.openpty()
        raw(self.slave)
        tmp = f"{self.link}.new"
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        os.symlink(os.ttyname(self.slave), tmp)
        os.replace(tmp, self.link)
        for target, name in ((self.from_radio, "cat-radio"), (self.from_rigctld, "cat-rigctld")):
            threading.Thread(target=target, daemon=True, name=name).start()

    def send(self, data):
        with self.write_lock:
            os.write(self.fd, data)

    def ask(self, data, timeout=0.5, tries=2):
        """Send a frame as E1 and wait for the radio's answer to E1 (its body), or None.
        Sent again once: on a one-wire CI-V (the IC-7000 on a DigiRig) a frame meeting
        the radio's own broadcast or rigctld's is lost."""
        with self.ask_lock:
            for _ in range(tries):
                with self.bus:
                    self.replied.clear()
                    self.reply = None
                    self.send(data)
                    if self.replied.wait(timeout):
                        break
            return self.reply

    def key(self, on):
        """The PTT line up or down (RTS on a DigiRig). Never from the console: rigctld's PTT, and unkey."""
        line(self.fd, self.ptt_line or "rts", on, self.ioctl)
        self.keyed = bool(on)

    def rigctld_gone(self):
        """rigctld is not there (its port refuses, or its pty end closed): whatever it keyed goes down."""
        lines_down(self.fd, self.ioctl)
        self.keyed = False

    def answer(self, body, reply):
        """Answer rigctld ourselves, its echo first where the wire echoes (Hamlib reads it back)."""
        out = (civ.PREAMBLE + body + bytes([civ.END])) if self.echoes else b""
        os.write(self.master, out + reply)

    def route(self, body):
        if civ.to(body) == self.radio and len(body) > 1 and body[1] == civ.OASIS:
            return                                  # one-wire CI-V echoes what we sent: never rigctld's
        if civ.to(body) == self.radio and body == self.last:
            self.echoes = True                      # the wire echoes: our own answers carry an echo too
        if civ.is_scope(body):
            self.on_scope(body)
        elif civ.to(body) == civ.OASIS:
            self.reply = body
            self.replied.set()
        else:                                       # rigctld's, or the radio's word to everyone
            if civ.to(body) == civ.RIGCTLD:
                self.rigctld_answered.set()
            os.write(self.master, civ.PREAMBLE + body + bytes([civ.END]))

    def from_radio(self):
        buf = b""
        while True:
            select.select([self.fd], [], [])
            buf += os.read(self.fd, 4096)
            frames, buf = civ.split(buf)
            for body in frames:
                self.route(body)

    def from_rigctld(self):
        buf = b""
        while True:
            select.select([self.master], [], [])
            try:
                chunk = os.read(self.master, 4096)
            except OSError:                         # rigctld not attached, or gone
                self.rigctld_gone()
                time.sleep(UNATTACHED_S)
                continue
            buf += chunk
            frames, buf = civ.split(buf)
            for body in frames:
                if self.guard and civ.is_freq_set(body):
                    self.answer(body, civ.frame(civ.RIGCTLD, self.radio, civ.NG))
                    continue
                if self.ptt_line and civ.is_ptt(body):
                    if len(body) > 4:
                        self.key(body[4])
                        self.answer(body, civ.frame(civ.RIGCTLD, self.radio, civ.OK))
                    else:
                        self.answer(body, civ.frame(civ.RIGCTLD, self.radio, 0x1C, 0x00, int(self.keyed)))
                    continue
                self.last = body
                with self.bus:                      # its answer, or RIGCTLD_WAIT_S, before anyone's next
                    self.rigctld_answered.clear()
                    self.send(civ.PREAMBLE + body + bytes([civ.END]))
                    self.rigctld_answered.wait(RIGCTLD_WAIT_S)


class Passthrough(Sharer):
    """A radio that is not an Icom: rigctld's bytes to the port and back, as
    they come; oasis-cat asks it nothing of its own and keeps no scope."""

    def ask(self, data, timeout=0.5):
        return None

    def from_radio(self):
        while True:
            select.select([self.fd], [], [])
            os.write(self.master, os.read(self.fd, 4096))

    def from_rigctld(self):
        while True:
            select.select([self.master], [], [])
            try:
                chunk = os.read(self.master, 4096)
            except OSError:                         # rigctld not attached, or gone
                self.rigctld_gone()
                time.sleep(UNATTACHED_S)
                continue
            self.send(chunk)
