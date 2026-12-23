"""DMR calls from DSD-FME's console (its stderr), for oasis-dmr. Pure: lines and times
in, slot states and finished calls out.

DSD-FME prints a sync line per burst ("Sync: +DMR ... | Color Code=01 | VC*"; a
repeater's names its slot, "[SLOT1]") and, while a call has a header, a call line
("SLOT 1 TGT=91 SRC=3100001 Group Call", then Private, Emergency, Encrypted).
Two fixes on top of it: a call's colour code is the one most of its bursts read
(its first is often corrupt), and the same slot, talkgroup and source back within
JOIN_S is the same call (one over came out as several).
"""
import collections
import re

ACTIVE_S = 1.5          # a slot with no call line for this long is idle
JOIN_S = 2.0            # the same call back within this is one call; after it, the call is over

ANSI = re.compile(r"\x1b\[[0-9;]*m")
SYNC = re.compile(r"Sync: [+-]DMR\s*(?:\[SLOT([12])\]|slot1\s+\[SLOT(2)\])?.*?Color Code=(\d+)\s*\|\s*(\S+)")
CALL = re.compile(r"SLOT ([12]) TGT=(\d+) SRC=(\d+) (.*)")


class Tracker:
    def __init__(self):
        self.slots = {1: None, 2: None}         # the call on each slot, or None
        self._slot = 1                          # the slot the last sync line was for
        self._cc = None                         # the last colour code read

    def feed(self, line, now):
        """One console line at `now` (seconds). Returns the calls it finished."""
        line = ANSI.sub("", line)
        m = SYNC.search(line)
        if m:
            self._slot = int(m.group(1) or m.group(2) or self._slot)
            self._cc = int(m.group(3))
            call = self.slots[self._slot]
            if m.group(4) == "TLC" and call:        # the terminator: the over ended
                call["active"] = False
            return self.tick(now)
        m = CALL.search(line)
        if not m:
            return self.tick(now)
        slot, tg, src, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        done = self.tick(now)
        call = self.slots[slot]
        if not call or (call["tg"], call["src"]) != (tg, src):
            if call:
                done.append(view(call))
            call = self.slots[slot] = {"slot": slot, "tg": tg, "src": src, "start": now, "last": now,
                                       "ccs": collections.Counter(), "private": False,
                                       "emergency": False, "encrypted": False, "active": True}
        call["last"], call["active"] = now, True
        call["private"] |= "Private" in rest
        call["emergency"] |= "Emergency" in rest
        call["encrypted"] |= "Encrypted" in rest
        if self._cc is not None:
            call["ccs"][self._cc] += 1
        return done

    def tick(self, now):
        """The calls over by `now`; a slot quiet for ACTIVE_S shows idle."""
        done = []
        for slot, call in self.slots.items():
            if not call:
                continue
            if now - call["last"] > JOIN_S:
                done.append(view(call))
                self.slots[slot] = None
            elif now - call["last"] > ACTIVE_S:
                call["active"] = False
        return done

    def now(self):
        """{slot: the call on it as shown, or None}."""
        return {slot: (view(c) if c and c["active"] else None) for slot, c in self.slots.items()}


def cc(counts):
    """The colour code most bursts read, or None."""
    return counts.most_common(1)[0][0] if counts else None


def view(call):
    return {"slot": call["slot"], "tg": call["tg"], "src": call["src"], "start": call["start"],
            "dur": round(call["last"] - call["start"], 1), "cc": cc(call["ccs"]),
            "private": call["private"], "emergency": call["emergency"], "encrypted": call["encrypted"]}
