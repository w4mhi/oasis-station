"""ADS-B's traffic source (manifest "traffic"): the aircraft dump1090-fa
decodes, as they are decoded, onto the traffic bus. Runs in
oasis-traffic-sources.

No polling: dump1090-fa pushes every decoded message to port 30003 in SBS
(BaseStation) form, one line each; this listens there. (aircraft.json is
rewritten every second in RAM, but reading it would be a poll.) Each line
carries some of an aircraft's fields; they are kept per aircraft and the
aircraft is published when it changed: at most once per COALESCE_S, so a
burst of messages is one event. An aircraft not heard for EXPIRE_S (dump1090-fa's
own window) is published gone.

SBS fields used (0-based): 1 type, 4 ICAO address, 10 callsign, 11 altitude
(ft), 12 ground speed (kt), 13 track, 14 lat, 15 lon, 16 vertical rate
(ft/min), 17 squawk, 19 emergency (-1 true), 21 on the ground (-1 true).

The row is TRAFFIC's (the old ten columns), any source's shape:
  id, source, via, call, type, heard_at (epoch s), alt_ft, speed_kt, course,
  lat, lon, emergency; plus this source's own: hex, squawk, vrate_fpm,
  on_ground, category (aircraft.json's), military (confirmed / suspected) and
  symbol (the APRS symbol it is drawn with). TRAFFIC writes the comment.
"""
import json
import socket
import threading
import time
from pathlib import Path

HOST, PORT = "127.0.0.1", 30003
COALESCE_S = 0.5
# dump1090-fa keeps an aircraft in its own table 5 minutes after its last
# message; the meter counts that table. Gone sooner here, a sparse aircraft
# blinked in and out of TRAFFIC while the card counted it (.46, 2026-10-02:
# 4 on the card, 2 or 3 in the list, 6 SBS lines in 30 s from an overloaded
# receiver). Same window, same count; TRAFFIC dims what it has not heard lately.
EXPIRE_S = 300
RETRY_S = 5
EMERGENCY_SQUAWKS = {"7500", "7600", "7700"}
# dump1090-fa's "on the ground" is believed only at taxi speed or with no speed:
# weak messages at the edge of range said it of aircraft at 10975 ft and 332 kt.
GROUND_MAX_KT = 50
# SBS carries no emitter category: aircraft.json does. Read only while an aircraft
# heard still lacks one, at most this often; one read serves them all.
AIRCRAFT_JSON = Path("/run/dump1090-fa/aircraft.json")
CATEGORY_S = 30
# Military ICAO blocks, inclusive: readsb's isMilRange(), as old oasis carried it.
MIL_HEX_RANGES = (
    (0x010070, 0x01008F), (0x0A4000, 0x0A4FFF), (0x33FF00, 0x33FFFF), (0x350000, 0x37FFFF),
    (0x3AA000, 0x3AFFFF), (0x3B7000, 0x3BFFFF), (0x3EA000, 0x3EBFFF), (0x3F4000, 0x3FBFFF),
    (0x400000, 0x40003F), (0x43C000, 0x43CFFF), (0x444000, 0x446FFF), (0x44F000, 0x44FFFF),
    (0x457000, 0x457FFF), (0x45F400, 0x45F4FF), (0x468000, 0x4683FF), (0x473C00, 0x473C0F),
    (0x478100, 0x4781FF), (0x480000, 0x480FFF), (0x48D800, 0x48D87F), (0x497C00, 0x497CFF),
    (0x498420, 0x49842F), (0x4B7000, 0x4B7FFF), (0x4B8200, 0x4B82FF), (0x506F32, 0x506FFF),
    (0x70C070, 0x70C07F), (0x710258, 0x71028F), (0x710380, 0x71039F), (0x738A00, 0x738AFF),
    (0x7CF800, 0x7CFAFF), (0x800200, 0x8002FF), (0xADF7C8, 0xAFFFFF), (0xC20000, 0xC3FFFF),
    (0xE40000, 0xE41FFF), (0xE80600, 0xE806FF),
)
KNOWN_CATEGORIES = {"A1", "A2", "A3", "A4", "A5", "A7", "B1", "B2", "C1", "C2"}
SOURCE = "adsb"


def _num(text, kind=float):
    try:
        return kind(text) if text not in ("", None) else None
    except ValueError:
        return None


def parse(line):
    """(hex, {field: value}) from one SBS line, or None. Only what the line
    says: an SBS message carries a few fields, never the whole aircraft."""
    f = line.strip().split(",")
    if len(f) < 22 or f[0] != "MSG" or not f[4]:
        return None
    out = {}
    if f[10].strip():
        out["call"] = f[10].strip()
    for key, i, kind in (("alt_ft", 11, int), ("speed_kt", 12, float), ("course", 13, float),
                         ("lat", 14, float), ("lon", 15, float), ("vrate_fpm", 16, int)):
        v = _num(f[i], kind)
        if v is not None:
            out[key] = round(v, 5) if key in ("lat", "lon") else v
    if f[17].strip():
        out["squawk"] = f[17].strip()
    if f[19].strip():
        out["emergency_flag"] = f[19].strip() == "-1"
    if f[21].strip():
        out["on_ground"] = f[21].strip() == "-1"
    return f[4].strip().upper(), out


def on_ground(fields):
    """dump1090-fa's air/ground, unless the speed says it flies (GROUND_MAX_KT)."""
    ground, speed = fields.get("on_ground"), fields.get("speed_kt")
    if ground and speed is not None and speed > GROUND_MAX_KT:
        return False
    return ground


def hex_military(hex_id):
    try:
        n = int(hex_id.lstrip("~"), 16)
    except ValueError:
        return False
    return any(lo <= n <= hi for lo, hi in MIL_HEX_RANGES)


