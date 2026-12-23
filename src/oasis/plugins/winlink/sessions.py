"""Winlink's sessions in SYSLOG, from Pat's own event log (recent.log_path(), one
JSON object a line). Runs in oasis-detect with the link (link.py) and publishes
one logged winlink.session per session, over the air or the internet:

  {"what": "connect", "operation": "connect ax25:///N0CALL-10?freq=144920",
   "network": "AX.25", "freq": {"hz": 144920000}, "success": true}
  {"what": "exchange", "targetcall": "N0CALL-10", "start": .., "end": ..,
   "sent": [mid, ..], "received": [mid, ..], "success": true, "error": ..}

A failed connect has no exchange after it. The operation's URL is never copied:
a telnet URL carries a password."""
import json
import re
import subprocess
import threading
import time

from oasis.plugins.winlink import recent

TOPIC = "winlink.session"
RETRY_S = 60
CALL = re.compile(r"^[A-Z0-9]{1,7}(-\d{1,2})?$")
VIA = {"ax25": "AX.25", "telnet": "telnet", "ardop": "ARDOP", "varahf": "VARA HF", "varafm": "VARA FM",
       "pactor": "PACTOR"}


def scheme(operation):
    """'connect ax25+linux:///N0CALL-10' -> 'ax25'; '' when unreadable."""
    m = re.match(r"^connect\s+([a-z0-9+\-]+)://", str(operation or ""))
    return m.group(1).split("+")[0] if m else ""


def target(operation):
    """The station called, from the URL's last path part: a callsign, or None."""
    m = re.match(r"^connect\s+\S+?://[^/]*/+([^?#]*)", str(operation or ""))
    call = m.group(1).rsplit("/", 1)[-1].upper() if m else ""
    return call if CALL.match(call) else None


def _hz(e):
    f = e.get("freq")
    hz = f.get("hz") if isinstance(f, dict) else None
    return hz if isinstance(hz, int) and hz > 0 else None


def _via(kind, hz):
    """AX.25 144.920 MHz, VARA HF, telnet: names and numbers only (no words to translate)."""
    name = VIA.get(kind, kind or "?")
    return f"{name} {hz / 1e6:.3f} MHz" if hz else name


class Parser:
    """Pat's lines in, sessions out: (data, level) or None."""

    def __init__(self):
        self.last = None                # the connect before an exchange: its way and frequency

    def feed(self, line):
        try:
            e = json.loads(line)
        except ValueError:
            return None
        if not isinstance(e, dict):
            return None
        if e.get("what") == "connect":
            kind, hz = scheme(e.get("operation")), _hz(e)
            if e.get("success"):
                self.last = (kind, hz)
                return None
            self.last = None
            data = {"remote": target(e.get("operation")) or ("CMS" if kind == "telnet" else "?"),
                    "kind": kind, "radio": kind != "telnet", "hz": hz, "via": _via(kind, hz),
                    "error": str(e.get("error") or "")[:200], "syslog": "winlink.syslog.connect_failed"}
            return data, "warning"
        if e.get("what") != "exchange":
            return None
        kind, hz = self.last or ("telnet" if e.get("network") == "tcp" else "ax25" if e.get("network") == "AX.25"
                                 else "", None)
        self.last = None
        start, end = e.get("start"), e.get("end")
        data = {"remote": str(e.get("targetcall") or e.get("remote_addr") or "?")[:32], "kind": kind,
                "radio": kind != "telnet", "hz": hz, "via": _via(kind, hz),
                "seconds": int(end - start) if isinstance(start, int) and isinstance(end, int) else None,
                "sent": len(e.get("sent") or []), "received": len(e.get("received") or [])}
        if e.get("success"):
            return dict(data, syslog="winlink.syslog.session"), "info"
        return dict(data, error=str(e.get("error") or "")[:200], syslog="winlink.syslog.session_failed"), "warning"


class Sessions:
    """A thread on `tail -F` of Pat's log (it may not exist yet), started again a minute after it ends."""

    def __init__(self, publish, path=None, start=True):
        self.publish, self.parser = publish, Parser()
        self.path = path or recent.log_path()
        if start:
            threading.Thread(target=self._run, daemon=True, name="winlink-sessions").start()

    def take(self, line):
        found = self.parser.feed(line)
        if found:
            self.publish(TOPIC, *found)

    def _run(self):
        said = False
        while True:
            try:
                with subprocess.Popen(["tail", "-F", "-n", "0", str(self.path)], stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True) as p:
                    for line in p.stdout:
                        self.take(line)
            except OSError as exc:
                if not said:
                    print(f"oasis-detect: winlink sessions: {exc!r}", flush=True)
                    said = True
            time.sleep(RETRY_S)
