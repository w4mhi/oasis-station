"""Install and remove the AX.25 radio chain (decided 2026-10-07: its own
plugin, shared by what talks AX.25 over a radio: Winlink now, the RMS gateway
next). Run as root by the worker.

The chain for a DRAWS port (old oasis's, proven on .46 in 2026-08), each part
a unit the reconciler starts with the service it feeds (hardware.json's
"chain"), never by itself:

  oasis-tnc-draws         direwolf for both DRAWS ports (tnc.py writes its config)
  oasis-kissbridge@<ch>   direwolf's KISS port for a channel (8001 + ch) as a pty
  oasis-kissattach@<ch>   kissattach on that pty: the kernel AX.25 port drw<ch>

for the DRA-Pi's one port (the same three, the board's own):

  oasis-tnc-drapi         direwolf on the DRA-Pi (tnc.py dra-pi; DCD lights its carrier LED)
  oasis-drapi-bridge      its KISS port (8011) as a pty
  oasis-drapi-attach      kissattach on that pty: the kernel AX.25 port dra0

and for a Bluetooth TNC (a TH-D75, a Mobilinkd):

  oasis-btkiss            the radio's RFCOMM Serial Port as a pty (btkiss.py, the operator)
  oasis-btkiss-attach     kissattach on that pty: the kernel AX.25 port btk

and for a KISS radio on a USB serial cable (an RT-950 Pro running Ferrite):

  oasis-serkiss           the cable's port as a pty (serkiss.py, the operator)
  oasis-serkiss-attach    kissattach on that pty: the kernel AX.25 port ser

axports is ax25-configure's (a root helper, before each start). The kernel's
KISS line discipline appends a checksum whose flag rides in the channel nibble
unless told not to (direwolf: "Invalid transmit channel 8"): the modprobe file
pins it off where the module loads, and kissparms -c 1 again for each port, as
the module may already be loaded. No unit has Restart= (decision 15).
"""
import pwd

from oasis.common import paths, privileges
from oasis.plugins.ax25 import guard

HEADER = "# Written by the OASIS ax25 plugin (plugins/ax25/install.py); remove the plugin to remove it.\n"
SYSTEM_PYTHON = "/usr/bin/python3"
RUN_DIR = "/run/oasis-ax25"
KISS_BASE = 8001
MODPROBE = "/etc/modprobe.d/oasis-ax25.conf"
HELPER = "ax25-configure"
UNITS = {
    "oasis-tnc-draws.service": "tnc",
    "oasis-tnc-drapi.service": "drapi_tnc",
    "oasis-drapi-bridge.service": "drapi_bridge",
    "oasis-drapi-attach.service": "drapi_attach",
    "oasis-kissbridge@.service": "bridge",
    "oasis-kissattach@.service": "attach",
    "oasis-btkiss.service": "btkiss",
    "oasis-btkiss-attach.service": "btattach",
    "oasis-serkiss.service": "serkiss",
    "oasis-serkiss-attach.service": "serattach",
}
BT_RUN_DIR = "/run/oasis-btkiss"
BT_PORT = "btk"
SER_RUN_DIR = "/run/oasis-serkiss"
SER_PORT = "ser"
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive"}


DRAPI_KISS = 8011
DRAPI_PORT = "dra0"


def tnc_unit(user, home, root, kind="draws-audio"):
    conf = f"{home}/.config/direwolf/" + ("oasis-drapi.conf" if kind == "dra-pi" else "oasis-draws.conf")
    what = "DRA-Pi TNC (direwolf)" if kind == "dra-pi" else "DRAWS TNC (direwolf, both ports)"
    return HEADER + f"""[Unit]
Description=OASIS {what}
After=sound.target {guard.UNIT}
# Its KISS ports open only behind the guard (guard.py): no guard, no direwolf.
Requires={guard.UNIT}

[Service]
Type=simple
User={user}
Environment=HOME={home}
Environment=PYTHONPATH={root}/src
WorkingDirectory={root}
ExecStartPre={SYSTEM_PYTHON} -m oasis.plugins.ax25.tnc {kind}
ExecStart=/usr/bin/direwolf -t 0 -c {conf}
# Free the lines it exported (PTT, the carrier LED), or the next start cannot drive them.
ExecStopPost=/bin/sh -c 'for g in $(sed -nE "s/^(PTT|DCD) GPIO //p" {conf}); do echo $g > /sys/class/gpio/unexport 2>/dev/null || true; done'
"""


