"""A CAT radio as oasis-cat drives it: rigctld for what Hamlib does right, and
on an Icom CI-V as E1 (through the sharer) for what it cannot tell or names
wrongly (the IC-705, .46 2026-10-16): the mode (no WFM in Hamlib's IC-705
list), the filter and its width, the data mode, the duplex, the squelch's
state, the TSQL tone. The model (Hamlib's caps and cat.json's add-ons) says
what is read and set at all; a radio without OASIS's CI-V code gets its mode
from Hamlib.

Nothing here keys the radio: no control sets PTT."""
import time

from oasis.plugins.cat import civ, gateway as gatewaymod, rig as rigctl

LEVELS = {"SQL", "AF", "RF", "RFPOWER"}
TONE_MODES = {"OFF", "TONE", "TSQL"}
CTCSS = (670, 693, 719, 744, 770, 797, 825, 854, 885, 915, 948, 974, 1000, 1035, 1072, 1109, 1148, 1188, 1230, 1273,
         1318, 1365, 1413, 1462, 1514, 1567, 1598, 1622, 1655, 1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899, 1928,
         1966, 1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541)
NO_FILTER = {"WFM", "DV"}            # the radio has no filter choice in these
CARD_GAIN_MAX = 35                   # a CM108's capture steps (1 dB each, -12..+23 dB)


class Refused(ValueError):
    """A control the radio, or this module, will not take."""


DATA_MOD, USB = "0119", b"\x01"        # the radio's modulation in a data mode, from USB
HELD_OPS = {"mode", "data", "filter"}   # what would take the radio out of FM-D under Winlink
# Under satellites only the Doppler tracker tunes (sat_tune, sat_mode); the hold lapses unless
# renewed, so a killed oasis-satellites never leaves the radio held.
SAT_HELD_OPS = {"tune", "mode", "data", "filter", "shift", "offset", "tone_mode", "tone"}
SAT_OPS = {"sat_tune", "sat_mode"}
SAT_LEASE_S = 30

# cat.json's words for rigctld's fields, and for the controls (a level by its name).
READ_WORD = {"freq_hz": "freq", "strength_db": "s", "ptt": "ptt", "rf_power": "rfpower", "squelch": "sql",
             "af": "af", "rf_gain": "rf", "shift": "duplex", "offset_hz": "offset", "tone_dhz": "tone", "tone_on": "tone",
             "tsql_on": "tsql", "po_w": "po", "swr": "swr", "alc": "alc"}
SET_WORD = {"tune": "freq", "mode": "mode", "data": "data", "filter": "filter", "shift": "duplex",
            "offset": "offset", "tone_mode": "tone", "tone": "tone"}
LEVEL_WORD = {"SQL": "sql", "AF": "af", "RF": "rf", "RFPOWER": "rfpower"}
EXTRA_OPS = {"span": "scope", "menu_read": "winlink_hold", "menu_level": "winlink_hold"}
HAMLIB_SHIFT = {"S": "0", "-": "-", "+": "+"}


