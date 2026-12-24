"""The RT-950 on the cable: which mode it is in, who has it, and what passes.

  kiss     no answer to HELLO: its KISS mode, taken as such. The kernel's bytes
           pass as they are, on the frequency set on the radio. No APRS.
  hybrid   it answers: OASIS sets the packet frequency and passes frames by
           Ferrite's link protocol (ferrite.py). APRS has the radio; Winlink
           borrows it by asking for another frequency (rig.py) and gives it
           back by asking for the APRS one.
  old      it answers, and its Ferrite has no Hybrid mode (before 0.9.17).

Frames pass for the owner of the moment only, and only while the radio is known
to be on the owner's frequency; all others are dropped, never kept for later.
No port here: write() takes the bytes, the clock is given, so tests run it dry.
"""
import struct
from collections import deque

from oasis.plugins.ax25 import ferrite as f

ASKING, KISS, HYBRID, OLD = "asking", "kiss", "hybrid", "old"
APRS, WINLINK = "aprs", "winlink"
ASK_S = 30                  # between two HELLOs to a radio that does not answer
SESSION_S = 120             # a KISS frame this recent: a session may be open, nothing is asked
ANSWER_S = 0.5
RENEW_S, RENEW_LATE_S = 3, 7    # Hybrid mode ends 10 s after the last SUBSCRIBE
LOOK_S = 2                  # STATE
NOISE_S = 0.15              # bytes that end no message: it transmits, and spoils what it is sent
AIR_S = 3.5                 # after a frame was taken: its transmission, at most, before the port is quiet again
FRAME_AGE_S, FRAMES_MAX = 10, 8
BUSY_S = 0.1                # a frame refused as busy (it holds one at a time, up to 0.5 s seen): offered again after this
IDLE_S = 180                # borrowed, and no frame either way: Pat is gone, APRS gets it back
LINGER_S, SOON_S = 15, 3    # given back: a disconnect's answer is waited for, at most, and with none sent
RESEND_S = 0.5              # a renewal the radio got spoiled (it transmits): asked again after this
HOLD_S = 15                 # a CONNECT announced: APRS sends nothing meanwhile
# In KISS mode the bytes after a frame open the next one. This one opens it as port 7, command 14: the
# radio drops it whatever follows, so a HELLO can never be taken for a packet.
SHIELD = b"\x7e"


DISC, UA, DM, SABM = 0x43, 0x63, 0x0F, 0x2F      # AX.25 control bytes, without the poll bit


def _control(frame):
    """The control byte after the addresses (the last has its low bit set), or None."""
    end = next((i for i in range(0, len(frame) - 1) if frame[i] & 1), None)
    return frame[end + 1] & ~0x10 if end is not None and end % 7 == 6 else None


class Request:
    def __init__(self, kind, payload, done, tries=3, urgent=False):
        self.kind, self.payload, self.done, self.tries, self.urgent = kind, payload, done, tries, urgent
        self.seq = self.sent = None


