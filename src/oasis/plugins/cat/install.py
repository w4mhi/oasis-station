"""Install and remove CAT support. Run as root by the worker.

  - Hamlib's tools (4.7.2 from trixie-backports: trixie's 4.6.2 cannot talk to
    a TM-V71), and a udev name for each port of a CAT radio that is a
    tty of its own (hardware.json usb_interface).
  - oasis-cat@<slot> and oasis-rigctld@<slot>, one pair per radio, left to
    the reconciler: they run while a radio is connected to CAT in STATION,
    with no Restart= of their own.
  - cat-configure, run by the reconciler before each start with the radio.
"""
import pwd

from oasis.common import features, hardware, paths, privileges

from oasis.plugins.cat import daemon, names, rig, tnc

UDEV_RULE = "/etc/udev/rules.d/99-oasis-cat.rules"       # after 60-serial.rules, which sets ID_SERIAL_SHORT
HEADER = "# Written by the OASIS cat plugin (plugins/cat/install.py); remove the plugin to remove it.\n"
ALSA_CONF = "/etc/alsa/conf.d/99-oasis-cat-shared.conf"
# One oasis-cat and one rigctld per radio, numbered by its slot (%i): oasis-cat
# first, it opens the port and makes rigctld's pty. cat-configure writes the env.
UNITS = ("oasis-cat@.service", "oasis-rigctld@.service")
ENV = "/etc/default/oasis-cat-%i"
PTY = "/run/oasis-cat/%i/civ"
OLD_UNITS = ("oasis-cat.service", "oasis-rigctld.service")     # before 2.231: one radio only
OLD_CHAIN = ("oasis-tnc-cat.service", "oasis-cat-kiss.service", "oasis-cat-attach.service")
HELPER = "cat-configure"
BACKPORTS = "/etc/apt/sources.list.d/oasis-cat-backports.sources"
PIN = "/etc/apt/preferences.d/oasis-cat-hamlib"
KEYRING = "/usr/share/keyrings/debian-archive-keyring.gpg"
SYSTEM_PYTHON = "/usr/bin/python3"


def env_path(slot):
    return ENV.replace("%i", str(slot))


def rigctld_unit(user):
    # 127.0.0.1 only: rigctld can key the radio, and only OASIS's own processes may ask it.
    # Its port is its oasis-cat's pty (sharer.py), so it waits for it and goes when oasis-cat goes.
    return HEADER + f"""[Unit]
Description=OASIS rigctld, radio slot %i (Hamlib CAT on 127.0.0.1:{rig.PORT} + %i)
After=oasis-cat@%i.service
BindsTo=oasis-cat@%i.service

[Service]
Type=simple
User={user}
EnvironmentFile={ENV}
ExecStartPre=/bin/sh -c 'for i in 1 2 3 4 5 6 7 8 9 10; do [ -e {PTY} ] && exit 0; sleep 0.5; done; exit 1'
# $RIG_ARGS unbraced: systemd splits it into words (CI-V address, PTT on RTS/DTR); empty is none.
ExecStart=/usr/bin/rigctld -m ${{RIG_MODEL}} -r {PTY} -s ${{RIG_BAUD}} -T 127.0.0.1 -t ${{RIGCTLD_PORT}} $RIG_ARGS
# rigctld waits for its clients on SIGTERM (Pat stays connected): 90 s, then a kill.
# Killed at once instead: it holds only a pty, and the sharer passes whole frames only.
KillSignal=SIGKILL
SuccessExitStatus=SIGKILL
"""


def cat_unit(user, root, data_dir):
    return HEADER + f"""[Unit]
Description=OASIS CAT, radio slot %i (owns its CAT port; its state for the console, port {daemon.PORT} + %i)

[Service]
Type=simple
User={user}
RuntimeDirectory=oasis-cat/%i
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
EnvironmentFile={ENV}
Environment=CAT_PTY={PTY}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.cat
"""


