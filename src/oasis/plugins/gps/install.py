"""Install and remove GPS: gpsd reads the receivers, chrony keeps the clock
from them. Run as root by the worker.

  - gpsd finds USB receivers itself (USBAUTO, no device named); -n reads with
    no client, so chrony is fed regardless.
  - chrony's SOCK refclock, never SHM (gpsd makes SHM 0600 root; chronyd runs
    as _chrony). The socket is named after the device gpsd opened, so the
    lines are decided each time chrony starts (gps-refclocks): the DRAWS
    UART alone when it is there, else the L76X alone, else the USB ports
    (ttyACM0, ttyACM1) and a radio's GPS, which only counts when alone
    (RADIO_DELAY_S).
  - delay 0.5: bare NMEA lags; tighter, a good fix was a falseticker.
  - maxchange 3600 1 -1: ignore a jump over an hour, never exit.
  - gpsd starts after chronyd: it connects only to a socket that exists.
  - the clock floor: oasis-clock-floor touches systemd's timesync file hourly
    while chrony is synchronised (chrony replaces timesyncd; fake-hwclock is
    masked by its own package on Debian 13).
  - the PPS (the DRAWS's, the L76X's), locked to its NMEA source, written by
    gps-refclocks only while its device is there: chronyd exits on a PPS
    device it cannot open.

Our files only (chrony's conf.d, a gpsd drop-in, gpsd's defaults); chrony.conf
is never edited. Remove keeps the packages: chrony keeps the network's time.
"""
import shutil
from pathlib import Path

CHRONY_CONF = "/etc/chrony/chrony.conf"
CHRONY_FILE = "/etc/chrony/conf.d/oasis-gps.conf"
GPSD_DEFAULTS = "/etc/default/gpsd"
GPSD_DROPIN = "/etc/systemd/system/gpsd.service.d/oasis-after-chrony.conf"
NODES = ("ttyACM0", "ttyACM1", "ttySC0", "ttyS0", "ttyAMA0")     # refid GPS<index>: fixed per node
USB_NODES = NODES[:2]
DRAWS_NODE = "ttySC0"
L76X_LINK = "/dev/oasis-l76x"                       # the l76x plugin's udev name for the header's UART
L76X_NODES = ("ttyS0", "ttyAMA0")                   # what it names: a Pi 4 with Bluetooth, a Pi 5
L76X_PPS = "/dev/oasis-l76x-pps"
NMEA_DELAY_S = 0.5
MAXCHANGE = "maxchange 3600 1 -1"
FLOOR = "oasis-clock-floor"
FLOOR_FILE = "/var/lib/systemd/timesync/clock"
PPS_DEVICE = "/dev/oasis-draws-pps"
PPS_LOCK = f"GPS{NODES.index(DRAWS_NODE)}"           # the DRAWS board's NMEA refclock
PPS_FILE = "/etc/chrony/conf.d/oasis-gps-pps.conf"
SCRIPT = "/usr/local/libexec/oasis/gps-refclocks"
DROPIN = "/etc/systemd/system/chrony.service.d/oasis-gps-refclocks.conf"
# Before 2.59.4 the script wrote the PPS line only: a refresh removes its files.
OLD_FILES = ("/usr/local/libexec/oasis/gps-pps", "/etc/systemd/system/chrony.service.d/oasis-gps-pps.conf")

HEADER = "# Written by the OASIS gps plugin (plugins/gps/install.py); remove the plugin to remove it.\n"


# A radio's GPS (the cat plugin names it so for gpsd) keeps the clock only when
# it is alone: its delay puts it past chrony's combinelimit (3x) of a USB GPS's
# 0.5 and of any NTP server, so it is never chosen nor combined beside them.
RADIO_NODE = "oasis-cat-gps"
RADIO_REFID = "GPSR"
RADIO_DELAY_S = 2.0