def _level(value):
    """A 0..1 level a client sent back, or None."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if 0.0 <= v <= 1.0 else None


class Radio:
    def __init__(self, rig, sharer, address=0xA4, rest=None, proc=gatewaymod.read_proc, clock=time.monotonic,
                 model=None, port_owner=None, card_gain=None):
        self.rig, self.sharer, self.address = rig, sharer, address
        self.port_owner = port_owner if port_owner is not None else sharer    # holds the port: lowers PTT lines
        self.refusals = rigctl.Refusals()        # Hamlib's caps are a claim: what the radio keeps refusing goes
        self.card_gain = card_gain               # a DigiRig's CM108 capture, set at once (RX GAIN)
        # None: every word (a test's radio); a model: only what cat.json says it does.
        self.reads, self.sets, self.extras = ((set(model["reads"]), set(model["sets"]), set(model["extras"]))
                                              if model else (None, None, None))
        # The RMS gateway beside Pat (gateway.py): where the radio rests, read now and then.
        self.rest_of, self.proc, self.clock = rest or (lambda: None), proc, clock
        self.gateway, self.rest, self.rest_at = gatewaymod.Gateway(), None, None
        self.filters = {}                # the filter last seen in each mode
        self.mode, self.filter, self.data = None, 1, False
        self.held = None                 # while the Winlink chain runs: what the radio was before (the IC-705's FM-D)
        self.winlink = False             # the Winlink chain runs on this radio (any model): RADIO shows it held
        self.sat = None                  # while satellites listens: {"sql": the squelch to put back, "at": renewed}

    def can(self, words, word):
        return words is None or word in words

    def civ(self, frame, parse):
        if self.sharer is None:
            return None
        body = self.sharer.ask(frame)
        return parse(body) if body else None

    # -- reading ---------------------------------------------------------------------
    def _reads(self, table):
        return tuple(r for r in table if self.can(self.reads, READ_WORD[r[0]]))

    def look(self, n):
        # An Icom's shift is read over CI-V below, never twice.
        table = [f for f in self._reads(rigctl.READS) if f[0] != "shift" or self.sharer is None]
        out = rigctl.read(self.rig, n, table, self.refusals)
        out["held"] = self.winlink                   # the console shows it and leaves MODE, DATA, FILTER alone
        if self.sat and self.clock() - self.sat["at"] > SAT_LEASE_S:
            self._sat_release()
        out["held_by"] = "satellites" if self.sat else "winlink" if self.winlink else None
        r = lambda word: self.can(self.reads, word)
        if r("mode") and self.sharer is None:        # not an Icom: Hamlib names the mode
            try:
                m = self.rig.ask("m")
            except rigctl.RigError:
                m = {}
            if m.get("Mode"):
                self.mode = out["mode"] = m["Mode"]
        mf = self.civ(civ.read_mode(self.address), civ.parse_mode) if r("mode") else None
        if mf:
            self.mode, self.filter = mf
            self.filters[self.mode] = self.filter
            out["mode"] = mf[0]
            if r("filter"):
                out["filter"] = mf[1]
        sq = self.civ(civ.read_squelch(self.address), civ.parse_squelch) if r("squelch_open") else None
        if sq is not None:
            out["open"] = sq
        if n % 10 == 0:
            data = self.civ(civ.read_data(self.address), civ.parse_data) if r("data") else None
            if data is not None:
                self.data = out["data"] = data
            dup = self.civ(civ.read_duplex(self.address), civ.parse_duplex) if r("duplex") else None
            if dup:
                out["shift"] = dup
            tsql = self.civ(civ.read_tsql(self.address), civ.parse_tsql) if r("tsql") else None
            if tsql is not None:
                out["tsql_dhz"] = tsql
            vd = self.civ(civ.read_vd(self.address), civ.parse_vd) if r("supply") else None
            if vd is not None:
                out["vd_v"] = civ.vd_volts(vd)
            if r("width") and self.mode and self.mode not in NO_FILTER | {"FM"}:
                w = self.civ(civ.read_width(self.address), lambda b: civ.parse_width(b, self.mode))
                if w:
                    out["width_hz"] = w
        if out.get("ptt"):
            out.update(rigctl.read(self.rig, 0, self._reads(rigctl.TX_READS), self.refusals))
        if self.winlink and n % 5 == 0:
            self.watch_gateway(out.get("freq_hz"))
        out["gateway"] = ({"listening": self.gateway.listening, "busy": self.gateway.busy, "rest_hz": self.rest[0]}
                          if self.rest else None)
        return out

    def watch_gateway(self, freq_hz):
        """While Winlink holds the radio: the gateway's rest and guard (gateway.py)."""
        now = self.clock()
        if self.rest_at is None or now - self.rest_at >= gatewaymod.REST_EVERY_S:
            self.rest, self.rest_at = self.rest_of(), now
        tune = self.gateway.step(now, self.proc(), self.rest, freq_hz)
        if self.sharer is not None:
            self.sharer.guard = self.gateway.busy
        if tune is not None:
            self.say(f"F {tune}")

    # -- controls ------------------------------------------------------------------
    def control(self, op, a):
        do = getattr(self, f"op_{op}", None)
        if do is None:
            raise Refused(f"no control {op!r}")
        if self.winlink and op in HELD_OPS:
            raise Refused("Winlink holds the radio in FM-D" if self.can(self.extras, "winlink_hold") else "Winlink holds the radio's mode")
        if self.sat and op in SAT_HELD_OPS:
            raise Refused("satellites holds the radio for a pass")
        if op in SAT_OPS and not self.sat:
            raise Refused("satellites does not hold this radio")
        word = LEVEL_WORD.get(a.get("name")) if op == "level" else SET_WORD.get(op)
        if (word and not self.can(self.sets, word)) or (op in EXTRA_OPS and not self.can(self.extras, EXTRA_OPS[op])):
            raise Refused(f"this radio does not take {op}")
        return do(a)

    def say(self, command):
        try:
            self.rig.ask(command)
        except rigctl.RigError as exc:
            raise Refused(str(exc)) from exc

    def send(self, frame):
        body = None if self.sharer is None else self.sharer.ask(frame)
        if body is None:
            raise Refused("the radio did not answer")
        if len(body) >= 3 and body[2] == civ.NG:
            raise Refused("the radio refused it")

    def op_tune(self, a):
        if self.gateway.busy:
            raise Refused("the RMS gateway has a session on this radio: it stays on its frequency")
        hz = int(a.get("hz", 0))
        if not 30_000 <= hz <= 470_000_000:
            raise Refused(f"{hz} Hz is outside the radio")
        self.say(f"F {hz}")

    def op_satellites(self, a):
        """The satellites hold: on (renewed while it listens) opens the squelch,
        off puts back only the squelch; the dial and mode stay where the pass left them.
        The answer carries the squelch kept, and a renewal sends it back: after an
        oasis-cat restart mid-pass the radio's own squelch is the opened one."""
        if not a.get("on"):
            self._sat_release()
            return {"held": False}
        if self.winlink:
            raise Refused("Winlink holds this radio")
        if self.sat is None:
            sql = None
            if self.can(self.sets, "sql"):
                try:
                    sql = _level(a.get("sql"))
                    if sql is None:
                        sql = float(self.rig.ask("l SQL").get("value"))
                    self.say("L SQL 0.000")
                except (rigctl.RigError, TypeError, ValueError):
                    sql = None
            self.sat = {"sql": sql}
        self.sat["at"] = self.clock()
        return {"held": True, "sql": self.sat["sql"]}

    def _sat_release(self):
        sat, self.sat = self.sat, None
        if sat and sat["sql"] is not None:
            try:
                self.say(f"L SQL {sat['sql']:.3f}")
            except Refused:
                pass                                # the radio keeps its open squelch: never a failed stop

    def op_sat_tune(self, a):
        hz = int(a.get("hz", 0))
        if not 30_000 <= hz <= 470_000_000:
            raise Refused(f"{hz} Hz is outside the radio")
        self.say(f"F {hz}")

    def op_sat_mode(self, a):
        return self.op_mode(a)

    def op_mode(self, a):
        mode = a.get("mode")
        if mode not in civ.CODES:
            raise Refused(f"mode {mode!r}")
        if self.sharer is None:                     # not an Icom: Hamlib's mode, the radio's own width
            self.say(f"M {mode} 0")
        else:
            self.send(civ.set_filter(self.address, mode, self.filters.get(mode, 1)))
        self.mode = mode

    def op_data(self, a):
        on = bool(a.get("on"))
        if on and self.mode not in {"FM", "AM", "USB", "LSB"}:
            raise Refused(f"no data mode in {self.mode}")
        self.send(civ.set_data(self.address, on, self.filter or 1))

    def op_filter(self, a):
        n = int(a.get("n", 0))
        if n not in (1, 2, 3) or not self.mode or self.mode in NO_FILTER:
            raise Refused(f"filter {n} in {self.mode}")
        self.send(civ.set_data(self.address, True, n) if self.data else civ.set_filter(self.address, self.mode, n))
        self.filter = self.filters[self.mode] = n

    def op_level(self, a):
        name, value = a.get("name"), float(a.get("value", -1))
        if name not in LEVELS or not 0 <= value <= 1:
            raise Refused(f"level {name}={value}")
        self.say(f"L {name} {value:.3f}")

    def op_card_gain(self, a):
        """RX GAIN: the radio interface's own sound card (a DigiRig's CM108), 0..35, at once."""
        value = a.get("value")
        if self.card_gain is None:
            raise Refused("this radio's sound card has no RX gain of OASIS's")
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= CARD_GAIN_MAX:
            raise Refused(f"RX gain {value!r}")
        self.card_gain(value)
        return {"rx_gain": value}

    def op_shift(self, a):
        shift = a.get("shift")
        if shift not in civ.DUPLEX:
            raise Refused(f"shift {shift!r}")
        if self.sharer is None:
            self.say(f"R {HAMLIB_SHIFT[shift]}")
        else:
            self.send(civ.set_duplex(self.address, shift))

    def op_offset(self, a):
        hz = int(a.get("hz", -1))
        if not 0 <= hz <= 10_000_000:
            raise Refused(f"offset {hz}")
        self.say(f"O {hz}")

    def op_tone_mode(self, a):
        mode = a.get("mode")
        if mode not in TONE_MODES:
            raise Refused(f"tone {mode!r}")
        self.say(f"U TONE {int(mode == 'TONE')}")
        self.say(f"U TSQL {int(mode == 'TSQL')}")

    def op_span(self, a):
        hz = int(a.get("hz", 0))
        if hz not in civ.SPANS:
            raise Refused(f"span {hz}")
        self.send(civ.set_span(self.address, hz))

    def op_tone(self, a):
        dhz, which = int(a.get("dhz", 0)), a.get("which", "TONE")
        if dhz not in CTCSS:
            raise Refused(f"tone {dhz / 10} Hz")
        if which == "TSQL":
            self.send(civ.set_tsql(self.address, dhz))
        else:
            self.say(f"C {dhz}")

    def op_menu_read(self, a):
        """A menu item's value as hex, read only: what the Winlink chain's settings are found by."""
        addr = a.get("item")
        try:
            frame = civ.read_menu(self.address, addr)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        value = self.civ(frame, lambda b: civ.parse_menu(b, addr))
        if value is None:
            raise Refused(f"menu item {addr}: no answer")
        return {"item": addr, "value": value.hex()}

    def op_winlink(self, a):
        if a.get("on") and self.sat:
            raise Refused("satellites holds this radio for a pass")
        return self._op_winlink(a)

    def _op_winlink(self, a):
        """The Winlink chain's hold (its TNC unit, before Direwolf starts and after
        it stops): on puts the radio in FM-D with DATA MOD = USB, remembering what
        it found; off puts that back, only where the radio still is as OASIS left
        it (never over the operator's own change). The frequency is Pat's, and
        the RMS gateway's beside it (gateway.py)."""
        self.winlink = bool(a.get("on"))
        if not self.can(self.extras, "winlink_hold"):     # a radio with no FM-D to hold (the IC-7000): held all the same
            if not a.get("on"):
                self.unkey()
            return {"held": self.winlink}
        if a.get("on"):
            self.rest_at = None                         # the gateway's settings read at the next watch
            if self.held is None:
                mf = self.civ(civ.read_mode(self.address), civ.parse_mode)
                data = self.civ(civ.read_data(self.address), civ.parse_data)
                mod = self.civ(civ.read_menu(self.address, DATA_MOD), lambda b: civ.parse_menu(b, DATA_MOD))
                if mf is None or data is None or mod is None:
                    raise Refused("the radio did not answer")
                n = self.filters.get("FM", mf[1] if mf[0] == "FM" else 1)
                self.send(civ.set_filter(self.address, "FM", n))
                self.send(civ.set_data(self.address, True, n))
                if mod != USB:
                    self.send(civ.set_menu(self.address, DATA_MOD, USB))
                self.held = {"mode": mf[0], "filter": mf[1], "data": data, "mod": mod}
                self.mode, self.filter, self.data = "FM", n, True
            return {"held": True}
        held, self.held = self.held, None
        self.unkey()
        self.gateway.reset()
        self.rest = None
        if self.sharer is not None:
            self.sharer.guard = False
        if held is not None:
            mf = self.civ(civ.read_mode(self.address), civ.parse_mode)
            data = self.civ(civ.read_data(self.address), civ.parse_data)
            if mf and mf[0] == "FM" and data:
                if held["mode"] in civ.CODES:
                    self.send(civ.set_filter(self.address, held["mode"], held["filter"]))
                if held["data"]:
                    self.send(civ.set_data(self.address, True, held["filter"]))
            if held["mod"] != USB and held["mod"] in civ.WRITABLE[DATA_MOD]:
                self.send(civ.set_menu(self.address, DATA_MOD, held["mod"]))
        return {"held": False, "restored": held is not None}

    def unkey(self):
        """Direwolf gone: the PTT line down on a radio keyed by it (never keyed from here)."""
        if self.sharer is not None and getattr(self.sharer, "ptt_line", None) and self.sharer.keyed:
            self.sharer.key(False)

    def rigctld_gone(self):
        """rigctld not running: a line it may have keyed (--ptt-file, or the sharer's) goes down."""
        if self.port_owner is not None:
            self.port_owner.rigctld_gone()

    def op_menu_level(self, a):
        """A level item (civ.LEVEL_ITEMS) set to 0..255; its value read back."""
        addr = a.get("item")
        try:
            frame = civ.set_menu(self.address, addr, civ.level_bytes(a.get("value")))
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        self.send(frame)
        value = self.civ(civ.read_menu(self.address, addr), lambda b: civ.parse_menu(b, addr))
        return {"item": addr, "value": civ.parse_level(value)}
