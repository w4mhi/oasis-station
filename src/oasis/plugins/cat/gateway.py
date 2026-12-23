"""The RMS gateway beside Pat on one CAT radio (the maintainer, 2026-10-17:
return + guard). The radio rests on the gateway's frequency; Pat retunes it
for a session through rigctld; afterwards oasis-cat puts it back.

  - When the gateway starts listening on the radio (ax25d's socket on its
    callsign), the radio is tuned to the gateway's frequency.
  - IDLE_S after the last AX.25 session on the station ends (Pat's or the
    gateway's), the radio goes back there.
  - While the gateway has a session, a frequency set from rigctld is refused
    (the sharer answers NG): Pat, or RADIO's dial, would cut someone off.

The facts are the kernel's (/proc/net/ax25): the gateway's own callsign is
its local address, so its sessions are told from Pat's by that alone.
Stdlib only, on the system Python."""
import json
from pathlib import Path

from oasis.common import db, features, paths

PROC = "/proc/net/ax25"
IDLE_S = 10
CONNECTED = {1, 2, 3, 4}            # awaiting connection, awaiting release, connected, recovery
REST_EVERY_S = 30                   # the gateway's settings, read again this often


def sessions(text):
    """[(local, remote, state)] from /proc/net/ax25; a listening socket's remote is "*"."""
    out = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or not parts[4].isdigit():
            continue
        out.append((parts[2].upper().rstrip("*"), parts[3].split(",")[0].upper(), int(parts[4])))
    return out


class Gateway:
    """One radio's rest and guard; step() is fed the kernel's sessions."""

    def __init__(self):
        self.listening = self.busy = False
        self.after_session, self.idle_since = False, None

    def reset(self):
        self.__init__()

    def step(self, now, text, rest, freq_hz):
        """The frequency to tune to now (Hz), or None. rest: (hz, callsign) or None."""
        if not rest:
            self.reset()
            return None
        hz, call = rest
        rows = sessions(text)
        listening = any(local == call and remote == "*" for local, remote, _ in rows)
        live = [(local, remote) for local, remote, state in rows if remote != "*" and state in CONNECTED]
        self.busy = any(local == call for local, _ in live)
        tune = None
        if listening and not self.listening:
            tune = hz                               # the gateway just came up on this radio
        if live:
            self.after_session, self.idle_since = True, None
        elif self.after_session:
            if self.idle_since is None:
                self.idle_since = now
            elif now - self.idle_since >= IDLE_S:
                tune, self.after_session, self.idle_since = hz, False, None
        self.listening = listening
        if not listening or (freq_hz is not None and abs(freq_hz - hz) < 1):
            return None
        return tune


def resting(device):
    """(hz, callsign) of a service on this radio that declares where the radio
    rests (manifest "ax25_frequency", with its "ax25_callsign": the RMS
    gateway's), or None."""
    if not device or not paths.state_db_path().exists():
        return None
    conn = db.connect_readonly()
    try:
        fed = [s for (s,) in conn.execute("SELECT service FROM assignment_service WHERE device_id = ?", (device,))]
    finally:
        conn.close()
    for svc in fed:
        spec = features.service_providers().get(svc) or {}
        where, call_spec = spec.get("ax25_frequency"), spec.get("ax25_callsign")
        if not where or not call_spec:
            continue
        mhz, call = _value(where), _value(call_spec)
        if isinstance(mhz, (int, float)) and not isinstance(mhz, bool) and isinstance(call, str) and call.strip():
            return round(mhz * 1e6), call.strip().upper()
    return None


def _value(spec):
    try:
        doc = json.loads((Path(paths.data_dir()) / spec["file"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc.get(spec["key"]) if isinstance(doc, dict) else None


def read_proc(path=PROC):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