def chrony_text(nodes=USB_NODES, radio=False):
    lines = [f"refclock SOCK /run/chrony.clk.{node}.sock refid GPS{NODES.index(node)} precision 1e-1 "
             f"offset 0.0 delay {NMEA_DELAY_S}" for node in nodes]
    if radio:
        lines.append(f"refclock SOCK /run/chrony.clk.{RADIO_NODE}.sock refid {RADIO_REFID} precision 1e-1 "
                     f"offset 0.0 delay {RADIO_DELAY_S}")
    return HEADER + "\n".join(lines + [MAXCHANGE]) + "\n"


GPSD_TEXT = HEADER + """START_DAEMON="true"
USBAUTO="true"
DEVICES=""
GPSD_OPTIONS="-n"
OPTIONS=""
"""

# No "$" or "%" in the command: systemd would expand them. ",Normal" is
# chrony's leap status when synchronised (the last field of `chronyc -c
# tracking`). Not synchronised is a skip, not a failure: an offline station
# with no fix would otherwise show a failed unit every hour (the first version
# failed at install time on .46, seconds after chrony restarted).
FLOOR_SERVICE = HEADER + f"""[Unit]
Description=OASIS clock floor: keep the boot-time clock floor moving while chrony is synchronised
After=chrony.service

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'if chronyc -c tracking | grep -q ",Normal"; then mkdir -p /var/lib/systemd/timesync && touch {FLOOR_FILE}; else echo "chrony is not synchronised: the floor is left as it is"; fi'
"""

FLOOR_TIMER = HEADER + """[Unit]
Description=OASIS clock floor, hourly

[Timer]
OnBootSec=10min
OnUnitActiveSec=1h

[Install]
WantedBy=timers.target
"""

DROPIN_TEXT = HEADER + """# chronyd creates the refclock socket; gpsd connects only to one that exists.
[Unit]
After=chrony.service
Wants=chrony.service
"""


# "+": outside the unit's sandbox (ProtectSystem=strict makes /etc read-only).
# "-": a failure never stops chrony. The refclock sockets are root's, 0755, and
# gpsd sends from its own user (every receiver reaches it by gpsdctl, after it
# dropped root): they are given to gpsd, or no GPS ever keeps the clock.
GPSD_USER = "gpsd"
GPSD_TMP = "/tmp"
TMPFILES = "/etc/tmpfiles.d/oasis-gps.conf"
TMPFILES_TEXT = HEADER + f"x {GPSD_TMP}/chrony.clk.*.sock\n"      # /tmp's 10-day clean-up leaves the links
DROPIN_TEXT_CHRONY = HEADER + f"""[Service]
ExecStartPre=-+{SCRIPT}
ExecStartPost=-+/bin/sh -c 'chown {GPSD_USER} /run/chrony.clk.*.sock'
"""


PPS_LINE = f"refclock PPS {PPS_DEVICE} lock {PPS_LOCK} refid PPS"


def l76x_cases():
    """The script's branches for the L76X (no DRAWS): its node alone, as the DRAWS's is."""
    return "".join(f"""elif [ "$L76X" = "{node}" ]; then
    cat > {CHRONY_FILE}.tmp <<'EOF'
{chrony_text((node,))}EOF
""" for node in L76X_NODES)


def l76x_pps_cases():
    """Its PPS, locked to its NMEA refclock, while the device is there."""
    return "".join(f"""elif [ -e {L76X_PPS} ] && [ "$L76X" = "{node}" ]; then
    printf '%s\\n%s\\n' '{HEADER.strip()}' 'refclock PPS {L76X_PPS} lock GPS{NODES.index(node)} refid PPS' > {PPS_FILE}
""" for node in L76X_NODES)

