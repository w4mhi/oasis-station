"""Where the receiver daemon listens, and who may control it; nothing else.

routes.py needs only the port. daemon.py imports numpy at module scope, so
reading the port from there drags the DSP stack into Flask, and a missing
optional dependency then stops the whole server. This file must never import
a third-party package.
"""
import ipaddress

API_PORT = 8090            # never 8084 (the drift trap); the port map is docs/architecture.md
DMR_PORT = 8085            # oasis-dmr (the receiver.dmr option)
SCRIBE_PORT = 8086         # oasis-scribe (the receiver.scribe option)

# On the LAN, on purpose: the browser fetches the streams directly. Proxied
# through Flask, each open RADIO tab holds two of gunicorn's four threads.
# Same no-auth trusted-LAN posture as GrayWolf, Pat, webssh and dump1090.
BIND = "0.0.0.0"


def is_local(host):
    """True for this machine's own address (127.0.0.1, ::1, ::ffff:127.0.0.1).
    Control (every POST) is taken only from here: oasis-web proxies it; the
    browser reads the streams from the LAN (the audit, 2026-10-08)."""
    try:
        addr = ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    return (mapped or addr).is_loopback
