"""Install and remove PlutoSDR support. Run as root by the worker.

A Pluto (ADALM-Pluto, Pluto+) is a small Linux computer that answers libiio
requests. It reaches the station two ways, and either makes it present:

  - Ethernet on eth0, the station's preferred way (USB ports are for other
    devices). Nothing answers DHCP on a cable to a Pluto, so both ends take a
    link-local address (169.254.x.y) and the Pluto answers mDNS as pluto.local.
  - USB, where it is a composite device: a network adapter (the Pluto runs
    DHCP and is 192.168.2.1), a drive, a serial console. NetworkManager's own
    profiles serve the adapter; nothing here touches it.

What install does:
  - installs libiio-utils (what services read IQ and tune with), avahi-daemon
    and libnss-mdns (pluto.local), from the bundle's apt repository;
  - adds its own NetworkManager profile, oasis-eth0, and leaves the OS's
    profiles alone. The settings are the ones that held on .46 (2026-10-01):

      connection.interface-name eth0    bound to the port: the OS profile
                                        (netplan-eth0) is bound to nothing, and
                                        a binding set on it did not survive
                                        netplan regenerating it
      connection.autoconnect-priority 10    preferred over the OS profile on eth0
      ipv4.method auto                  DHCP: a LAN cable on eth0 works as before
      ipv4.link-local fallback          no DHCP answer (a Pluto): a link-local
                                        address (NetworkManager >= 1.52)
      ipv4.dhcp-timeout infinity        DHCP never gives up. With a timeout the
      ipv4.may-fail yes                 activation FAILED when it expired, the
                                        fallback address did not count, and eth0
                                        was torn down and rebuilt every 15-31 s
      ipv6.method link-local            IPv6 succeeds at once, so the connection
                                        is up while DHCP keeps trying (the cost:
                                        no global IPv6 on a LAN through eth0)

Detection does not need any of it: oasis-detect speaks the radio's network
protocol itself (plugins/pluto/detect.py). Remove deletes oasis-eth0 and keeps the
packages: libiio is inert without a radio, and avahi often serves other things.
"""
import json
import re
import shutil
from pathlib import Path

IFACE = "eth0"
PROFILE = "oasis-eth0"
SETTINGS = (
    ("connection.autoconnect", "yes"),
    ("connection.autoconnect-priority", "10"),
    ("ipv4.method", "auto"),
    ("ipv4.link-local", "fallback"),
    ("ipv4.dhcp-timeout", "infinity"),
    ("ipv4.may-fail", "yes"),
    ("ipv6.method", "link-local"),
)
# How nmcli -g prints what was set: an enum as its number, infinity as its value.
READS_AS = {"fallback": ("fallback", "4"), "infinity": ("infinity", "2147483647")}
# The first version of this plugin (2.13.x) changed the OS profile and kept its
# old values here, ipv4.link-local as a number. Install and remove both undo it.
OLD_STATE = Path("/var/lib/oasis/pluto.json")
LINK_LOCAL_NAMES = {"0": "default", "1": "auto", "2": "disabled", "3": "enabled", "4": "fallback"}


def _split(line):
    """nmcli -t fields: ':' separates, '\\:' is a colon inside a field."""
    return [f.replace("\\:", ":") for f in re.split(r"(?<!\\):", line)]


def _uuids(ctx, name):
    r = ctx.run("nmcli", "-t", "-f", "UUID,NAME", "connection", "show", check=False)
    return [u for u, n in (_split(line)[:2] for line in r.stdout.splitlines() if line) if n == name]


def _undo_first_version(ctx):
    """Put back what the first version changed on the OS profile, by names."""
    try:
        state = json.loads(OLD_STATE.read_text())
    except (OSError, ValueError):
        return
    if not state.get("created") and state.get("connection"):
        args = []
        for key, value in state.get("previous", {}).items():
            if key == "ipv4.link-local":
                value = LINK_LOCAL_NAMES.get(value, value)
            args += [key, value]
        if args:
            ctx.run("nmcli", "connection", "modify", state["connection"], *args, check=False)
    ctx.remove_file(OLD_STATE)
    ctx.step(f"undid the earlier change to {state.get('connection')}")


def _profile(ctx, iface=IFACE):
    for uuid in _uuids(ctx, PROFILE):          # a fresh one, never a second of the same name
        ctx.run("nmcli", "connection", "delete", "uuid", uuid, check=False)
    args = [x for kv in SETTINGS for x in kv]
    ctx.run("nmcli", "connection", "add", "type", "ethernet", "ifname", iface, "con-name", PROFILE, *args)
    ctx.run("nmcli", "connection", "up", PROFILE, check=False)    # no cable or no carrier: it waits
    return _verify(ctx, iface)


def _verify(ctx, iface):
    """The profile exists with these settings. A Pluto not plugged in is not a
    failure: the profile waits for a carrier."""
    if ctx.dry_run:
        return ctx.step(f"{PROFILE} on {iface}: DHCP, else link-local")
    keys = ["connection.interface-name"] + [k for k, _ in SETTINGS]
    r = ctx.run("nmcli", "-g", ",".join(keys), "connection", "show", PROFILE, check=False)
    got = dict(zip(keys, r.stdout.strip().splitlines()))
    want = dict(SETTINGS, **{"connection.interface-name": iface})
    wrong = [k for k, v in want.items() if got.get(k) not in READS_AS.get(v, (v,))]
    if wrong:
        return ctx.step(f"{PROFILE} on {iface}", ok=False, error="not as set: " + ", ".join(wrong))
    return ctx.step(f"{PROFILE} on {iface}: DHCP, else link-local")


def _avahi(ctx):
    ctx.run("systemctl", "enable", "--now", "avahi-daemon", check=False)
    return ctx.step("avahi-daemon: pluto.local resolves")


def _tools(ctx):
    have = ctx.dry_run or all(shutil.which(t) or Path("/usr/bin", t).exists()
                              for t in ("iio_info", "iio_readdev", "iio_attr"))
    return ctx.step("libiio tools", ok=have, error=None if have else "iio_info, iio_readdev or iio_attr is missing")


def install(ctx):
    if not shutil.which("nmcli") and not ctx.dry_run:
        ctx.step("NetworkManager", ok=False, error="nmcli not found; NetworkManager is required")
        raise RuntimeError("NetworkManager is required")
    ctx.apt_install()
    ctx.step("libiio-utils, avahi-daemon, libnss-mdns")
    _tools(ctx)
    _avahi(ctx)
    _undo_first_version(ctx)
    _profile(ctx)


def remove(ctx):
    for uuid in _uuids(ctx, PROFILE):
        ctx.run("nmcli", "connection", "delete", "uuid", uuid, check=False)
    _undo_first_version(ctx)
    ctx.step(f"{PROFILE} removed; libiio and avahi kept")
