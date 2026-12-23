"""Install and remove the NW Digital Radio DRAWS HAT. Run as root by the worker.

The board is a TLV320AIC3204 codec (two radio ports), an SC16IS752 UART whose
first port is the GPS (/dev/ttySC0), and PPS. Everything here comes from what
old oasis measured on a DRAWS (.79, .46, 2026-07..09):

  - The overlay. Raspberry Pi OS ships draws.dtbo. md5 364248c9... works
    (Pi 5 and Pi 4); a stale image's 32bdc2fc... is the same size and kills
    the codec with -22 on a Pi 5, and apt full-upgrade replaces it. Rule:
    never override the OS's overlay on a guess; refuse the stale one and say
    how to update.
  - config.txt, inside our own markers after [all] (never conditional): a
    bare dtoverlay= (resets overlay parameters), dtoverlay=draws,
    dtoverlay=spi0-1cs (SPI0 keeps one chip-select, so GPIO 7, the board's
    PPS, stays free), force_turbo=1 (the codec's clock). Removal deletes the
    block and nothing else; an older block is replaced by the current one.
  - The codec powers on MUTED both ways: ADCFGA Left/Right Mute read "on" when
    muted (capture runs and delivers exact zeros), and without LO DAC the
    radio sends an unmodulated carrier. Negative dB values go after "--", or
    amixer reads them as options (PCM stayed 25 dB hot).
  - PipeWire adopts the card and re-applies its own PCM volume after alsactl
    restores at boot: ACP_IGNORE=1 keeps the card out of the desktop stack.
  - Shared capture: dsnoop inside plug (the codec is S32_LE, programs ask for
    S16_LE), as a named pcm, so the TNC is not the only thing that can hear.
  - RX level: n7nix's 0.0 dB clipped one radio and read 9 dB hot on another;
    the baseline here is -9.0 dB. Levels are per radio: trim, and alsactl
    keeps it.

The overlay loads at boot, so install ends in "reboot needed"; oasis never
reboots. When the card appears, udev starts oasis-draws-mixer, which applies
the baseline ONCE (a stamp), stores it with alsactl, and from then on the
operator's own levels are what boot restores. udev also hands /dev/ttySC0 to
gpsd (gpsd's own gpsdctl@, as its rules do for USB receivers) when the gps
plugin is installed, and names the GPS's PPS /dev/oasis-draws-pps, which the
gps plugin gives chrony.
"""
import hashlib
import os
import shutil
from pathlib import Path

CONFIG = "/boot/firmware/config.txt"
OVERLAY = "/boot/firmware/overlays/draws.dtbo"
GOOD_OVERLAY = "364248c9f760c3c4a05b7cb816de0c93"
STALE_OVERLAY = "32bdc2fc945cc8a3b9f07e4da506aab5"
DRA_PI = "dtoverlay=audioinjector-wm8731-audio"   # the drapi plugin's overlay
BEGIN = "# --- OASIS DRAWS (plugins/draws/install.py) ---"
END = "# --- end OASIS DRAWS ---"
# spi0-1cs: SPI0's second chip-select is GPIO 7, the DRAWS PPS input; with
# SPI on, the PPS driver cannot claim it (-EBUSY) and chrony gets no PPS.
BLOCK = ["[all]", "dtoverlay=", "dtoverlay=draws", "dtoverlay=spi0-1cs", "force_turbo=1"]

CARD = "draws"
UDEV_RULE = "/etc/udev/rules.d/89-oasis-draws.rules"
ALSA_CONF = "/etc/alsa/conf.d/99-oasis-draws-shared.conf"
SHARED_PCM = "draws_shared_in"
MIXER_SCRIPT = "/usr/local/libexec/oasis/draws-mixer"
MIXER_UNIT = "oasis-draws-mixer.service"
STAMP = "/var/lib/oasis/draws-mixer.applied"
RX_LEVEL = "-9.0dB,-9.0dB"
# The GPS's PPS is a pps-gpio on GPIO7, from the overlay's node named "pps":
# the kernel names it "pps.-1" (.46, 2026-10-02). Its /dev/ppsN number is
# whatever order the drivers came up in (pps1 there is the UART's own DCD
# line, pps2 the Ethernet PHY), so udev gives it a name of its own.
PPS_NAME = "pps.-1"
PPS_LINK = "oasis-draws-pps"

