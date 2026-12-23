"""The linked radio as GrayWolf's KISS TNC: one channel with no audio device and
one tcp-client KISS interface on it, dialling oasis-aprs-kiss on loopback
(decided 2026-12-20). GrayWolf applies both live.

  data/aprs/kiss.json   {channel, interface}: the ids of what OASIS created

OASIS touches only these two, found by their recorded id (the channel by its
name too: an id GrayWolf gave to something else is not ours). Messages,
beacons, the gateway and the digipeater keep the channel the operator set in
GrayWolf: nothing here points them at the radio.
"""
from oasis.common import jsonfile, paths
from oasis.plugins.aprs.graywolf_api import Client, GraywolfError

NAME = "OASIS KISS radio"
HOST = "127.0.0.1"
RETRY_MS = (1000, 15000)                    # GrayWolf redials the link: first after, at most
CHANNEL = {"name": NAME, "mode": "aprs", "input_device_id": None, "output_device_id": 0,
           "modem_type": "afsk", "bit_rate": 1200, "mark_freq": 1200, "space_freq": 2200}
TIMEOUT_S = 3.0


def _file():
    return paths.data_dir() / "aprs" / "kiss.json"


def recorded():
    doc = jsonfile.read_json(str(_file()), default={})
    doc = doc if isinstance(doc, dict) else {}
    return {k: doc[k] for k in ("channel", "interface") if isinstance(doc.get(k), int)}


def client(cls=Client):
    """GrayWolf with APRS Setup's login, or None when none is stored."""
    doc = jsonfile.read_json(str(paths.data_dir() / "aprs" / "graywolf.json"), default={})
    doc = doc if isinstance(doc, dict) else {}
    user, password = str(doc.get("username") or ""), str(doc.get("password") or "")
    return cls(user, password, timeout=TIMEOUT_S) if user and password else None


def interface(channel, port):
    return {"type": "tcp-client", "remote_host": HOST, "remote_port": port, "channel": channel, "mode": "tnc",
            "allow_tx_from_governor": True, "reconnect_init_ms": RETRY_MS[0], "reconnect_max_ms": RETRY_MS[1],
            "enabled": True}


def _list(reply, key):
    return reply if isinstance(reply, list) else (reply or {}).get(key) or []


def ensure(c, port):
    """GrayWolf holds our channel and our interface, enabled, dialling port.
    Returns the channel's id; GraywolfError when GrayWolf did not take it."""
    doc = recorded()
    channels = _list(c._call("GET", "/channels"), "channels")
    ch = next((x["id"] for x in channels if x.get("id") == doc.get("channel") and x.get("name") == NAME), None)
    if ch is None:
        ch = c._call("POST", "/channels", CHANNEL).get("id")
        if not isinstance(ch, int):
            raise GraywolfError("create channel: no id")
        doc = dict(doc, channel=ch)             # our interface, if GrayWolf still holds it, moves here
        jsonfile.write_json(str(_file()), doc)
    want = interface(ch, port)
    mine = next((x for x in _list(c._call("GET", "/kiss"), "interfaces") if x.get("id") == doc.get("interface")
                 and x.get("type") == "tcp-client"), None)
    if mine is None:
        iid = c._call("POST", "/kiss", want).get("id")
        if not isinstance(iid, int):
            raise GraywolfError("create KISS interface: no id")
        jsonfile.write_json(str(_file()), {"channel": ch, "interface": iid})
    elif any(mine.get(k) != v for k, v in want.items()):
        c._call("PUT", f"/kiss/{mine['id']}", want)
    return ch


def disable(c):
    """Our interface switched off, so GrayWolf stops dialling a link that is
    gone. True when GrayWolf took it; nothing recorded is nothing to do."""
    iid = recorded().get("interface")
    if iid is None:
        return False
    try:
        c._call("PUT", f"/kiss/{iid}/enabled", {"enabled": False})
        return True
    except GraywolfError:
        return False


def state(port, cls=Client):
    """(word, channel): ok with the channel's id, or why GrayWolf was not told:
    unconfigured (no login stored), unreachable, rejected (the login), refused."""
    c = client(cls)
    if c is None:
        return "unconfigured", None
    if not c.reachable():
        return "unreachable", None
    try:
        return "ok", ensure(c, port)
    except GraywolfError as exc:
        return ("rejected" if str(exc).startswith("login") else "refused"), None
