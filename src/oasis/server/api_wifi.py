"""Wi-Fi, core since 2.150 (the maintainer: the first thing an operator sets):
status, scan, connect and forget, for Setup's Wi-Fi section and the masthead
picker. The fallback access point stays a feature (ap_fallback: the OASIS-AP
profile and the watcher that raises it).

Everything goes through the privileged helper oasis-netctl, run with `sudo -n`
under the grant generated from privileges.json, so no credential reaches this
layer. `connect` hands the password to the helper on stdin, never in argv.
"""
import subprocess
import socket
import sys
import threading
import time
from pathlib import Path

from flask import Blueprint, jsonify, request

from oasis.common import layout, privileges, sysinfo
from oasis.server.errors import fail

bp = Blueprint("wifi", __name__)
AP_CON = "OASIS-AP"           # the fallback's NetworkManager profile (ap_fallback writes it)
AP_IP = "10.42.0.1"
AP_SSID = "OASIS"             # the hotspot's name and password, public by design (ap_fallback's; a test holds them equal)
AP_PSK = "oasis-emcomm"
FALLBACK = "wifi_fallback"    # the capability of a feature that raises the access point

# THE SCAN FLOOR. A scan is a full-band RF sweep that briefly interrupts the
# link it measures; brcmfmac can time out mid-scan and never come back (no web,
# no SSH, power-cycle only). Inside the floor the last outcome is replayed
# (failures too, so a wedged radio is not hammered) and `cached` says so.
SCAN_FLOOR_S = 20.0
_scan_lock = threading.Lock()
_scan_last = {"at": 0.0, "outcome": None}


def _helper():
    return str(privileges.helper_path("netctl"))


def _available():
    return sys.platform == "linux" and Path(_helper()).exists()


def _reason():
    return "not-linux" if sys.platform != "linux" else "controls-not-installed"