# NW Digital Radio's known-good set (n7nix setalsa-default.sh), both channels
# alike, plus the two power-on mutes and LO DAC that set never had.
MIXER = [
    ("LO DAC", "on"),
    ("PCM", "-25.0dB,-25.0dB"),
    ("LO Driver Gain", "-6.0dB,-6.0dB"),
    ("DAC Left Playback PowerTune", "P3"),
    ("DAC Right Playback PowerTune", "P3"),
    ("LOL Output Mixer L_DAC", "on"),
    ("LOR Output Mixer R_DAC", "on"),
    ("ADCFGA Left Mute", "off"),
    ("ADCFGA Right Mute", "off"),
    ("ADC Level", RX_LEVEL),
    ("IN1_L to Left Mixer Positive Resistor", "Off"),
    ("IN1_R to Right Mixer Positive Resistor", "Off"),
    ("IN2_L to Left Mixer Positive Resistor", "10 kOhm"),
    ("IN2_R to Right Mixer Positive Resistor", "10 kOhm"),
]

HEADER = "# Written by the OASIS draws plugin (plugins/draws/install.py); remove the plugin to remove it.\n"


def add_block(text):
    """(text, changed): our block, once and current: an older block is
    replaced, an identical one left alone."""
    lines = text.split("\n")
    if BEGIN in lines and END in lines:
        if lines[lines.index(BEGIN) + 1:lines.index(END)] == BLOCK:
            return text, False
        text, _ = remove_block(text)
    return text.rstrip("\n") + "\n\n" + "\n".join([BEGIN, *BLOCK, END]) + "\n", True


def remove_block(text):
    """(text, changed): our block and only our block taken out."""
    lines = text.split("\n")
    if BEGIN not in lines:
        return text, False
    start, end = lines.index(BEGIN), lines.index(END)
    del lines[start:end + 1]
    while start > 0 and start < len(lines) and lines[start - 1] == "" and lines[start] == "":
        del lines[start]
    return "\n".join(lines), True


def conflicts(text):
    """The DRA-Pi wants the same header and I2S bus (a commented line does not count)."""
    return any(line.strip() == DRA_PI for line in text.splitlines())


def mixer_script():
    def q(s):
        return "'" + s.replace("'", "'\\''") + "'"
    sets = "\n".join(f"amixer -c {CARD} sset -- {q(c)} {q(v)} >/dev/null" for c, v in MIXER)
    return f"""#!/bin/sh
{HEADER}# Applies the DRAWS mixer baseline once, the first time the card appears, and
# stores it; after that the levels the operator tunes are what boot restores.
set -e
[ -e {STAMP} ] && exit 0
{sets}
alsactl store {CARD}
mkdir -p {os.path.dirname(STAMP)}
date -u +%Y-%m-%dT%H:%M:%SZ > {STAMP}
echo "DRAWS mixer baseline applied and stored"
"""


MIXER_UNIT_TEXT = HEADER + f"""[Unit]
Description=OASIS DRAWS mixer baseline (once, when the card first appears)
After=alsa-restore.service sound.target

[Service]
Type=oneshot
ExecStart={MIXER_SCRIPT}
"""

UDEV_TEXT = HEADER + f"""# The codec: out of the desktop audio stack (PipeWire would re-apply its own
# PCM volume after alsactl restores), and the mixer baseline on first sight.
SUBSYSTEM=="sound", KERNEL=="card*", ATTR{{id}}=="{CARD}", ENV{{ACP_IGNORE}}="1", TAG+="systemd", ENV{{SYSTEMD_WANTS}}+="{MIXER_UNIT}"
# The GPS on the board's UART: handed to gpsd as its rules do for USB receivers.
SUBSYSTEM=="tty", KERNEL=="ttySC0", TAG+="systemd", ENV{{SYSTEMD_WANTS}}+="gpsdctl@%k.service"
# The GPS's PPS, a stable name for the gps plugin's chrony source (see PPS_NAME).
SUBSYSTEM=="pps", ATTR{{name}}=="{PPS_NAME}", SYMLINK+="{PPS_LINK}"
"""