# The Winlink chain on a CAT radio (hardware.json's "chain"), its slot's, started
# by the reconciler with the service it feeds: Direwolf, its KISS port as a pty,
# the kernel AX.25 port cat<slot>. Direwolf keys through its radio's rigctld, so
# it needs CAT running and never starts it: the reconciler waits for CAT, the
# hold refuses a start while oasis-cat is down, PartOf stops and restarts it
# with CAT. No Requisite: a DigiRig with no radio has no CAT and keys RTS itself.
CHAIN = ("oasis-tnc-cat@.service", "oasis-cat-kiss@.service", "oasis-cat-attach@.service")
RUN_DIR = "/run/oasis-ax25"
AX25_PORT = "cat%i"
KISS_LINK = f"{RUN_DIR}/kiss-cat%i"


def tnc_unit(user, home, root):
    return HEADER + f"""[Unit]
Description=OASIS CAT radio TNC, slot %i (direwolf on the radio's sound card)
After=sound.target oasis-rigctld@%i.service oasis-kiss-guard.service
PartOf=oasis-rigctld@%i.service
# Its KISS port opens only behind the ax25 plugin's guard (Winlink, which runs
# this chain, needs ax25): no guard, no direwolf.
Requires=oasis-kiss-guard.service

[Service]
Type=simple
User={user}
# A DigiRig Lite's PTT is its CM108's /dev/hidraw: audio (direwolf's udev rule) or plugdev (GrayWolf's).
SupplementaryGroups=audio plugdev
Environment=HOME={home}
Environment=PYTHONPATH={root}/src
WorkingDirectory={root}
ExecStartPre={SYSTEM_PYTHON} -m oasis.plugins.cat.tnc %i
ExecStartPre={SYSTEM_PYTHON} -m oasis.plugins.cat.hold on %i
ExecStart=/usr/bin/direwolf -t 0 -c {home}/.config/direwolf/{tnc.CONF.replace("{slot}", "%i")}
ExecStopPost=-{SYSTEM_PYTHON} -m oasis.plugins.cat.hold off %i
"""


def kiss_unit():
    kiss = f"$(({tnc.KISS} + %i))"
    return HEADER + f"""[Unit]
Description=OASIS KISS bridge, CAT radio slot %i (direwolf's KISS port {tnc.KISS} + %i as a pty)
After=oasis-tnc-cat@%i.service
BindsTo=oasis-tnc-cat@%i.service

[Service]
Type=simple
RuntimeDirectory=oasis-ax25
RuntimeDirectoryPreserve=yes
ExecStartPre=/bin/rm -f {KISS_LINK}
ExecStartPre=/bin/bash -c 'for i in $(seq 1 40); do (exec 3<>/dev/tcp/127.0.0.1/{kiss}) 2>/dev/null && exit 0; sleep 0.25; done; echo "no KISS port {kiss}" >&2; exit 1'
ExecStart=/bin/bash -c 'exec /usr/bin/socat TCP:127.0.0.1:{kiss} PTY,link={KISS_LINK},rawer,echo=0'
ExecStopPost=/bin/rm -f {KISS_LINK}
SuccessExitStatus=143
"""


def attach_unit():
    return HEADER + f"""[Unit]
Description=OASIS AX.25 port {AX25_PORT} (kissattach on the CAT radio's KISS bridge, slot %i)
After=oasis-cat-kiss@%i.service
BindsTo=oasis-cat-kiss@%i.service

[Service]
Type=exec
ExecStartPre=/bin/sh -c 'for i in $(seq 1 40); do [ -e {KISS_LINK} ] && exit 0; sleep 0.25; done; echo "no pty {KISS_LINK}" >&2; exit 1'
ExecStart=/usr/sbin/kissattach {KISS_LINK} {AX25_PORT}
ExecStartPost=-/usr/sbin/kissparms -c 1 -p {AX25_PORT}
"""