def drapi_bridge_unit():
    return HEADER + f"""[Unit]
Description=OASIS KISS bridge, DRA-Pi (direwolf's KISS port as a pty)
After=oasis-tnc-drapi.service
BindsTo=oasis-tnc-drapi.service

[Service]
Type=simple
RuntimeDirectory=oasis-ax25
RuntimeDirectoryPreserve=yes
ExecStartPre=/bin/rm -f {RUN_DIR}/kiss-drapi
ExecStartPre=/bin/bash -c 'for i in $(seq 1 40); do (exec 3<>/dev/tcp/127.0.0.1/{DRAPI_KISS}) 2>/dev/null && exit 0; sleep 0.25; done; echo "no KISS port {DRAPI_KISS}" >&2; exit 1'
ExecStart=/usr/bin/socat TCP:127.0.0.1:{DRAPI_KISS} PTY,link={RUN_DIR}/kiss-drapi,rawer,echo=0
ExecStopPost=/bin/rm -f {RUN_DIR}/kiss-drapi
SuccessExitStatus=143
"""


def drapi_attach_unit():
    return HEADER + f"""[Unit]
Description=OASIS AX.25 port {DRAPI_PORT} (kissattach on the DRA-Pi's KISS bridge)
After=oasis-drapi-bridge.service
BindsTo=oasis-drapi-bridge.service

[Service]
Type=exec
ExecStartPre=/bin/sh -c 'for i in $(seq 1 40); do [ -e {RUN_DIR}/kiss-drapi ] && exit 0; sleep 0.25; done; echo "no pty {RUN_DIR}/kiss-drapi" >&2; exit 1'
ExecStart=/usr/sbin/kissattach {RUN_DIR}/kiss-drapi {DRAPI_PORT}
ExecStartPost=-/usr/sbin/kissparms -c 1 -p {DRAPI_PORT}
"""


def bridge_unit():
    return HEADER + f"""[Unit]
Description=OASIS KISS bridge, channel %i (direwolf's KISS port as a pty)
After=oasis-tnc-draws.service
BindsTo=oasis-tnc-draws.service

[Service]
Type=simple
RuntimeDirectory=oasis-ax25
RuntimeDirectoryPreserve=yes
# The last run's link would point kissattach at a dead pty ("tcgetattr"): gone first.
ExecStartPre=/bin/rm -f {RUN_DIR}/kiss-ch%i
# direwolf takes a moment to open its KISS port: wait for it, at most 10 s.
ExecStartPre=/bin/bash -c 'for i in $(seq 1 40); do (exec 3<>/dev/tcp/127.0.0.1/$(({KISS_BASE} + %i))) 2>/dev/null && exit 0; sleep 0.25; done; echo "no KISS port $(({KISS_BASE} + %i))" >&2; exit 1'
ExecStart=/bin/sh -c 'exec /usr/bin/socat TCP:127.0.0.1:$(({KISS_BASE} + %i)) PTY,link={RUN_DIR}/kiss-ch%i,rawer,echo=0'
ExecStopPost=/bin/rm -f {RUN_DIR}/kiss-ch%i
# socat ends 143 on SIGTERM: a stop, not a failure.
SuccessExitStatus=143
"""


def attach_unit():
    # Type=exec: kissattach stays in the foreground here (measured on .46 by old oasis).
    return HEADER + f"""[Unit]
Description=OASIS AX.25 port drw%i (kissattach on the KISS bridge)
After=oasis-kissbridge@%i.service
BindsTo=oasis-kissbridge@%i.service

[Service]
Type=exec
ExecStartPre=/bin/sh -c 'for i in $(seq 1 40); do [ -e {RUN_DIR}/kiss-ch%i ] && exit 0; sleep 0.25; done; echo "no pty {RUN_DIR}/kiss-ch%i" >&2; exit 1'
ExecStart=/usr/sbin/kissattach {RUN_DIR}/kiss-ch%i drw%i
ExecStartPost=-/usr/sbin/kissparms -c 1 -p drw%i
"""


def btkiss_unit(user, home, root):
    return HEADER + f"""[Unit]
Description=OASIS Bluetooth TNC link (RFCOMM as a pty)
After=bluetooth.target

[Service]
Type=simple
User={user}
Environment=HOME={home}
Environment=PYTHONPATH={root}/src
WorkingDirectory={root}
RuntimeDirectory=oasis-btkiss
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.ax25.btkiss
"""


def btattach_unit():
    return HEADER + f"""[Unit]
Description=OASIS AX.25 port {BT_PORT} (kissattach on the Bluetooth TNC link)
After=oasis-btkiss.service
BindsTo=oasis-btkiss.service

[Service]
Type=exec
# The link is published once the radio answered: wait for it, at most 30 s.
ExecStartPre=/bin/sh -c 'for i in $(seq 1 120); do [ -e {BT_RUN_DIR}/kiss ] && exit 0; sleep 0.25; done; echo "no link {BT_RUN_DIR}/kiss" >&2; exit 1'
ExecStart=/usr/sbin/kissattach {BT_RUN_DIR}/kiss {BT_PORT}
ExecStartPost=-/usr/sbin/kissparms -c 1 -p {BT_PORT}
"""