SCRIPT_TEXT = f"""#!/bin/sh
{HEADER}# Run before chronyd starts (chrony.service drop-in): the GPS refclocks this
# station has, and the DRAWS PPS while its device is there (chronyd exits on a
# PPS device it cannot open).
L76X=$(basename "$(readlink -f {L76X_LINK} 2>/dev/null)")
[ -e {L76X_LINK} ] || L76X=
if [ -e /dev/{DRAWS_NODE} ]; then
    cat > {CHRONY_FILE}.tmp <<'EOF'
{chrony_text((DRAWS_NODE,))}EOF
{l76x_cases()}else
    cat > {CHRONY_FILE}.tmp <<'EOF'
{chrony_text(USB_NODES, radio=True)}EOF
fi
mv -f {CHRONY_FILE}.tmp {CHRONY_FILE}
# gpsd runs as its own user and then sends to /tmp/chrony.clk.<dev>.sock, never
# /run's; chronyd (PrivateTmp) can only make /run's: a link for each.
rm -f {GPSD_TMP}/chrony.clk.*.sock
for p in $(awk '$1 == "refclock" && $2 == "SOCK" {{ print $3 }}' {CHRONY_FILE}); do
    ln -sfn "$p" "{GPSD_TMP}/$(basename "$p")"
done
if [ -e {PPS_DEVICE} ] && [ -e /dev/{DRAWS_NODE} ]; then
    printf '%s\\n%s\\n' '{HEADER.strip()}' '{PPS_LINE}' > {PPS_FILE}
{l76x_pps_cases()}else
    rm -f {PPS_FILE}
fi
"""



def _confdir_included(path=CHRONY_CONF):
    try:
        with open(path) as f:
            return any(line.split()[:2] == ["confdir", "/etc/chrony/conf.d"] for line in f if line.strip())
    except OSError:
        return False


# Old oasis (before 2.x) wrote its refclock into chrony.conf itself, under this comment.
OLD_OASIS_MARK = "# OASIS GPS refclock (added by common/gpsd_chrony.py)"


def without_old_oasis(text):
    """chrony.conf's text without old oasis's own GPS refclock: its marker comment and the
    refclock line right after it, on one of our sockets. The one exception to "chrony.conf
    is never ours to edit" (the maintainer, 2026-10-24: an operator would not know how):
    only those lines, only with the marker. Returns (text, the lines removed)."""
    ours = {f"/run/chrony.clk.{node}.sock" for node in NODES}
    lines, out, removed, i = text.splitlines(keepends=True), [], [], 0
    while i < len(lines):
        nxt = lines[i + 1].split() if i + 1 < len(lines) else []
        if lines[i].strip() == OLD_OASIS_MARK and nxt[:1] == ["refclock"] and len(nxt) > 2 and nxt[2] in ours:
            removed += [lines[i].rstrip("\n"), lines[i + 1].rstrip("\n")]
            i += 2
            continue
        out.append(lines[i])
        i += 1
    return "".join(out), removed


def foreign_refclocks(path=CHRONY_CONF):
    """chrony.conf's own refclocks on one of our sockets: two on one socket and
    neither takes a sample (.31, 2026-10-09: old oasis's common/gpsd_chrony.py
    had put one there, Reach 0 on both). chrony.conf is never ours to edit, but
    for old oasis's own marked lines (without_old_oasis)."""
    ours = {f"/run/chrony.clk.{node}.sock" for node in NODES}
    try:
        with open(path) as f:
            return [line.strip() for line in f
                    if line.split()[:1] == ["refclock"] and len(line.split()) > 2 and line.split()[2] in ours]
    except OSError:
        return []


