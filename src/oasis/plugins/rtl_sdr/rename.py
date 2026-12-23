"""RENAME in STATION: an RTL-SDR's EEPROM serial, written by this plugin's root
helper (rtl-sdr-rename), the dongle chosen by its USB socket. A dongle that is
a device here has its connections, settings and label carried to the new serial
at its first sighting after the replug (common/devices.py); two on one serial
are no device (unusable until one is renamed): nothing to carry.
Stdlib only (this runs in the web server)."""
import json
import os
import re
import subprocess

from oasis.common import hardware, privileges

HELPER = "rtl-sdr-rename"
USB = "/sys/bus/usb/devices"
PORT = re.compile(r"[0-9]+-[0-9]+(\.[0-9]+)*")
SERIAL = re.compile(r"[A-Za-z0-9]{1,16}")
# The helper's answers, each its error's key (written out: the texts test reads them here).
ERRORS = {"bad_args": "error.rtl_sdr.rename.bad_serial", "not_rtl": "error.rtl_sdr.rename.not_rtl", "same": "error.rtl_sdr.rename.same",
          "taken": "error.rtl_sdr.rename.taken", "busy": "error.rtl_sdr.rename.busy", "failed": "error.rtl_sdr.rename.failed",
          "not_verified": "error.rtl_sdr.rename.not_verified", "no_tool": "error.rtl_sdr.rename.no_tool",
          "not_found": "error.rtl_sdr.rename.not_found"}


def _read(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def rtl_ports(root=USB):
    """[{port, serial, twins}] of the RTL-SDRs on the bus, by socket; twins: how
    many others answer with the same serial."""
    ids = {tuple(p) for p in hardware.kinds()["rtl-sdr"]["detect"]["usb"]}
    out = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if PORT.fullmatch(name) and (_read(f"{root}/{name}/idVendor"), _read(f"{root}/{name}/idProduct")) in ids:
            out.append({"port": name, "serial": _read(f"{root}/{name}/serial") or ""})
    for d in out:
        d["twins"] = sum(1 for o in out if o is not d and o["serial"] == d["serial"])
    return out


def run_helper(port, serial, run=None):
    """(ok, {"old", "new"} or the error's code, its key without "error.") from the helper, through sudo."""
    run = run or subprocess.run
    try:
        r = run(["sudo", "-n", str(privileges.helper_path(HELPER)), port, serial],
                capture_output=True, text=True, timeout=60)
        out = json.loads(r.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError, privileges.NotAllowed):
        return False, ERRORS["failed"].removeprefix("error.")
    if out.get("ok"):
        return True, {"old": out.get("old"), "new": out.get("new")}
    return False, ERRORS.get(out.get("error"), ERRORS["failed"]).removeprefix("error.")