def serkiss_unit(user, home, root):
    return HEADER + f"""[Unit]
Description=OASIS serial KISS radio link (its USB cable as a pty)

[Service]
Type=simple
User={user}
Environment=HOME={home}
Environment=PYTHONPATH={root}/src
WorkingDirectory={root}
RuntimeDirectory=oasis-serkiss
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.ax25.serkiss
"""


def serattach_unit():
    return HEADER + f"""[Unit]
Description=OASIS AX.25 port {SER_PORT} (kissattach on the serial KISS radio link)
After=oasis-serkiss.service
BindsTo=oasis-serkiss.service

[Service]
Type=exec
ExecStartPre=/bin/sh -c 'for i in $(seq 1 40); do [ -e {SER_RUN_DIR}/kiss ] && exit 0; sleep 0.25; done; echo "no link {SER_RUN_DIR}/kiss" >&2; exit 1'
ExecStart=/usr/sbin/kissattach {SER_RUN_DIR}/kiss {SER_PORT}
ExecStartPost=-/usr/sbin/kissparms -c 1 -p {SER_PORT}
"""


MODPROBE_TEXT = HEADER + """# The kernel's KISS line discipline (mkiss) appends a checksum whose flag rides in
# the KISS command byte's channel nibble; direwolf then reads channel 8 and drops
# the frame. 1: none.
options mkiss crc_force=1
"""


def _user(ctx):
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    try:
        return user, pwd.getpwnam(user).pw_dir
    except KeyError:
        return user, f"/home/{user}"


def install(ctx):
    ctx.apt_install()                                       # the manifest's: ax25-tools, socat, direwolf, nftables
    ctx.step("ax25-tools (kissattach), socat, direwolf and nftables")
    refresh(ctx)
    ctx.run("systemctl", "disable", "--now", "direwolf.service", check=False)    # Debian's own: never on the card beside ours
    _verify(ctx)


def refresh(ctx):
    """The root-owned files, as this version writes them."""
    user, home = _user(ctx)
    root = paths.install_root()
    texts = {"tnc": tnc_unit(user, home, root), "bridge": bridge_unit(), "attach": attach_unit(),
             "drapi_tnc": tnc_unit(user, home, root, "dra-pi"), "drapi_bridge": drapi_bridge_unit(),
             "drapi_attach": drapi_attach_unit(),
             "btkiss": btkiss_unit(user, home, root), "btattach": btattach_unit(),
             "serkiss": serkiss_unit(user, home, root), "serattach": serattach_unit()}
    for name, which in UNITS.items():
        ctx.write_root_file(f"/etc/systemd/system/{name}", texts[which])
    ctx.write_root_file(MODPROBE, MODPROBE_TEXT)
    ctx.write_root_file(guard.NFT, guard.ruleset(guard.kiss_ports()))
    ctx.write_root_file(f"/etc/systemd/system/{guard.UNIT}", guard.unit_text())
    ctx.run("systemctl", "daemon-reload")
    ctx.install_helper(HELPER)
    return ctx.step("the radio chain's units, the KISS checksum pinned off, the KISS ports closed to the LAN, "
                    "ax25-configure")


def _verify(ctx):
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    for pkg in ("ax25-tools", "socat", "direwolf", "nftables"):
        if ctx.run("dpkg", "-s", pkg, check=False).returncode != 0:
            ctx.step("verify", ok=False, error=f"{pkg} is not installed")
            raise RuntimeError(f"{pkg} missing")
    return ctx.step("verify: the AX.25 chain is installed")


def remove(ctx):
    for unit in ("oasis-kissattach@0", "oasis-kissattach@1", "oasis-kissbridge@0", "oasis-kissbridge@1", "oasis-tnc-draws",
                 "oasis-drapi-attach", "oasis-drapi-bridge", "oasis-tnc-drapi",
                 "oasis-btkiss-attach", "oasis-btkiss", "oasis-serkiss-attach", "oasis-serkiss"):
        ctx.run("systemctl", "stop", f"{unit}.service", check=False)
    ctx.run("systemctl", "stop", guard.UNIT, check=False)                 # deletes the table
    for name in (*UNITS, guard.UNIT):
        ctx.remove_file(f"/etc/systemd/system/{name}")
    for path in (guard.NFT, MODPROBE, str(privileges.helper_path(HELPER))):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("AX.25 removed: the chain stopped; the packages and /etc/ax25/axports are kept")