def _netctl(*sub, stdin=None, timeout=45):
    """(ok, stdout, stderr) from `sudo -n oasis-netctl <sub>`."""
    if not _available():
        return False, "", "unavailable"
    try:
        r = subprocess.run(["sudo", "-n", _helper(), *sub], input=stdin,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "", "timeout"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, "", str(exc)
    return r.returncode == 0, r.stdout, r.stderr


def _scan_once():
    # The lock is held through the scan: a caller arriving meanwhile waits and
    # gets its result as cached, never a second scan.
    with _scan_lock:
        if _scan_last["outcome"] is not None and time.monotonic() - _scan_last["at"] < SCAN_FLOOR_S:
            return (*_scan_last["outcome"], True)
        outcome = _netctl("scan")
        _scan_last["at"], _scan_last["outcome"] = time.monotonic(), outcome
    return (*outcome, False)


def split_terse(line):
    """Split an `nmcli -t` line on unescaped ':' and undo its escaping."""
    parts, buf, esc = [], "", False
    for ch in line:
        if esc:
            buf += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    return parts


wireless_quality_pct = sysinfo.wireless_quality_pct      # the masthead samples it


def _current_ssid():
    """The live SSID via iwgetid (no sudo). NetworkManager profile names can be
    netplan-wlan-<SSID>, so the profile name is only the fallback."""
    for tool in ("/usr/sbin/iwgetid", "/sbin/iwgetid"):
        try:
            r = subprocess.run([tool, "-r"], capture_output=True, text=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return None


def _address(device):
    """The device's IPv4 address (no sudo), or None."""
    if not device:
        return None
    try:
        r = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", device], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    for word in r.stdout.split():
        if "/" in word and word[0].isdigit():
            return word.split("/")[0]
    return None


def _no_privilege(err):
    low = (err or "").lower()
    return "password" in low or "not allowed" in low or "a terminal is required" in low


def parse_status(out):
    """(mode, ssid or profile, device): ap, client or none."""
    mode, ssid, device = "none", None, None
    for line in out.splitlines():
        cols = split_terse(line)
        if len(cols) < 2:
            continue
        if cols[0] == AP_CON:
            return "ap", AP_CON, cols[2] if len(cols) > 2 else None
        if "wireless" in cols[1]:
            mode, ssid, device = "client", cols[0], cols[2] if len(cols) > 2 else None
    return mode, ssid, device


def parse_scan(out):
    seen, nets = set(), []
    for line in out.splitlines():
        cols = split_terse(line)
        if len(cols) < 4:
            continue
        in_use, ssid, signal, security = cols[:4]
        if not ssid or ssid in seen:
            continue
        seen.add(ssid)
        try:
            sig = int(signal)
        except ValueError:
            sig = 0
        nets.append({"ssid": ssid, "signal": sig, "secure": bool(security and security != "--"),
                     "in_use": in_use.strip() in ("*", "yes")})
    nets.sort(key=lambda n: n["signal"], reverse=True)
    return nets


def _hotspot():
    """What Setup's OFFLINE ACCESS says: the hotspot's name and password, and this host's name (its .local address)."""
    return {"ap_ssid": AP_SSID, "ap_password": AP_PSK, "hostname": socket.gethostname()}


@bp.get("/api/wifi/status")
def status():
    fallback = FALLBACK in layout.capabilities()
    if not _available():
        return jsonify({"ok": True, "supported": False, "mode": None, "ssid": None, "address": None,
                        "ap_ip": None, "signal": None, "fallback": fallback, "reason": _reason(), **_hotspot()})
    ok, out, _ = _netctl("status")
    mode, ssid, device = parse_status(out) if ok else ("none", None, None)
    if mode == "client":
        ssid = _current_ssid() or ssid
    return jsonify({"ok": True, "supported": True, "mode": mode, "ssid": ssid, "ap_ip": AP_IP,
                    "address": AP_IP if mode == "ap" else _address(device), "fallback": fallback,
                    "signal": sysinfo.wifi_signal() if mode == "client" else None, "reason": None, **_hotspot()})


@bp.get("/api/wifi/scan")
def scan():
    """`scanned` says whether the radio actually looked, so an empty list on a
    host without the grant is never read as "no networks in range"."""
    reason = detail = None
    nets, cached = None, False
    if not _available():
        reason = _reason()
    else:
        ok, out, err, cached = _scan_once()
        if ok:
            nets = parse_scan(out)
        else:
            reason = "no-privilege" if _no_privilege(err) else "scan-failed"
            detail = (err or "").strip()[:200] or None
    return jsonify({"ok": True, "supported": _available(), "scanned": nets is not None,
                    "cached": cached, "networks": nets or [], "reason": reason, "detail": detail})


@bp.post("/api/wifi/connect")
def connect():
    """Join a WPA2 network. One radio: joining drops the OASIS AP."""
    if not _available():
        return fail(503, "wifi.unavailable")
    data = request.get_json(silent=True) or {}
    ssid = (data.get("ssid") or "").strip()
    psk = data.get("password") or ""
    if not ssid:
        return fail(400, "wifi.ssid_required")
    if not 8 <= len(psk) <= 63:
        return fail(400, "wifi.password_length")
    # The trailing newline lets the helper's `read` see a complete line.
    ok, out, err = _netctl("connect", ssid, stdin=psk + "\n", timeout=60)
    if not ok:
        detail = (err or out or "").strip()[:300]
        return fail(503 if _no_privilege(err or out) else 502, "wifi.connect_failed", detail=detail)
    return jsonify({"ok": True, "ssid": ssid})


@bp.post("/api/wifi/forget")
def forget():
    """Forget the current network; the fallback, if installed, raises the OASIS AP."""
    if not _available():
        return fail(503, "wifi.unavailable")
    ok, out, err = _netctl("forget", timeout=30)
    if not ok:
        detail = (err or out or "").strip()[:300]
        return fail(503 if _no_privilege(err or out) else 502, "wifi.forget_failed", detail=detail)
    return jsonify({"ok": True})
