"""The masthead's picture of the station: CPU, CORE, services, RTC.

One snapshot, built by oasis-state's sampler every SAMPLE_S while a browser
is connected, and published as the retained system.status event: every page
(and the kiosk) reads the same answer, built once. It used to be built per
page, every 5 s, by each browser polling /api/status (which still answers, for
a one-off read).

CORE's web rows are oasis-web's unit as systemd sees it, not the request
that asked (the sampler is not inside a request).
"""
import re
import socket
import subprocess
from functools import lru_cache
from importlib import metadata

from oasis import __version__
from oasis.common import features, services as hw_services, sysinfo, units

SAMPLE_S = 5
GPSD_PATHS = ("/usr/sbin/gpsd", "/usr/local/sbin/gpsd")     # sbin: not on the operator's PATH


def _version(dist):
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None


def unit_state(unit):
    """ACTIVE / STOPPED from systemd, or None when systemd cannot be asked."""
    try:
        r = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return "ACTIVE" if r.stdout.strip() == "active" else "STOPPED"


def unit_states(names):
    """{unit: ACTIVE / STOPPED / None} in one systemctl, never a process per unit."""
    if not names:
        return {}
    try:
        r = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--", *names],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {u: None for u in names}
    # One block per unit asked, in order, a missing unit included.
    found = [line.partition("=")[2] for line in r.stdout.splitlines() if line.startswith("ActiveState=")]
    if len(found) != len(names):
        return {u: None for u in names}
    return {u: "ACTIVE" if s == "active" else "STOPPED" for u, s in zip(names, found)}


@lru_cache(maxsize=1)
def _gpsd_version():
    for path in GPSD_PATHS:
        try:
            r = subprocess.run([path, "-V"], capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.SubprocessError):
            continue
        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", r.stdout + r.stderr)
        return m.group(1) if m else None
    return None


def _gpsd(installed):
    """The gps plugin brings gpsd: its unit's state once installed."""
    if "gps" not in installed:
        return {"state": "NOT INSTALLED"}
    return {"state": unit_state("gpsd") or "STOPPED", "engine": "GPSD", "version": _gpsd_version()}


def _plugin_rows(installed):
    """CORE rows an installed plugin brings (manifest "core_rows": {row: "module:function"})."""
    out = {}
    for pid, m in features.manifests().items():
        if pid not in installed:
            continue
        for row, ref in m.get("core_rows", {}).items():
            try:
                out[row] = features.entry(ref)()
            except Exception as exc:    # a broken row must not take the card down
                out[row] = {"state": "STOPPED", "error": f"{type(exc).__name__}: {exc}"}
    return out


def core(installed):
    # Off systemd (a development machine) the web server is the one answering.
    web = unit_state(units.SERVER) or "ACTIVE"
    return {
        "flask": {"state": web, "engine": "FLASK", "version": _version("flask")},
        "wsgi": {"state": web, "engine": "GUNICORN", "version": _version("gunicorn")},
        "gpsd": _gpsd(installed),
        # APRS Position: the aprs plugin's row (GrayWolf's position log).
        "aprs": {"state": "NOT INSTALLED"},
        **_plugin_rows(installed),
    }


def services(installed):
    webssh = "NOT INSTALLED"
    if "webssh" in installed:
        webssh = unit_state(units.WEBSSH) or "STOPPED"
    return {"webssh": {"state": webssh, "port": units.WEBSSH_PORT}}


def snapshot(installed):
    """The whole picture; installed is this host's ledger (a set of ids)."""
    return {
        "version": __version__,
        "hostname": socket.gethostname(),
        "system": sysinfo.snapshot(),
        "core": core(installed),
        "services": services(installed),
        "plugins": sorted(p for p in installed if p in features.manifests()),
        # The service plugins' units, for STATION (oasis-state takes these out
        # of system.status and into hardware.services).
        "service_units": unit_states(hw_services.units_to_watch(installed)),
    }