ALSA_TEXT = HEADER + f"""# dsnoop lets several programs read the radios at once; plug converts the
# codec's S32_LE for programs that ask for S16_LE. A named pcm, because
# plug:dsnoop:CARD=... inline breaks ALSA's parser.
pcm.{SHARED_PCM} {{
    type plug
    slave.pcm "dsnoop:CARD={CARD},DEV=0"
}}
"""


def _md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def _write_config(ctx, text):
    """config.txt lives on the FAT boot partition: no chown there, so not
    write_root_file; a temp file renamed into place."""
    ctx.log(f"write {CONFIG}")
    if ctx.dry_run:
        return
    tmp = Path(CONFIG).with_name(".config.txt.oasis-tmp")
    tmp.write_text(text)
    os.replace(tmp, CONFIG)


def _card_present():
    return Path(f"/proc/asound/{CARD}").exists()


def install(ctx):
    text = Path(CONFIG).read_text() if not ctx.dry_run else ""
    if conflicts(text):
        ctx.step("DRA-Pi", ok=False, error="config.txt loads the DRA-Pi overlay: one HAT at a time")
        raise RuntimeError("the DRA-Pi overlay is loaded")
    if not ctx.dry_run:
        if not Path(OVERLAY).exists():
            ctx.step("overlay", ok=False, error=f"{OVERLAY} is missing: update the system (apt full-upgrade)")
            raise RuntimeError("draws.dtbo missing")
        md5 = _md5(OVERLAY)
        if md5 == STALE_OVERLAY:
            ctx.step("overlay", ok=False, error="this draws.dtbo is the stale one that fails on a Pi 5: "
                                                "run sudo apt full-upgrade, then install again")
            raise RuntimeError("stale draws.dtbo")
        ctx.step("overlay: draws.dtbo" + (" (the known-good one)" if md5 == GOOD_OVERLAY else f" ({md5})"))
    ctx.apt_install()
    refresh(ctx, text)
    if _card_present():
        # Already running with the overlay: apply now instead of at a reboot.
        ctx.run("systemctl", "start", MIXER_UNIT)
        ctx.step("DRAWS card present: mixer baseline applied")
    else:
        ctx.step("config.txt: DRAWS overlay added; reboot to bring the board up", reboot=True)


def refresh(ctx, text=None):
    """The root-owned files only, as this version writes them: no packages, no
    network, no service started or stopped. Run by install, and by the root
    worker after an update (a refresh_feature job)."""
    if text is None:
        text = Path(CONFIG).read_text() if not ctx.dry_run else ""
    ctx.write_root_file(ALSA_CONF, ALSA_TEXT)
    ctx.write_root_file(MIXER_SCRIPT, mixer_script(), 0o755)
    ctx.write_root_file(f"/etc/systemd/system/{MIXER_UNIT}", MIXER_UNIT_TEXT)
    ctx.write_root_file(UDEV_RULE, UDEV_TEXT)
    ctx.run("systemctl", "daemon-reload")
    ctx.run("udevadm", "control", "--reload")
    ctx.run("udevadm", "trigger", "--action=add", "--subsystem-match=pps", check=False)
    ctx.step("mixer baseline (once, at first sight of the card), shared capture, PipeWire kept off")
    new, changed = add_block(text)
    if changed:
        _write_config(ctx, new)
        if _card_present():
            ctx.step("config.txt: DRAWS block updated; reboot for it to take effect", reboot=True)
    return changed


def remove(ctx):
    text = Path(CONFIG).read_text() if not ctx.dry_run else ""
    new, changed = remove_block(text)
    if changed:
        _write_config(ctx, new)
    for path in (UDEV_RULE, ALSA_CONF, MIXER_SCRIPT, f"/etc/systemd/system/{MIXER_UNIT}", STAMP):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload")
    ctx.run("udevadm", "control", "--reload", check=False)
    ctx.step("DRAWS overlay and files removed; the stored mixer levels kept",
             reboot=changed)