class Radio:
    """feed() the port's bytes, tick() often, out: write(bytes). heard(owner,
    frame) gets what it hears; changed() is called when state() may differ."""

    def __init__(self, write, aprs_hz, heard, changed=lambda: None, now=0.0):
        self.write, self.aprs_hz, self.heard, self.changed = write, aprs_hz, heard, changed
        self.seq, self.hellos = 0, f.hello_seqs()
        self.last_heard = None
        self.idled = 0                                  # times APRS took the radio from a silent session
        self.start(now)

    # -- the cable -------------------------------------------------------------------------

    def start(self, now):
        """The cable is open (again): nothing is known, nothing passes."""
        self.mode, self.now = ASKING, now
        self.version, self.radio, self.kiss_seen = None, None, False
        self.queue, self.flying = deque(), None
        self.dec, self.parts = f.Decoder(self._awaited), f.Heard()
        self.owner, self.hz, self.sure, self.by_hand = APRS, None, False, False
        self.waiting, self.tune_id = deque(), 0
        self.renewed = self.looked = self.noise = self.taken = float("-inf")
        self.passed = self.asked = float("-inf")
        self.held_until = self.spoiled = self.refused = float("-inf")
        self.ending, self.bye = None, None              # given back at; a disconnect: "sent", then "heard"
        self.lent = None                                # Winlink's frequency, to go back to after _again
        self._hello(3)

    def _awaited(self, kind, seq):
        r = self.flying
        # 0x80, 0: "what you sent came spoiled", from a radio that could not read whose it was.
        # To a HELLO it is only the SHIELD's answer.
        return bool(r) and ((kind, seq) == (r.kind | f.ANSWER, r.seq)
                            or (kind, seq) == (f.ANSWER, 0) and r.kind != f.HELLO)

    def feed(self, data, now):
        self.now = now
        if self.mode == KISS and not self.flying:
            return
        got = self.dec.feed(data)
        self.noise = float("-inf") if not self.dec.buf else now
        for kind, seq, payload in got:
            if kind == f.EVENT:
                frame = self.parts.feed(payload)
                if frame and self.mode == HYBRID:
                    self._heard(frame)
            elif self._awaited(kind, seq):
                self._answered(payload)

    def _heard(self, frame):
        self.passed, self.last_heard = self.now, self.now
        if self.bye == "sent" and _control(frame) in (UA, DM):
            self.bye = "heard"
        if self.sure:
            self.heard(self.owner, frame)
        self.changed()

    # -- requests, one at a time ------------------------------------------------------------

    def _ask(self, kind, payload=b"", done=lambda ok, answer: None, tries=3, urgent=False):
        self.queue.append(Request(kind, payload, done, tries, urgent))

    def quiet(self):
        """The radio is not transmitting, as far as the port tells."""
        return self.now - self.noise > NOISE_S and self.now - self.taken > AIR_S

    def _send(self, r):
        if r.kind == f.HELLO:
            self.seq = next((s for s in self.hellos if s > self.seq), self.hellos[0])
        else:
            self.seq = self.seq % 255 + 1
        r.seq, r.sent, r.tries = self.seq, self.now, r.tries - 1
        self.flying = r
        self.write((SHIELD if r.kind == f.HELLO else b"") + b"\0" + f.message(r.kind, r.seq, r.payload))

    def _answered(self, payload):
        r, self.flying = self.flying, None
        status = payload[0] if payload else f.BAD_FRAME
        if status == f.BUSY and r.kind == f.FRAME:              # _next_frame's: it waits, others may pass
            return r.done(False, status)
        if status in (f.BAD_FRAME, f.BUSY) and r.tries > 0:     # not taken, so sending it again is safe
            self.queue.appendleft(r)
            return
        r.done(status == f.OK, payload[1:] if status == f.OK else status)

    def _no_answer(self):
        r, self.flying = self.flying, None
        # A frame with no answer may have gone out: never sent twice.
        if r.tries > 0 and r.kind != f.FRAME:
            self.queue.appendleft(r)
            return
        r.done(False, None)

    def tick(self, now):
        self.now = now
        if self.flying:
            if now - self.flying.sent < ANSWER_S:
                return
            self._no_answer()
        if self.mode == HYBRID:
            self._keep()
        elif now - self.asked > ASK_S and now - self.passed > SESSION_S:
            self._hello(1)
        if self.flying:
            return
        if self.queue:
            r = self.queue[0]
            if r.urgent or r.kind == f.HELLO or now - self.noise > NOISE_S:
                self._send(self.queue.popleft())
        elif self.mode == HYBRID and self.waiting:
            self._next_frame()

    # -- the mode ------------------------------------------------------------------------------

    def _hello(self, tries):
        self.asked = self.now
        self._ask(f.HELLO, f.hello_payload(), self._greeted, tries)

    def _greeted(self, ok, answer):
        doc = f.hello(answer) if ok else None
        if doc is None:
            self._to(KISS)
            return
        self.version = doc["version"]
        if doc["protocol"] != 1:
            self._to(OLD)
            return
        self._ask(f.SUBSCRIBE, bytes([f.FRAMES, 0, 0]), self._subscribed)

    def _subscribed(self, ok, answer):
        if not ok:
            if answer is None:
                self._again()
            else:
                self._to(OLD)
            return
        self.renewed = self.now
        self._to(HYBRID)
        lent, self.lent = self.lent, None
        self.tune(lent or self.aprs_hz(), WINLINK if lent else APRS)

    def _to(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.waiting.clear()
            self.changed()

    def _again(self):
        """It stopped answering, or forgot Hybrid mode: switched off, or KISS was turned on.
        A session under way keeps the radio if it comes back."""
        last, lent = self.last_heard, self.hz if self.owner == WINLINK and self.ending is None else None
        self.start(self.now)
        self.last_heard, self.lent = last, lent
        self.changed()

    def kiss_frame(self, now):
        """A KISS frame passed, either way: the radio is in KISS mode, a session may be open."""
        self.passed = now

    def kiss_heard(self, now):
        self.passed, self.last_heard, self.kiss_seen = now, now, True
        self.changed()

    # -- keeping it --------------------------------------------------------------------------

    def _keep(self):
        since = self.now - self.renewed
        if any(r.kind in (f.SUBSCRIBE, f.STATE) for r in self.queue) or self.now - self.spoiled < RESEND_S:
            pass
        elif since > RENEW_S and self.quiet() or since > RENEW_LATE_S:
            self._ask(f.SUBSCRIBE, bytes([f.FRAMES, 0, 1]), self._renewed, 1, urgent=since > RENEW_LATE_S)
        elif self.now - self.looked > LOOK_S and self.quiet():
            self.looked = self.now
            self._ask(f.STATE, b"", self._looked, 1)
        if self.owner == WINLINK and not self.by_hand and self.now - self.passed > IDLE_S and not self.queue:
            self.idled += 1
            self.tune(self.aprs_hz(), APRS)
        elif self.ending is not None and self._ended():
            self.tune(self.aprs_hz(), APRS)

    def _ended(self):
        """Winlink gave the radio back: True once its disconnect was answered, or nothing is left to hear out."""
        if self.queue or self.waiting or not self.quiet():
            return False
        since = self.now - self.ending
        return self.bye == "heard" or since > LINGER_S or self.bye is None and since > SOON_S

    def _renewed(self, ok, answer):
        if ok and answer and answer[0] == f.FRAMES:
            self.renewed = self.now
        elif answer in (f.BAD_FRAME, f.BUSY):               # it transmits, or is busy: it is there
            self.spoiled = self.now
        elif answer is not None or self.now - self.renewed > 10 + RENEW_S:
            self._again()

    def _looked(self, ok, answer):
        doc = f.state(answer) if ok else None
        if doc is None:
            return
        was, self.radio = self.radio, doc
        at = doc["slots"]["C"]["hz"]
        if self.sure and at != self.hz:                     # changed on the radio: nothing is sent there
            self.sure, self.by_hand = False, True
            self.waiting.clear()
        elif self.by_hand and at == self.hz:
            self.sure, self.by_hand = True, False
        elif not self.sure and not self.by_hand and not self.queue:
            self.tune(self.hz or self.aprs_hz(), self.owner)            # a tuning that failed: once more
        elif self.sure and self.owner == APRS and self.hz != self.aprs_hz():
            self.tune(self.aprs_hz(), APRS)                             # the station's setting changed
        if doc != was:
            self.changed()

    # -- the frequency -----------------------------------------------------------------------

    def tune(self, hz, owner, done=lambda ok: None):
        """The radio to hz for owner. done(True) only once the radio read it back."""
        self.tune_id += 1
        mine = self.tune_id
        self.owner, self.hz, self.sure, self.by_hand = owner, hz, False, False
        self.ending = self.bye = None
        self.waiting.clear()
        self.passed = self.now
        self.changed()

        def end(ok):
            if mine != self.tune_id:
                return done(False)
            self.sure = ok
            self.changed()
            done(ok)

        def read(ok, answer):
            if not ok or mine != self.tune_id:
                return end(False)
            total = struct.unpack("<H", answer[:2])[0] if len(answer) > 2 else 0
            if total != len(answer) - 2:                    # longer than one message: a record not known here
                return end(False)
            self._ask(f.WRITE, struct.pack("<BHHH", f.APRS_RECORD, 0, 0, total) + f.tuned(answer[2:], hz), wrote, urgent=True)

        def wrote(ok, answer):
            if not ok or mine != self.tune_id:
                return end(False)
            self._ask(f.STATE, b"", confirm, urgent=True)

        def confirm(ok, answer):
            doc = f.state(answer) if ok else None
            if doc:
                self.radio = doc
            end(bool(doc) and doc["slots"]["C"]["hz"] == hz and doc["slots"]["C"]["held"])

        if f.units(hz) is None:
            return end(False)
        self._ask(f.READ, struct.pack("<BHHB", f.APRS_RECORD, 0, 0, f.PART), read)

    def borrow(self, hz, done):
        """Winlink's frequency, or the APRS one back (rig.py)."""
        if self.mode != HYBRID or f.units(hz) is None:
            return done(False)
        self.held_until = float("-inf")
        if hz == self.aprs_hz() and self.owner == WINLINK and self.sure:
            # Pat restores the frequency 1 s after it hangs up: the gateway may not have heard
            # the disconnect yet, and would keep the session. Said yes, done when it is over.
            if self.ending is None:
                self.ending = self.now
            return done(True)
        self.tune(hz, APRS if hz == self.aprs_hz() else WINLINK, done)

    def dial(self):
        """The frequency as Pat is told it: the APRS one from the moment it gave the radio back."""
        return self.aprs_hz() if self.ending is not None else self.hz

    def retune(self):
        """The operator's RETUNE, after the frequency was changed on the radio."""
        if self.mode == HYBRID and self.hz:
            self.tune(self.hz, self.owner)

    def hold(self, now):
        """A CONNECT is coming: APRS sends nothing more. True once the radio is quiet."""
        self.now = now
        self.held_until = now + HOLD_S
        if self.owner == APRS:
            self.waiting.clear()
        return self.quiet() and not (self.flying and self.flying.kind == f.FRAME)

    # -- frames to the air -----------------------------------------------------------------------

    def transmit(self, owner, frame, now):
        """A frame from Winlink's port or from APRS. False: dropped."""
        self.now = now
        if (self.mode != HYBRID or owner != self.owner or not self.sure or not f.FRAME_MIN <= len(frame) <= f.FRAME_MAX
                or owner == APRS and now < self.held_until or len(self.waiting) >= FRAMES_MAX):
            return False
        self.waiting.append((now, frame))
        if owner == WINLINK:
            what = _control(frame)
            self.bye = "sent" if what == DISC else None if what == SABM else self.bye
        return True

    def _next_frame(self):
        at, frame = self.waiting[0]
        if self.now - at > FRAME_AGE_S:
            self.waiting.popleft()
            return
        if self.now - self.noise <= NOISE_S or self.now - self.refused < BUSY_S:
            return
        self.waiting.popleft()
        self.taken = self.passed = self.now
        parts, mine = f.frame_parts(frame), self.tune_id

        def part(i):
            def done(ok, answer):
                if ok and i + 1 < len(parts):
                    self.queue.appendleft(Request(f.FRAME, parts[i + 1], part(i + 1), urgent=True))
                elif (answer == f.BUSY and mine == self.tune_id     # not taken: first in line again, till it is old
                        and not (self.owner == APRS and self.now < self.held_until)):
                    self.refused = self.now
                    self.waiting.appendleft((at, frame))
            return done
        self.queue.appendleft(Request(f.FRAME, parts[0], part(0)))

    # -- what is said of it ------------------------------------------------------------------------

    def state(self):
        r = self.radio or {}
        return {"mode": self.mode, "version": self.version, "kiss_seen": self.kiss_seen,
                "owner": self.owner if self.mode == HYBRID else None, "hz": self.hz if self.mode == HYBRID else None,
                "sure": self.sure, "by_hand": self.by_hand, "dry": r.get("dry"), "battery": r.get("battery"),
                "slots": r.get("slots"), "heard": self.last_heard, "idled": self.idled}