def install(ctx):
    ctx.apt_install()
    ctx.step("gpsd, chrony")
    if not ctx.dry_run and not _confdir_included():
        ctx.step("chrony conf.d", ok=False, error=f"{CHRONY_CONF} does not read /etc/chrony/conf.d")
        raise RuntimeError("chrony does not read conf.d")
    if not ctx.dry_run:
        try:
            text = Path(CHRONY_CONF).read_text()
        except OSError:
            text = None
        cleaned, removed = without_old_oasis(text) if text is not None else (None, [])
        if removed:
            ctx.write_root_file(CHRONY_CONF, cleaned)
            ctx.step(f"chrony.conf: old oasis's GPS refclock removed ({removed[1]})")
    clash = [] if ctx.dry_run else foreign_refclocks()
    if clash:
        ctx.step("chrony.conf", ok=False, error=f"{CHRONY_CONF} has its own GPS refclock on the socket OASIS uses "
                                                 f"(left by an older install?): {clash[0]}. Remove that line and install again.")
        raise RuntimeError("chrony.conf declares a refclock on our socket")
    refresh(ctx)
    ctx.run("systemctl", "enable", "chrony", "gpsd.socket", "gpsd")
    ctx.run("systemctl", "restart", "chrony")
    ctx.run("systemctl", "restart", "gpsd.socket", "gpsd")
    # A receiver already plugged in made its hotplug event before gpsd was
    # installed: replay the serial ports' add events so gpsd takes it now.
    ctx.run("udevadm", "trigger", "--action=add", "--subsystem-match=tty", check=False)
    ctx.step("chrony restarted, then gpsd")
    ctx.run("systemctl", "enable", "--now", f"{FLOOR}.timer")
    ctx.step("clock floor: refreshed hourly while synchronised")
    _verify(ctx)


def refresh(ctx):
    """The root-owned files only, as this version writes them: no packages, no
    network, no service started or stopped. Run by install, and by the root
    worker after an update (a refresh_feature job)."""
    ctx.write_root_file(CHRONY_FILE, chrony_text())
    ctx.write_root_file(SCRIPT, SCRIPT_TEXT, 0o755)
    ctx.write_root_file(DROPIN, DROPIN_TEXT_CHRONY)
    ctx.write_root_file(TMPFILES, TMPFILES_TEXT)
    for path in OLD_FILES:
        ctx.remove_file(path)
    if not ctx.dry_run:
        ctx.run(SCRIPT)                                    # this station's refclocks now, for the check below
    if not ctx.dry_run and shutil.which("chronyd"):
        ctx.run("chronyd", "-p", "-f", CHRONY_CONF)        # parses the whole config, ours included
    ctx.step("chrony: GPS refclocks over SOCK (the DRAWS board's alone when it is there), maxchange, its PPS")
    ctx.write_root_file(GPSD_DEFAULTS, GPSD_TEXT)
    ctx.write_root_file(GPSD_DROPIN, DROPIN_TEXT)
    ctx.write_root_file(f"/etc/systemd/system/{FLOOR}.service", FLOOR_SERVICE)
    ctx.write_root_file(f"/etc/systemd/system/{FLOOR}.timer", FLOOR_TIMER)
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("gpsd: USB receivers found by itself, started after chrony; chrony reads its files at its next start")


def _verify(ctx):
    """What the station now does, read back: chrony lists the GPS sources.
    A command that ran is not a capability (old oasis: "configured" for a year
    while the refclock never took a sample)."""
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    out = ctx.run("chronyc", "-n", "sources", check=False).stdout or ""
    if not any(f"GPS{i}" in out for i in range(len(NODES))):
        ctx.step("verify", ok=False, error="chrony does not list the GPS refclock")
        raise RuntimeError("chrony does not list the GPS refclock")
    return ctx.step("verify: chrony lists the GPS sources (samples need a fix)")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", f"{FLOOR}.timer", check=False)
    ctx.run("sh", "-c", f"rm -f {GPSD_TMP}/chrony.clk.*.sock", check=False)
    for path in (CHRONY_FILE, PPS_FILE, SCRIPT, DROPIN, TMPFILES, *OLD_FILES, GPSD_DROPIN,
                 f"/etc/systemd/system/{FLOOR}.service", f"/etc/systemd/system/{FLOOR}.timer"):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload")
    ctx.run("systemctl", "restart", "chrony", check=False)
    ctx.step("GPS refclock, gpsd ordering and clock floor removed; packages kept")