def military(hex_id, fields):
    """Old oasis's: "confirmed" by a military ICAO block, "suspected" when anonymous
    (no callsign, no category) and fast (over 350 kt) or high (over 40000 ft); a
    known category always wins."""
    if fields.get("category") in KNOWN_CATEGORIES:
        return None
    if hex_military(hex_id):
        return "confirmed"
    alt, speed = fields.get("alt_ft"), fields.get("speed_kt")
    if not fields.get("call") and not fields.get("category") and (
            (speed is not None and speed > 350) or (alt is not None and alt > 40000)):
        return "suspected"
    return None


def symbol(hex_id, fields):
    """The APRS symbol an aircraft is drawn with (old oasis's acSymbol)."""
    cat = fields.get("category")
    if hex_military(hex_id) or cat in ("B1", "B2"):
        return "/g"
    if cat == "A7":
        return "/X"
    if cat in ("A3", "A4", "A5"):
        return "\\^"
    return "/'"


def categories(doc):
    """{HEX: category} from aircraft.json, the ones dump1090-fa knows."""
    planes = doc.get("aircraft", []) if isinstance(doc, dict) else []
    return {str(a["hex"]).upper(): a["category"] for a in planes
            if isinstance(a, dict) and a.get("hex") and isinstance(a.get("category"), str)}


def row(hex_id, fields, heard_at):
    """TRAFFIC's row for one aircraft."""
    squawk = fields.get("squawk")
    emergency = bool(fields.get("emergency_flag")) or squawk in EMERGENCY_SQUAWKS
    return {
        "id": hex_id, "source": SOURCE, "via": SOURCE, "type": "aircraft", "hex": hex_id,
        "call": fields.get("call") or hex_id, "heard_at": round(heard_at, 1),
        "alt_ft": fields.get("alt_ft"), "speed_kt": fields.get("speed_kt"), "course": fields.get("course"),
        "lat": fields.get("lat"), "lon": fields.get("lon"), "vrate_fpm": fields.get("vrate_fpm"),
        "on_ground": on_ground(fields), "squawk": squawk, "emergency": emergency,
        "category": fields.get("category"), "military": military(hex_id, fields), "symbol": symbol(hex_id, fields),
    }


def topic(hex_id):
    return f"traffic.{SOURCE}.{hex_id.lower()}"


class Aircraft:
    """What is known of the aircraft heard: fields per ICAO address, when each
    was heard, and which changed since it was last published."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.fields, self.heard, self.sent, self.dirty = {}, {}, {}, set()

    def feed(self, line):
        got = parse(line)
        if got is None:
            return
        hex_id, fields = got
        now = self.clock()
        known = self.fields.setdefault(hex_id, {})
        changed = any(known.get(k) != v for k, v in fields.items()) or hex_id not in self.heard
        known.update(fields)
        self.heard[hex_id] = now
        if changed:
            self.dirty.add(hex_id)

    def due(self):
        """[(topic, data)] to publish now: changed aircraft past COALESCE_S
        since their last event, and aircraft gone."""
        now, out = self.clock(), []
        for hex_id in sorted(self.dirty):
            if now - self.sent.get(hex_id, 0) >= COALESCE_S:
                out.append((topic(hex_id), row(hex_id, self.fields[hex_id], self.heard[hex_id])))
                self.sent[hex_id] = now
                self.dirty.discard(hex_id)
        for hex_id in [h for h, t in self.heard.items() if now - t > EXPIRE_S]:
            out.append((topic(hex_id), {"gone": True}))
            for d in (self.fields, self.heard, self.sent):
                d.pop(hex_id, None)
            self.dirty.discard(hex_id)
        return out

    def lacking(self):
        """Whether an aircraft heard has no category yet."""
        return any("category" not in self.fields[h] for h in self.heard)

    def set_categories(self, cats):
        for hex_id, cat in cats.items():
            known = self.fields.get(hex_id)
            if known is not None and known.get("category") != cat:
                known["category"] = cat
                self.dirty.add(hex_id)

    def everything(self):
        self.dirty.update(self.heard)
        self.sent.clear()


class Source:
    """The source the host starts: a listener on port 30003 and a flusher."""

    def __init__(self, publish, start=True):
        self.publish = publish
        self.aircraft = Aircraft()
        self.lock = threading.Lock()
        self.looked = -CATEGORY_S
        if start:
            threading.Thread(target=self._listen, daemon=True, name="adsb-sbs").start()
            threading.Thread(target=self._flush, daemon=True, name="adsb-flush").start()

    def republish(self):
        with self.lock:
            self.aircraft.everything()

    def _listen(self):
        while True:
            try:
                with socket.create_connection((HOST, PORT), timeout=RETRY_S) as s:
                    s.settimeout(None)
                    for line in s.makefile("r", encoding="ascii", errors="replace"):
                        with self.lock:
                            self.aircraft.feed(line)
            except OSError:
                pass                                # dump1090-fa not running: aircraft age out
            time.sleep(RETRY_S)

    def _categories(self, now):
        """aircraft.json, read when an aircraft lacks its category, at most every CATEGORY_S."""
        if now - self.looked < CATEGORY_S:
            return
        with self.lock:
            if not self.aircraft.lacking():
                return
        self.looked = now
        try:
            cats = categories(json.loads(AIRCRAFT_JSON.read_text()))
        except (OSError, ValueError):
            return
        with self.lock:
            self.aircraft.set_categories(cats)

    def _flush(self):
        while True:
            time.sleep(COALESCE_S / 2)
            self._categories(time.monotonic())
            with self.lock:
                due = self.aircraft.due()
            for t, data in due:
                self.publish(t, data)
