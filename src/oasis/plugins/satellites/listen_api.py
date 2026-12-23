"""Where the listening daemon (oasis-satellites) answers, who may control it,
and which downlinks it can demodulate. Stdlib only: oasis-web's routes import
it, and the daemon's numpy must never reach Flask.
"""
import ipaddress
import re

PORT = 8092
BIND = "0.0.0.0"            # the browser reads /status and /audio from the LAN, as RADIO's :8090
TRIM_MAX_HZ = 20_000

# A downlink's mode, as SatNOGS writes it, to the engine's (radio/chain.py).
_FM = ("FM", "NFM", "FMN", "AFSK", "FSK", "GFSK", "GMSK", "MSK", "SSTV", "APT", "APRS", "DUV")


def _toks(downlink_mode):
    return [t for t in re.split(r"[^A-Z0-9]+", (downlink_mode or "").upper()) if t]


def records_iq(downlink_mode):
    """Meteor's LRPT: decoded only from the IQ recorded (SatDump, after the pass)."""
    return any(t.startswith("LRPT") for t in _toks(downlink_mode))


def mode_for(downlink_mode):
    """The engine's mode for a downlink (NFM, USB, LSB, CW; WFM for LRPT, its
    240 kHz IF being what is recorded), or None when it cannot be heard."""
    toks = _toks(downlink_mode)
    if records_iq(downlink_mode):
        return "WFM"
    for t in toks:
        if t.startswith("CW"):
            return "CW"
        if t.startswith("LSB"):
            return "LSB"
        if t.startswith(("USB", "SSB", "DSB")):
            return "USB"
    return "NFM" if any(t.startswith(_FM) for t in toks) else None


DECODERS = ("packets", "sstv")            # the ones with LIVE: decoded while heard
LRPT_OPTION = "satellites.lrpt"
IQ_FORMAT, IQ_RATE = "cs8", 240_000


def decoders(downlink_mode):
    """What can be decoded from a downlink: packets (1200-baud AFSK, APRS, by
    direwolf), SSTV pictures, and Meteor's LRPT (from the IQ, after the pass)."""
    toks = _toks(downlink_mode)
    if records_iq(downlink_mode):
        return ["lrpt"]
    out = []
    if any(t.startswith(("AFSK", "APRS")) for t in toks):
        out.append("packets")
    if any(t.startswith("SSTV") for t in toks):
        out.append("sstv")
    return out


def decodes(downlink_mode):
    """True for a downlink of 1200-baud packet (AFSK, APRS)."""
    return "packets" in decoders(downlink_mode)


def is_local(host):
    """True for this machine's own address: control (every POST) is taken only
    from here, through oasis-web, never from a browser."""
    try:
        addr = ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    return (mapped or addr).is_loopback
