"""ADS-B's flow: whether dump1090-fa's stream carries anything, measured where
it is written, and the dongle it actually opened. Runs in oasis-detect
(manifest "provides"); publishes adsb.flow (activity: cleared when
oasis-detect goes, so nobody reads a dead measurement as live).

  flowing   True / False / None: samples per second over dump1090-fa's last
            full minute (stats.json "last1min"), > 0. Samples, never decoded
            messages (decision 13): a quiet sky with a working receiver reads
            one message a minute, and that is not silence. None when nobody
            can tell (dump1090-fa not running, no full minute yet).
  device    the serial dump1090-fa was started with (--device-index in its
            /proc cmdline): the check that counts, never the config file.

A stats.json that stopped changing is a hung decoder, not a quiet one: older
than STALE_S reads as not flowing (old oasis: rtl_fm and friends hang at 0 %
CPU and read "active").

The meter every surface draws (the flow contract, any service's):
  level     0..1 or None: samples per second against NOMINAL_SPS, which
            proves the radio chain is alive (old oasis's bar). None is no
            reading, drawn hatched, never as 0.
  lead      {"key", "vars"}: left of the bar, "9/13" (aircraft placed / seen).
  reading   {"key", "vars"}: right of the bar, "2913 msg/min", in the station's language.
  quality   ok / warn / hot by the noise floor: samples cannot see a front end
            drowned in noise (.46, 2026-10-02: noise -5.7 dBFS, 0 aircraft,
            every sample counted). The reading says it in words too ("noisy",
            "overloaded"): a colour, or a tooltip the kiosk never shows, is
            never the only carrier.
"""
import json
import os
import threading
import time
from pathlib import Path

RUN = Path("/run/dump1090-fa")
PROC = Path("/proc")
POLL_S = 5
STALE_S = 90
HEARTBEAT_S = 30
TOPIC = "adsb.flow"
NOMINAL_SPS = 2_400_000
TUNED_HZ = 1_090_000_000
NOISE_WARN_DBFS = -20
NOISE_HOT_DBFS = -10
READING = {"ok": "adsb.reading", "warn": "adsb.reading.warn", "hot": "adsb.reading.hot"}


def quality(noise_dbfs):
    if noise_dbfs is None:
        return None
    return "hot" if noise_dbfs > NOISE_HOT_DBFS else "warn" if noise_dbfs > NOISE_WARN_DBFS else "ok"


def meter(data):
    """level, reading and quality from a measurement (the flow contract)."""
    sps = data.get("samples_per_s")
    q = quality(data.get("noise_dbfs"))
    level = None if sps is None else min(1.0, round(sps / NOMINAL_SPS, 2))
    lead = reading = None
    if data.get("messages_per_min") is not None:
        lead = {"key": "adsb.lead", "vars": {"placed": data.get("positioned", 0), "seen": data.get("aircraft", 0)}}
        reading = {"key": READING[q or "ok"], "vars": {"msgs": round(data["messages_per_min"])}}
    return {"level": level, "lead": lead, "reading": reading, "quality": q}


def parse_stats(stats):
    """dump1090-fa's stats.json, last1min: {samples_per_s, messages_per_min,
    signal_dbfs, noise_dbfs}, or None without a usable minute. "messages" is a
    sibling of "local", not inside it (old oasis read it from local: a flat 0)."""
    if not isinstance(stats, dict) or not isinstance(stats.get("last1min"), dict):
        return None
    window = stats["last1min"]
    duration = window.get("end", 0) - window.get("start", 0)
    if duration <= 0:
        return None
    local = window.get("local") or {}
    return {
        "samples_per_s": round(local.get("samples_processed", 0) / duration),
        "messages_per_min": round(window.get("messages", 0) * 60.0 / duration, 1),
        "signal_dbfs": local.get("signal"),
        "noise_dbfs": local.get("noise"),
    }


def aircraft_counts(doc):
    """(seen, positioned) from aircraft.json."""
    planes = doc.get("aircraft", []) if isinstance(doc, dict) else []
    return len(planes), sum(1 for a in planes if "lat" in a and "lon" in a)


def opened_serial(proc=PROC):
    """The --device-index dump1090-fa runs with, or None."""
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return None
    for pid in pids:
        try:
            if (proc / pid / "comm").read_text().strip() != "dump1090-fa":
                continue
            argv = (proc / pid / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        args = [a.decode(errors="replace") for a in argv]
        for flag, value in zip(args, args[1:]):
            if flag in ("--device-index", "--device"):
                return value
        return None
    return None


def measure(run=RUN, proc=PROC, now=None):
    now = time.time() if now is None else now
    out = {"flowing": None, "device": opened_serial(proc), "tuned_hz": TUNED_HZ, "aircraft": 0, "positioned": 0,
           "samples_per_s": None, "messages_per_min": None, "signal_dbfs": None, "noise_dbfs": None,
           "level": None, "lead": None, "reading": None, "quality": None}
    stats_path = run / "stats.json"
    try:
        stale = now - stats_path.stat().st_mtime > STALE_S
        stats = parse_stats(json.loads(stats_path.read_text()))
    except (OSError, ValueError):
        return out                              # not running, or never wrote a full minute
    if stale:
        out["flowing"] = False
    elif stats is not None:
        out.update(stats)
        out["flowing"] = stats["samples_per_s"] > 0
    try:
        out["aircraft"], out["positioned"] = aircraft_counts(json.loads((run / "aircraft.json").read_text()))
    except (OSError, ValueError):
        pass
    if out["flowing"] is False and stale:
        return dict(out, level=0.0)             # hung: known to carry nothing; its old numbers are no reading
    return dict(out, **meter(out))


class Flow:
    """The provider: measure every POLL_S, publish on change and every HEARTBEAT_S."""

    def __init__(self, kinds, publish, watcher=None, measure=measure, start=True):
        self.publish, self.measure = publish, measure
        self.last, self.sent_at = None, None
        self.lock = threading.Lock()
        if start:
            threading.Thread(target=self._run, daemon=True, name="adsb-flow").start()

    def handle(self, call, args, source):
        from oasis.state.client import Refused
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        with self.lock:
            self.sent_at = None
        self.tick()

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        data = self.measure()
        with self.lock:
            if data != self.last or self.sent_at is None or now - self.sent_at >= HEARTBEAT_S:
                self.last, self.sent_at = data, now
                self.publish(TOPIC, data)

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as exc:              # a failed look is skipped, never fatal
                print(f"oasis-detect: adsb flow: {exc!r}", flush=True)
            time.sleep(POLL_S)
