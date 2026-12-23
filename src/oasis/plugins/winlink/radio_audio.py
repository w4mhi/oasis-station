"""Winlink's audio, live, in oasis-detect (through the winlink provider, link.py):

  winlink.rx      Direwolf's level per channel, from its journal as it decodes (no polling)
  winlink.meter   a call: keep the dBFS meter running (the WINLINK card sends it while shown)
  winlink.audio   the meter's readings, every METER_S while kept alive
  winlink.test_transmit   a call: one test frame, on a human's press (the card arms, then sends)
"""
import json
import re
import subprocess
import threading
import time

from oasis.common import db, hardware
from oasis.plugins.winlink import audio

RX, METER, TEST = "winlink.rx", "winlink.audio", "winlink.test_transmit"
METER_S = 2
KEEPALIVE_S = 10
TEST_EVERY_S = 10
RETRY_S = 60
CALL = re.compile(r"^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$")


def _target():
    conn = db.connect_readonly()
    try:
        return audio.target(conn), str(db.station_settings(conn).get("callsign") or "").strip().upper()
    finally:
        conn.close()


def _active(unit):
    try:
        r = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() == "active"


def tnc_units():
    found = (k.get("audio") for k in hardware.kinds().values())        # as declared: a CAT radio's in every slot
    return sorted({u for a in found if a for u in hardware.every_slot([a["tnc_unit"]])})


class RadioAudio:
    def __init__(self, publish, start=True, clock=time.monotonic, target=_target, active=_active,
                 capture=audio.capture, send=audio.send_test):
        self.publish, self.clock = publish, clock
        self.target, self.active, self.capture, self.send = target, active, capture, send
        self.lock = threading.Lock()
        self.rx = {}                    # channel -> its last reading
        self.kept_until = 0.0
        self.metering = False
        self.sent_at = None
        self.pairing = audio.Pairing()
        if start:
            threading.Thread(target=self._follow, daemon=True, name="winlink-rx").start()

    # -- Direwolf's level --------------------------------------------------------------

    def take(self, record):
        reading = self.pairing.feed(record)
        if reading:
            with self.lock:
                self.rx[str(reading.pop("channel"))] = reading
                data = {"channels": dict(self.rx)}
            self.publish(RX, data)

    def republish(self):
        with self.lock:
            data = {"channels": dict(self.rx)}
        self.publish(RX, data)

    def _follow(self):
        units = tnc_units()
        argv = ["journalctl", "-f", "-o", "json", "--since", "-60min", *[a for u in units for a in ("-u", u)]]
        said = False
        while units:
            try:
                with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as p:
                    for line in p.stdout:
                        try:
                            self.take(json.loads(line))
                        except ValueError:
                            continue
            except OSError as exc:
                if not said:
                    print(f"oasis-detect: winlink rx: {exc!r}", flush=True)
                    said = True
            time.sleep(RETRY_S)

    # -- the dBFS meter ----------------------------------------------------------------

    def keepalive(self):
        with self.lock:
            self.kept_until = self.clock() + KEEPALIVE_S
            start = not self.metering
            self.metering = True
        if start:
            threading.Thread(target=self._meter, daemon=True, name="winlink-meter").start()
        return {"meter": True}

    def meter_once(self):
        t, _call = self.target()
        if not t or "pcm" not in t:
            return {"channels": None, "error": "no_modem"}
        try:
            return {"channels": self.capture(t), "channel": t["channel"], "error": None}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"channels": None, "channel": t["channel"], "error": str(exc)[:200]}

    def _meter(self):
        try:
            while self.clock() < self.kept_until:
                self.publish(METER, dict(self.meter_once(), at=time.time()))
                time.sleep(METER_S)
        finally:
            with self.lock:
                self.metering = False
            self.publish(METER, {"channels": None, "idle": True})

    # -- the test frame ----------------------------------------------------------------

    def test_transmit(self, by=None):
        """One frame, refused before any socket when it cannot or may not go."""
        from oasis.state.client import Refused
        t, call = self.target()
        if not CALL.match(call):
            raise Refused("winlink.bad_callsign")
        if not t or "tnc_unit" not in t:
            raise Refused("winlink.no_modem")
        if not self.active(t["tnc_unit"]):
            raise Refused("winlink.tnc_down")
        with self.lock:                 # the slot is taken first: two presses at once send one frame
            now = self.clock()
            if self.sent_at is not None and now - self.sent_at < TEST_EVERY_S:
                raise Refused("winlink.too_soon", s=int(TEST_EVERY_S - (now - self.sent_at)) + 1)
            self.sent_at = now
        self.send(t["channel"], call, t.get("kiss", audio.KISS_BASE))
        data = {"channel": t["channel"], "port": t["port"], "ptt": t["ptt"], "callsign": call,
                "syslog": "winlink.syslog.test_transmit"}
        if by:
            data.update(by=str(by)[:60], syslog="winlink.syslog.test_transmit_by")
        self.publish(TEST, data, "info")
        return {"sent": True, "channel": t["channel"]}
