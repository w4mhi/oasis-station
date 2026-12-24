"""One RT-950 for APRS and Winlink: who has it, what passes, and that nothing
goes out on a frequency the radio has not confirmed. Against a pretend radio."""
import json
import random
import socket
import struct

import pytest

from oasis.plugins.ax25 import ferrite as f
from oasis.plugins.ax25 import radio as radios
from oasis.plugins.ax25 import rig, serkiss

APRS_HZ, GATE = 144_390_000, 144_920_000


def call(text, ssid=0, last=False):
    return bytes(ord(ch) << 1 for ch in text.ljust(6)) + bytes([0x60 | ssid << 1 | last])


def frame(info=b"hello"):
    return call("N0CALL") + call("N0CALL", 10, last=True) + b"\x03\xf0" + info


class Rt950:
    """The radio's side of the cable, by its published protocol."""

    def __init__(self, hz=APRS_HZ, kiss=False, hybrid=True, takes=True):
        self.hz, self.kiss, self.hybrid, self.takes = hz, kiss, hybrid, takes
        self.buf, self.out, self.air, self.sub, self.got = b"", b"", [], False, []
        self.rng, self.part, self.deaf, self.lie = random.Random(4), b"", False, None
        self.busy = lambda: False                                   # a whole frame waits for its APRS task
        self.tail = bytes(range(136))

    def write(self, data):
        self.got.append(data)
        if self.kiss or self.deaf:
            return
        *whole, self.buf = (self.buf + data).split(b"\0")
        for wire in filter(None, whole):
            m = f.opened(wire)
            if m:
                self.request(*m)
            else:
                self.out += f.message(f.ANSWER, 0, bytes([f.BAD_FRAME]))

    def answer(self, kind, seq, payload=b"", status=0):
        self.out += f.message(kind | f.ANSWER, seq, bytes([status]) + payload)

    def request(self, kind, seq, p):
        if kind == f.HELLO:
            self.answer(kind, seq, b"\x01\xf0\x01\x060.9.18\x01")
        elif kind == f.SUBSCRIBE:
            self.sub = self.hybrid
            self.answer(kind, seq, bytes([p[0], 1])) if self.hybrid else self.answer(kind, seq, status=f.BAD_ARGUMENT)
        elif kind == f.READ:
            record = struct.pack("<H", self.hz // 5000) + self.tail
            self.answer(kind, seq, struct.pack("<H", len(record)) + record)
        elif kind == f.WRITE:
            assert p[9:] == self.tail                                # everything else as it was
            if self.takes:
                self.hz = struct.unpack("<H", p[7:9])[0] * 5000
            self.answer(kind, seq)
        elif kind == f.STATE:
            slot = lambda hz, flags: struct.pack("<BHHIBBh", flags, 0, 0, hz // 10, 0, 0, f.NO_LEVEL) + bytes(16)
            self.answer(kind, seq, bytes([1, 2, 0, 88]) + bytes(12) + slot(462_600_000, 1) + slot(444_525_000, 1)
                        + slot(self.lie or self.hz, 16))
        elif kind == f.FRAME:
            if self.busy():
                return self.answer(kind, seq, status=f.BUSY)
            total, offset = struct.unpack("<HH", p[:4])
            self.part = (self.part if offset else b"") + p[4:]
            self.answer(kind, seq)
            if len(self.part) == total:
                self.air.append((self.hz, self.part))
                self.out += bytes(0xFF if self.rng.random() < .6 else self.rng.randrange(1, 256) for _ in range(900))

    def hears(self, data):
        for i in range(0, len(data), f.PART):
            self.out += f.message(f.EVENT, 1, bytes([f.FRAME_EVENT]) + struct.pack("<HH", len(data), i) + data[i:i + f.PART])


class Bench:
    def __init__(self, **kw):
        self.t, self.rt, self.heard, self.want = 100.0, Rt950(**kw), [], APRS_HZ
        self.r = radios.Radio(lambda b: self.rt.write(b), lambda: self.want, lambda owner, fr: self.heard.append((owner, fr)), now=self.t)

    def run(self, seconds, until=lambda: False):
        end = self.t + seconds
        while self.t < end and not until():
            self.r.tick(self.t)
            out, self.rt.out = self.rt.out, b""
            if out:
                self.r.feed(out, self.t)
            self.t += 0.02
        return self

    def borrow(self, hz=GATE, seconds=2):
        said = []
        self.r.borrow(hz, said.append)
        self.run(seconds)
        return said


@pytest.fixture
def on():
    b = Bench().run(2)
    assert (b.r.mode, b.r.owner, b.r.sure, b.rt.sub) == ("hybrid", "aprs", True, True)
    return b


# -- the mode ------------------------------------------------------------------------------------

def test_no_answer_is_kiss_and_it_is_asked_again_but_never_in_a_session():
    b = Bench(kiss=True).run(2)
    assert b.r.mode == "kiss" and len(b.rt.got) == 3
    b.run(31)
    assert len(b.rt.got) == 4
    b.r.kiss_frame(b.t)
    b.run(100)
    assert len(b.rt.got) == 4                                       # a session may be open
    b.rt.kiss = False
    b.run(60)
    assert b.r.mode == "hybrid" and b.r.sure


def test_what_a_radio_in_kiss_mode_is_sent_can_never_be_a_packet():
    b = Bench(kiss=True).run(400)
    assert len(b.rt.got) > 10
    for data in b.rt.got:                                           # opened by port 7, command 14; no mark inside
        assert data[0] == 0x7E and 0xC0 not in data
    assert not b.r.transmit("aprs", frame(), b.t) and not b.r.transmit("winlink", frame(), b.t)


def test_a_ferrite_without_hybrid_mode_is_said_as_such():
    b = Bench(hybrid=False).run(3)
    assert b.r.mode == "old" and b.r.state()["version"] == "0.9.18" and b.rt.air == []


def test_kiss_turned_on_under_way_is_noticed(on):
    on.rt.deaf = True
    on.run(25)
    assert on.r.mode == "kiss" and not on.r.sure


def test_the_subscription_is_kept(on):
    n = len(on.rt.got)
    on.run(60)
    assert on.r.mode == "hybrid" and on.r.sure and len(on.rt.got) - n < 80


# -- who has it ------------------------------------------------------------------------------------

def test_aprs_has_the_radio_and_winlinks_frames_are_dropped(on):
    assert on.r.transmit("aprs", frame(b"pos"), on.t)
    assert not on.r.transmit("winlink", frame(b"sabm"), on.t)
    on.run(1)
    assert on.rt.air == [(APRS_HZ, frame(b"pos"))]
    on.rt.hears(frame(b"x" * 250))
    on.run(1)
    assert on.heard == [("aprs", frame(b"x" * 250))]


def test_a_borrow_moves_the_radio_and_every_frame_with_it(on):
    assert on.borrow() == [True]
    assert on.rt.hz == GATE and on.r.owner == "winlink"
    assert not on.r.transmit("aprs", frame(b"late"), on.t)
    assert on.r.transmit("winlink", frame(b"sabm"), on.t)
    on.run(1)
    on.rt.hears(frame(b"ua"))
    on.run(4)
    assert on.heard == [("winlink", frame(b"ua"))]
    assert on.borrow(APRS_HZ) == [True]
    on.run(20)
    assert on.rt.air == [(GATE, frame(b"sabm"))]                    # "late" is gone, not kept
    assert on.rt.hz == APRS_HZ and on.r.owner == "aprs"


def test_nothing_goes_out_between_the_asking_and_the_read_back(on):
    said = []
    on.r.borrow(GATE, said.append)
    assert not on.r.transmit("winlink", frame(), on.t) and not on.r.transmit("aprs", frame(), on.t)
    on.run(2, until=lambda: said)
    assert said == [True] and on.r.transmit("winlink", frame(), on.t)


def test_a_frequency_the_radio_did_not_take_sends_nothing(on):
    on.rt.takes = False
    assert on.borrow() == [False]
    assert not on.r.transmit("winlink", frame(), on.t)
    on.run(3)
    assert on.rt.air == []


@pytest.mark.parametrize("hz", [144_392_500, 443_050_000, 14_105_000])
def test_a_frequency_out_of_its_reach_is_refused_and_aprs_goes_on(on, hz):
    assert on.borrow(hz, 0) == [False]
    assert on.r.owner == "aprs" and on.r.sure


def test_pat_gone_gives_the_radio_back(on):
    on.borrow()
    on.r.transmit("winlink", frame(), on.t)
    on.run(170)
    assert on.r.owner == "winlink"
    on.run(20)
    assert on.r.owner == "aprs" and on.r.sure and on.rt.hz == APRS_HZ and on.r.state()["idled"] == 1


def test_the_cable_back_after_a_drop_sends_nothing_before_aprs_is_confirmed(on):
    on.borrow()
    on.r.transmit("winlink", frame(b"waiting"), on.t)
    on.r.start(on.t)                                                # the cable went and came
    assert not on.r.transmit("winlink", frame(), on.t) and not on.r.transmit("aprs", frame(), on.t)
    on.run(3)
    assert on.rt.hz == APRS_HZ and on.r.owner == "aprs" and on.r.sure and on.rt.air == []


def test_changed_by_hand_nothing_is_sent_until_retune(on):
    on.rt.hz = 145_000_000
    on.run(3)
    assert on.r.by_hand and not on.r.transmit("aprs", frame(), on.t)
    on.run(20)
    assert on.rt.hz == 145_000_000                                  # the operator is not fought
    on.r.retune()
    on.run(1)
    assert on.rt.hz == APRS_HZ and on.r.sure and not on.r.by_hand
    on.rt.hz = 145_000_000
    on.run(3)
    on.rt.hz = APRS_HZ                                              # or put back on the radio
    on.run(3)
    assert on.r.sure and not on.r.by_hand


def test_the_stations_frequency_changed_moves_it(on):
    on.want = 144_800_000
    on.run(4)
    assert on.rt.hz == 144_800_000 and on.r.sure and on.r.owner == "aprs"


def test_an_old_frame_is_not_sent(on):
    on.r.transmit("aprs", frame(b"old"), on.t - 11)
    on.run(1)
    assert on.rt.air == []


def test_a_connect_announced_holds_aprs_and_waits_for_its_packet(on):
    on.r.transmit("aprs", frame(b"1"), on.t)
    on.run(0.1)
    assert on.r.hold(on.t) is False and not on.r.transmit("aprs", frame(b"2"), on.t)
    on.run(5)
    assert on.r.hold(on.t) is True
    on.run(16)
    assert on.r.transmit("aprs", frame(b"3"), on.t)                 # no connect came


def test_a_frame_is_never_sent_twice(on):
    was = on.rt.answer
    on.rt.answer = lambda kind, seq, p=b"", status=0: None if kind == f.FRAME else was(kind, seq, p, status)
    on.r.transmit("aprs", frame(b"once"), on.t)
    on.run(5)
    assert len(on.rt.air) == 1


# -- the rig Pat sees --------------------------------------------------------------------------------

class Wire:
    def __init__(self, bench, cable=True):
        self.b, self.cable = bench, cable
        self.srv = rig.Server(bench.r, 0)
        self.s = socket.create_connection(self.srv.srv.getsockname())
        self.s.setblocking(False)

    def ask(self, line, seconds=1.0):
        """(the answer, the seconds it took)"""
        self.s.sendall(line.encode() + b"\n")
        start, got = self.b.t, b""
        import select
        while self.b.t - start < seconds and not got.endswith(b"\n"):
            ready = select.select(self.srv.fds(), [], [], 0.001)[0]
            self.srv.step(ready, self.b.t, self.cable)
            self.b.run(0.02)
            try:
                got += self.s.recv(4096)
            except BlockingIOError:
                pass
        return got.decode().strip(), self.b.t - start

    def close(self):
        self.s.close()
        for fd in self.srv.fds():
            fd.close()


@pytest.fixture
def pat(on):
    w = Wire(on)
    yield w
    w.close()


def test_pat_borrows_and_gives_back(on, pat):
    assert pat.ask("\\dump_caps")[0] and pat.ask("\\chk_vfo")[0] == "CHKVFO 0"
    assert pat.ask("\\get_freq")[0] == str(APRS_HZ)
    said, took = pat.ask(f"\\set_freq {GATE}")
    assert said == "RPRT 0" and took < 1 and on.rt.hz == GATE and on.r.owner == "winlink"
    assert pat.ask(f"\\set_freq {APRS_HZ}")[0] == "RPRT 0"
    assert pat.ask("\\get_freq")[0] == str(APRS_HZ)
    on.run(5)
    assert on.r.owner == "aprs" and on.rt.hz == APRS_HZ
    assert pat.ask("\\set_ptt 1")[0].startswith("RPRT -")


def test_a_radio_that_answers_nothing_is_a_no_within_pats_second_and_not_a_borrow(on, pat):
    on.rt.deaf = True
    said, took = pat.ask(f"\\set_freq {GATE}")
    assert said == "RPRT -9" and took < 1
    on.rt.deaf = False
    on.run(10)
    assert on.r.owner == "aprs" and on.rt.hz == APRS_HZ and on.r.sure


def test_a_kiss_radio_or_no_cable_cannot_be_tuned():
    b = Bench(kiss=True).run(2)
    for w in (Wire(b), Wire(b, cable=False)):
        assert w.ask(f"\\set_freq {GATE}")[0] == "RPRT -9" and w.ask("\\oasis_hold")[0] == "RPRT 0"
        assert json.loads(w.ask("\\oasis_state")[0])["mode"] == ("kiss" if w.cable else None)
        w.close()


def test_the_rig_listens_on_loopback_only(pat):
    assert pat.srv.srv.getsockname()[0] == "127.0.0.1"


# -- the words for it ---------------------------------------------------------------------------------

def test_kiss_frames_go_there_and_back():
    fr = frame(b"a\xc0b\xdbc\xdb\xdc")
    assert serkiss.frames_of(serkiss.Frames().feed(serkiss.kiss(fr))) == [fr]


def test_syslog_hears_the_mode_and_the_hand(on):
    now = dict(on.r.state(), cable=True)
    assert [d["syslog"] for _, d, _ in serkiss.told({}, now)] == ["ax25.syslog.radio_hybrid"]
    assert [d["syslog"] for _, d, _ in serkiss.told(now, dict(now, by_hand=True))] == ["ax25.syslog.radio_by_hand"]
    assert serkiss.told(now, dict(now, owner="winlink")) == []       # winlink.connect says that already


# -- all of it on one link -------------------------------------------------------------------------------

def test_the_link_joins_the_cable_aprs_and_the_kernel(monkeypatch):
    import os
    import tempfile
    import time
    import tty

    monkeypatch.setattr(serkiss, "SPEED", serkiss.termios.B9600)     # macOS ptys take no more
    radio_fd, far = os.openpty()
    tty.setraw(far)
    path = os.ttyname(far)
    os.close(far)
    os.set_blocking(radio_fd, False)
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(slave, False)
    rt = Rt950()
    with tempfile.TemporaryDirectory(dir="/tmp") as short:           # a socket's path is short
        at = os.path.join(short, "aprs")
        link = serkiss.Link(master, lambda: path, look_s=0.02, aprs_hz=lambda: APRS_HZ, rig_at=None, aprs_at=at)

        def turn(until, seconds=5):
            end = time.monotonic() + seconds
            while not until() and time.monotonic() < end:
                link.step(0.005)
                try:
                    rt.write(os.read(radio_fd, 4096))
                except (BlockingIOError, OSError):
                    pass
                if rt.out:
                    rt.out = rt.out[os.write(radio_fd, rt.out[:512]):]
            assert until()

        turn(lambda: link.radio.sure)
        assert os.stat(at).st_mode & 0o777 == 0o600
        aprs = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        aprs.connect(at)
        aprs.setblocking(False)
        turn(lambda: link.aprs.client is not None)
        aprs.sendall(serkiss.kiss(frame(b"pos")))
        os.write(slave, serkiss.kiss(frame(b"kernel")))              # the kernel, while APRS has it
        turn(lambda: rt.air)
        turn(lambda: not rt.out)
        rt.hears(frame(b"heard"))
        got = []

        def take():
            try:
                got.append(aprs.recv(4096))
            except BlockingIOError:
                pass
            return got
        turn(take)
        assert rt.air == [(APRS_HZ, frame(b"pos"))] and b"".join(got) == serkiss.kiss(frame(b"heard"))
        link.radio.borrow(GATE, lambda ok: None)
        turn(lambda: link.radio.sure)
        os.write(slave, serkiss.kiss(frame(b"sabm")))
        turn(lambda: len(rt.air) == 2)
        assert rt.air[1] == (GATE, frame(b"sabm"))
        aprs.close()
        link.aprs.srv.close()
    for fd in (radio_fd, master, slave, link.port):
        os.close(fd)


# -- a session on the air (.46, 2026-12-23) -----------------------------------------------------------

def control(byte, src="N0CALL"):
    return call("N0CALL", 10) + call(src, last=True) + bytes([byte])


def test_a_renewal_spoiled_by_a_transmission_does_not_take_the_radio_from_winlink(on):
    # A request that reaches the radio while it transmits is answered "spoiled": it was taken for a restart.
    assert on.borrow() == [True]
    real, on.rt.request = on.rt.request, lambda kind, seq, p: (
        setattr(on.rt, "out", on.rt.out + f.message(f.ANSWER, 0, bytes([f.BAD_FRAME]))) if kind == f.SUBSCRIBE else real(kind, seq, p))
    on.run(8)                                                       # the renewals of 8 s, all spoiled
    assert (on.r.owner, on.r.hz, on.rt.hz) == ("winlink", GATE, GATE)
    on.rt.request = real
    on.run(6)
    assert (on.r.mode, on.r.owner, on.r.sure, on.rt.hz) == ("hybrid", "winlink", True, GATE)
    assert on.r.transmit("winlink", frame(), on.t)


def test_a_radio_that_forgot_hybrid_mode_gets_it_again_for_whoever_had_it(on):
    assert on.borrow() == [True]
    on.r._again()
    on.run(3)
    assert (on.r.mode, on.r.owner, on.r.sure, on.rt.hz) == ("hybrid", "winlink", True, GATE)


def test_the_disconnect_is_heard_out_before_aprs_has_the_radio(on):
    assert on.borrow() == [True]
    said = []
    on.r.borrow(APRS_HZ, said.append)                                # Pat restores the frequency 1 s after it hangs up
    assert said == [True]                                            # and hears yes at once
    assert on.r.transmit("winlink", control(0x53), on.t)             # DISC
    on.run(4)
    assert on.rt.air[-1] == (GATE, control(0x53)) and on.r.owner == "winlink"
    assert not on.r.transmit("aprs", frame(), on.t)
    on.rt.hears(control(0x73))                                       # UA
    on.run(1)
    assert (on.r.owner, on.rt.hz, on.r.sure) == ("aprs", APRS_HZ, True)


def test_a_disconnect_nobody_answers_does_not_keep_the_radio(on):
    on.borrow()
    on.r.borrow(APRS_HZ, lambda ok: None)
    on.r.transmit("winlink", control(0x53), on.t)
    on.run(12)
    assert on.r.owner == "winlink"
    on.run(6)
    assert (on.r.owner, on.r.sure) == ("aprs", True)


def test_with_nothing_to_hear_out_the_radio_goes_back_soon_and_a_new_connect_keeps_it(on):
    on.borrow()
    on.run(5)
    on.r.borrow(APRS_HZ, lambda ok: None)
    on.run(1)
    assert on.r.owner == "winlink" and on.r.dial() == APRS_HZ        # Pat reads it back as the one to restore
    assert on.borrow() == [True]
    on.run(20)
    assert on.r.owner == "winlink"
    on.r.borrow(APRS_HZ, lambda ok: None)
    on.run(5)
    assert (on.r.owner, on.r.sure) == ("aprs", True)


def _busy_after_a_frame(b, seconds):
    """As recorded on .46: the radio takes a frame, and refuses the next while that one waits inside it."""
    taken = []

    def busy():
        if len(b.rt.air) != len(taken):
            taken.append(b.t)
        return bool(taken) and b.t - taken[-1] < seconds
    b.rt.busy = busy


def test_a_frame_refused_as_busy_is_offered_again(on):
    on.borrow()
    _busy_after_a_frame(on, 0.6)
    pair = [frame(b"first " * 12), frame(b"second" * 40)]             # the second in two parts
    for one in pair:
        assert on.r.transmit("winlink", one, on.t)
    on.run(4)
    assert [a for _, a in on.rt.air] == pair                         # in order, each once
    assert on.r.mode == "hybrid" and on.r.sure


def test_a_radio_that_stays_busy_drops_the_frame_and_keeps_hybrid_mode(on):
    on.borrow()
    on.rt.busy = lambda: True
    on.r.transmit("winlink", frame(b"stale"), on.t)
    on.run(12)
    on.rt.busy = lambda: False
    on.run(5)
    assert on.rt.air == [] and on.r.mode == "hybrid" and on.r.owner == "winlink" and on.r.sure


def test_a_frame_still_refused_when_the_radio_changes_hands_is_not_sent(on):
    on.borrow()
    on.rt.busy = lambda: True
    on.r.transmit("winlink", frame(b"for the gateway"), on.t)
    on.run(0.3)
    on.r.tune(APRS_HZ, "aprs")
    on.run(0.5)
    on.rt.busy = lambda: False
    on.run(5)
    assert on.rt.air == [] and on.r.owner == "aprs" and on.r.sure


def test_an_aprs_frame_refused_before_a_connect_does_not_come_back(on):
    on.rt.busy = lambda: True
    on.r.transmit("aprs", frame(b"beacon"), on.t)
    on.run(1, until=lambda: on.r.flying and on.r.flying.kind == f.FRAME)
    on.r.hold(on.t)
    on.run(0.3)
    on.rt.busy = lambda: False
    on.run(5)
    assert on.rt.air == [] and on.r.hold(on.t)
