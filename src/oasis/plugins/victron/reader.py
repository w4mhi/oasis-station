"""The battery's one worker: listens to the Victron sensor's Instant Readout
advertisements (nothing is sent to it, no pairing) and says each reading. On
the system Python (python3-bleak, python3-pycryptodome: the OASIS venv has
neither), run by oasis-safety as its child (decision 8: safety reads its
hardware itself) and by Setup's DISCOVER and TEST.

  python3 -m oasis.plugins.victron.reader            readings, one JSON line each, forever
  python3 -m oasis.plugins.victron.reader --discover S   the Victron devices heard in S seconds
  python3 -m oasis.plugins.victron.reader --test S       the configured sensor, read once

A reading: {"volts", "temp_c", "model", "rssi", "battery": the thresholds}.
Not set up: {"setup": false}; a key that does not open it: {"error": "key"},
each said again every NAG_S. The settings are read again when they change.
The key is read from the settings file, never from the command line."""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import time

from oasis.common import paths
from oasis.plugins.victron import decode, settings

SYSTEM_PYTHON = "/usr/bin/python3"
EVERY_S = 2.0           # a reading at most this often (the sensor sends one about every 2 s)
NAG_S = 30.0


def say(doc):
    print(json.dumps(doc), flush=True)


class Settings:
    """The settings file, read again when it changes."""

    def __init__(self):
        self.mtime, self.doc = None, None

    def get(self):
        try:
            m = os.stat(settings.path()).st_mtime
        except OSError:
            m = None
        if self.doc is None or m != self.mtime:
            self.mtime, self.doc = m, settings.stored()
        return self.doc


async def listen(on_advert, seconds=None):
    from bleak import BleakScanner

    def heard(device, adv):
        data = adv.manufacturer_data.get(decode.COMPANY)
        if data is not None:
            on_advert(device.address.upper(), getattr(device, "name", None) or adv.local_name or "", adv.rssi, data)

    async with BleakScanner(detection_callback=heard):
        if seconds is None:
            while True:
                await asyncio.sleep(3600)
        await asyncio.sleep(seconds)


def stream():
    conf = Settings()
    last = {"said": 0.0, "nag": 0.0}

    def nag(doc):
        now = time.monotonic()
        if now - last["nag"] >= NAG_S:
            last["nag"] = now
            say(doc)

    def on_advert(mac, name, rssi, data):
        doc = conf.get()
        if not (doc["sensor"] and doc["secret_key"]):
            return nag({"setup": False})
        if mac != doc["sensor"]:
            return None
        now = time.monotonic()
        if now - last["said"] < EVERY_S:
            return None
        try:
            r = decode.reading(data, doc["secret_key"])
        except decode.WrongKey:
            return nag({"error": "key"})
        except ValueError:
            return None
        last["said"] = now
        say(dict(r, rssi=rssi, battery=settings.effective(doc)))
        return None

    if not (conf.get()["sensor"] and conf.get()["secret_key"]):
        say({"setup": False})
        last["nag"] = time.monotonic()
    asyncio.run(listen(on_advert))


def discover(seconds):
    found = {}

    def on_advert(mac, name, rssi, data):
        try:
            c = decode.container(data)
        except ValueError:
            return
        found[mac] = {"mac": mac, "name": name or found.get(mac, {}).get("name", ""), "rssi": rssi,
                      "model": decode.MODELS.get(c["model"], f"Victron 0x{c['model']:04X}")}

    asyncio.run(listen(on_advert, seconds))
    say({"devices": sorted(found.values(), key=lambda d: -(d["rssi"] or -999))})


def test(seconds):
    doc = settings.stored()
    if not (doc["sensor"] and doc["secret_key"]):
        return say({"result": "unconfigured"})
    out = {"result": "not_heard"}

    def on_advert(mac, name, rssi, data):
        if mac != doc["sensor"] or out["result"] == "ok":
            return
        try:
            out.update(decode.reading(data, doc["secret_key"]), result="ok", rssi=rssi)
        except decode.WrongKey:
            out["result"] = "wrong_key"
        except ValueError:
            out["result"] = "not_battery"

    asyncio.run(listen(on_advert, seconds))
    say(out)


def run_once(*args, timeout=30, python=SYSTEM_PYTHON, run=subprocess.run):
    """Setup's DISCOVER and TEST: the reader once, on the system Python; its last line, or {"error"}."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    env = {**os.environ, "PYTHONPATH": root, "OASIS_DATA_DIR": os.fspath(paths.data_dir())}
    try:
        r = run([python, "-m", "oasis.plugins.victron.reader", *args], env=env, capture_output=True, text=True,
                timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": "bluetooth", "detail": str(exc)[:200]}
    lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
    try:
        return json.loads(lines[-1]) if lines else {"error": "bluetooth", "detail": (r.stderr or "")[-200:]}
    except ValueError:
        return {"error": "bluetooth", "detail": lines[-1][:200]}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="oasis-battery-reader")
    ap.add_argument("--discover", type=float)
    ap.add_argument("--test", type=float)
    a = ap.parse_args(argv)
    try:
        if a.discover:
            discover(a.discover)
        elif a.test:
            test(a.test)
        else:
            stream()
    except ImportError as exc:                 # python3-bleak or python3-pycryptodome missing
        say({"error": "missing", "detail": str(exc)})
        return 1
    except Exception as exc:                   # BlueZ away, the adapter off: the caller sees it end
        say({"error": "bluetooth", "detail": str(exc)[:200]})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