def udev_text(kinds):
    """One line per port: the radio's chip and the port's interface give
    /dev/oasis-<ID_SERIAL_SHORT>-<port> (names.tty); a kind keyed by its socket
    gets /dev/oasis-usb-<socket>-cat (%b: the USB device the ATTRS matched). A
    CAT port is kept from gpsd's hotplug (its rule takes every CP210x and probes
    it). A radio's GPS port is also names.GPS_LINK, handed to gpsd by gpsdctl@.
    PipeWire is kept off a radio's sound card (ACP_IGNORE): on this station a
    PCM2901 is a radio's, never the desktop's."""
    lines = []
    for name, spec in kinds.items():
        # Its own radios, and a kind with a CAT port of its own (a DigiRig: its serial chip).
        if spec.get("plugin") != "cat" and not any(p["id"] == "cat" for p in spec.get("ports", [])):
            continue
        detect = spec["detect"]
        if spec.get("identity") == "usb.port" and "usb" in detect:      # a plain USB serial cable
            lines.append(f"# {name}")
            for vid, pid in detect["usb"]:
                lines.append(f'SUBSYSTEM=="tty", ATTRS{{idVendor}}=="{vid}", ATTRS{{idProduct}}=="{pid}", '
                             f'SYMLINK+="{names.socket_tty("%b")[5:]}", ENV{{SYSTEMD_WANTS}}=""')
            continue
        chips = hardware.usb_ids(detect["usb_tree"]["children"][spec["identity_from"]]) if "usb_tree" in detect \
            else detect["usb"][:1]
        lines.append(f"# {name}")                    # its own line: udev drops a rule with a comment after it
        for sound in hardware.usb_ids(detect.get("usb_tree", {}).get("children", {}).get("audio")) \
                if spec.get("plugin") == "cat" else ():         # a DigiRig's card is left as it is
            lines.append(f'SUBSYSTEM=="sound", KERNEL=="card*", ATTRS{{idVendor}}=="{sound[0]}", '
                         f'ATTRS{{idProduct}}=="{sound[1]}", ATTR{{id}}="{names.card_id(name)}", ENV{{ACP_IGNORE}}="1"')
        for (vid, pid), port in ((c, p) for c in chips for p in spec.get("ports", [])):
            if "usb_interface" in port:
                gps = ""
                if port["id"] == names.GPS_PORT:
                    gps = (f', SYMLINK+="{names.GPS_LINK[5:]}", TAG+="systemd", '
                           f'ENV{{SYSTEMD_WANTS}}+="{names.GPSD_UNIT}"')
                keep = ', ENV{SYSTEMD_WANTS}=""' if port["id"] == "cat" else ""
                lines.append(f'SUBSYSTEM=="tty", ATTRS{{idVendor}}=="{vid}", ATTRS{{idProduct}}=="{pid}", '
                             f'ENV{{ID_USB_INTERFACE_NUM}}=="{port["usb_interface"]}", '
                             f'SYMLINK+="oasis-$env{{ID_SERIAL_SHORT}}-{port["id"]}"{gps}{keep}')
    return HEADER + "\n".join(lines) + "\n"


def alsa_text(kinds):
    """A shared capture per radio sound card: dsnoop inside plug (Direwolf at
    48 kHz and LISTEN at 24 kHz on one card). A named pcm: plug:dsnoop:CARD=..
    inline breaks ALSA's parser (the DRAWS's)."""
    out = [HEADER.rstrip("\n")]
    # By index, for a card with no name of its own (a DigiRig's): its dsnoop keyed by the card.
    out.append(f"pcm.{names.SHARED_BY_INDEX} {{\n    @args [ CARD ]\n    @args.CARD {{ type integer }}\n    type plug\n"
               "    slave.pcm {\n        type dsnoop\n        ipc_key { @func iadd integers [ 5778600 $CARD ] }\n"
               "        ipc_perm 0660\n        slave { pcm { type hw card $CARD device 0 } channels 1 rate 48000 }\n    }\n}")
    for name, spec in kinds.items():
        if spec.get("plugin") == "cat" and spec.get("detect", {}).get("usb_tree", {}).get("children", {}).get("audio"):
            out.append(f'pcm.{names.shared_pcm(name)} {{\n    type plug\n    slave.pcm "dsnoop:CARD={names.card_id(name)},DEV=0"\n}}')
    return "\n".join(out) + "\n"


