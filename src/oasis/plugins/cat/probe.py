"""RADIO SETUP's TEST: talk to a radio with the settings on screen, as WSJT-X's
Test CAT does. Read the frequency and mode, set the same frequency back (a set
that moves nothing), read it again. Never PTT. RTS and DTR are held low while
rigctl has the port, as oasis-cat holds them: a DigiRig keys on RTS."""
import subprocess
import time

from oasis.plugins.cat import rig as rigctl

TIMEOUT_S = 8
STARTING_S = 12                 # cat-configure, oasis-cat, then rigctld: a few seconds on a Pi


def base(rig, tty, s):
    """rigctl's arguments for one run on the port with these settings."""
    serial = s.get("serial") or "8N1"
    conf = (f"data_bits={serial[0]},stop_bits={serial[2]},"
            f"serial_parity={ {'N': 'None', 'E': 'Even', 'O': 'Odd'}[serial[1]] },"
            f"serial_handshake={'Hardware' if s.get('handshake') == 'hardware' else 'None'},dtr_state=OFF")
    if s.get("handshake") != "hardware":
        conf += ",rts_state=OFF"
    if s.get("civ"):
        conf += f",civaddr={int(s['civ'], 16)}"
    return ["rigctl", "-m", str(rig), "-r", tty, "-s", str(s.get("baud")), f"--set-conf={conf}"]


def _number(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _last_error(out):
    lines = [x for x in (out.stderr or "").splitlines() if x.strip()]
    return lines[-1].strip()[:200] if lines else f"rigctl ended {out.returncode}"


def on_port(rig, tty, s, run=subprocess.run):
    """{ok, freq_hz, mode, set_ok, error}: the radio on its port, nothing else holding it."""
    argv = base(rig, tty, s)
    try:
        first = run(argv + ["f", "m"], capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": str(exc)[:200]}
    lines = first.stdout.split()
    hz = _number(lines[0]) if lines else None
    if first.returncode != 0 or not hz:
        return {"ok": False, "error": _last_error(first)}
    result = {"ok": True, "freq_hz": hz, "mode": lines[1] if len(lines) > 1 else None, "set_ok": False}
    try:
        second = run(argv + ["F", str(hz), "f"], capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
        back = second.stdout.split()
        result["set_ok"] = second.returncode == 0 and bool(back) and abs((_number(back[-1]) or 0) - hz) <= 10
    except (OSError, subprocess.TimeoutExpired):
        pass
    return result


def through_rigctld(rig):
    """The same through a running rigctld (a rig.Rig): CAT already holds the port."""
    try:
        hz = _number(rig.ask("f").get("Frequency"))
        if not hz:
            return {"ok": False, "error": "no frequency"}
        mode = rig.ask("m").get("Mode")
    except rigctl.RigError as exc:                  # gone: rigctld not up (yet)
        return {"ok": False, "error": str(exc)[:200], "gone": exc.gone}
    try:
        rig.ask(f"F {hz}")
        set_ok = abs((_number(rig.ask("f").get("Frequency")) or 0) - hz) <= 10
    except rigctl.RigError:
        set_ok = False
    return {"ok": True, "freq_hz": hz, "mode": mode, "set_ok": set_ok}


def through_cat(rig, wait_s=STARTING_S, sleep=time.sleep, clock=time.monotonic):
    """through_rigctld, waiting while CAT starts (TEST right after CONNECT): never the port itself."""
    end = clock() + wait_s
    while True:
        result = through_rigctld(rig)
        if not result.get("gone") or clock() >= end:
            return result
        sleep(1)