def refresh(ctx):
    """The root-owned files only, as this version writes them. Run by install
    and by the worker after an update."""
    ctx.write_root_file(UDEV_RULE, udev_text(hardware.kinds()))
    ctx.run("udevadm", "control", "--reload")
    ctx.run("udevadm", "trigger", "--action=add", "--subsystem-match=tty", "--subsystem-match=sound", check=False)
    ctx.step("udev: a stable name for each CAT radio's ports and sound card; PipeWire kept off it")
    ctx.write_root_file(ALSA_CONF, alsa_text(hardware.kinds()))
    ctx.step("ALSA: each radio sound card's shared capture")
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    # One radio before 2.231: the old units' files go; the reconciler stops one still running (manifest "retired").
    for unit in (*OLD_CHAIN, *OLD_UNITS):
        ctx.remove_file(f"/etc/systemd/system/{unit}")
    ctx.remove_file("/etc/default/oasis-cat")
    ctx.write_root_file(f"/etc/systemd/system/{UNITS[0]}", cat_unit(user, paths.install_root(), paths.data_dir()))
    ctx.write_root_file(f"/etc/systemd/system/{UNITS[1]}", rigctld_unit(user))
    try:
        home = pwd.getpwnam(user).pw_dir
    except KeyError:
        home = f"/home/{user}"
    for unit, text in zip(CHAIN, (tnc_unit(user, home, paths.install_root()), kiss_unit(), attach_unit())):
        ctx.write_root_file(f"/etc/systemd/system/{unit}", text)
    ctx.run("systemctl", "daemon-reload")
    ctx.install_helper(HELPER)
    ctx.step("oasis-rigctld and oasis-cat per radio, and the Winlink chain, left to the reconciler")


def backports(manifest, suite):
    """The manifest's extra source for this suite, as apt's two files: the source
    and a pin that takes only its packages from it (backports are never taken
    by themselves). None where it declares none (Ubuntu: its own Hamlib)."""
    src = next((s for s in manifest.get("apt_sources", []) if s.get("for", s["suite"]) == suite), None)
    if src is None:
        return None
    sources = HEADER + (f"Types: deb\nURIs: {src['base']}\nSuites: {src['suite']}\n"
                        f"Components: {' '.join(src['components'])}\nSigned-By: {KEYRING}\n")
    pin = HEADER + f"Package: {' '.join(src['packages'])}\nPin: release n={src['suite']}\nPin-Priority: 500\n"
    return sources, pin


def install(ctx):
    # The bundle carries 4.7.2 itself; online, apt needs backports and the pin.
    files = None if ctx.bundled_repo() else backports(ctx.manifest, features._os_release("/etc/os-release")["suite"])
    if files:
        ctx.write_root_file(BACKPORTS, files[0])
        ctx.write_root_file(PIN, files[1])
    ctx.apt_install()
    ctx.step("Hamlib")
    refresh(ctx)


def remove(ctx):
    for slot in range(hardware.SLOTS):
        for unit in (*reversed(CHAIN), *reversed(UNITS)):
            ctx.run("systemctl", "stop", unit.replace("@.", f"@{slot}."), check=False)
    for path in (*(f"/etc/systemd/system/{u}" for u in (*UNITS, *CHAIN)), *(env_path(n) for n in range(hardware.SLOTS)),
                 str(privileges.helper_path(HELPER)), UDEV_RULE, ALSA_CONF, BACKPORTS, PIN):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.run("udevadm", "control", "--reload", check=False)
    ctx.step("CAT removed: its daemons stopped, the udev rule gone; Hamlib kept")
