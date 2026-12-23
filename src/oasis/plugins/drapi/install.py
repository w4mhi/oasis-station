"""Install and remove the MastersComm DRA-Pi-Zero HAT. Run as root by the worker.

The board is a sound card (Wolfson WM8731, AudioInjector-compatible: ALSA's
card "audioinjectorpi") and the lines to a radio: PTT on BCM 12, the green
carrier LED on BCM 16 (no carrier input: whatever demodulates lights it), a
blue status LED on BCM 5. One mono port. What old oasis measured on it:

  - config.txt, inside our markers after [all]: i2c on, i2s-mmap, and the
    audioinjector-wm8731-audio overlay that makes the card. Never
    dtparam=audio=off or vc4-kms-v3d,noaudio: they took every sound card down
    on the bench (2026-08-06).
  - The mixer: the microphone input (Input Mux "Mic", the radio's audio comes in
    on it), Line off, no boost, Capture full, the high-pass on, the DAC to the
    output (the radio's mic) at 98 %, Sidetone full. Set once, then the
    operator's levels are what boot restores (alsactl), as the DRAWS.

One HAT at a time: the DRAWS overlay refuses this one, and this one the DRAWS.
The overlay loads at boot, so install ends in "reboot needed"; oasis never
reboots. When the card appears, udev starts oasis-drapi-mixer (once, a stamp)
and keeps PipeWire off the card (ACP_IGNORE).
"""
import os
from pathlib import Path

from oasis.common import fan_curve

CONFIG = "/boot/firmware/config.txt"
OVERLAY = "/boot/firmware/overlays/audioinjector-wm8731-audio.dtbo"
DRAWS = "dtoverlay=draws"
BEGIN = "# --- OASIS DRA-Pi (plugins/drapi/install.py) ---"
END = "# --- end OASIS DRA-Pi ---"
BLOCK = ["[all]", "dtparam=i2c_arm=on", "dtoverlay=i2s-mmap", "dtoverlay=audioinjector-wm8731-audio"]

CARD = "audioinjectorpi"
UDEV_RULE = "/etc/udev/rules.d/89-oasis-drapi.rules"
ALSA_CONF = "/etc/alsa/conf.d/99-oasis-drapi-shared.conf"
SHARED_PCM = "drapi_shared_in"
MIXER_SCRIPT = "/usr/local/libexec/oasis/drapi-mixer"
MIXER_UNIT = "oasis-drapi-mixer.service"
STAMP = "/var/lib/oasis/drapi-mixer.applied"

# Old oasis's (features/dra-audio-interface/enable-dra-pi.py), proven on its bench.
MIXER = [
    ("Input Mux", "Mic"),
    ("Mic", "cap"),
    ("Line", "nocap"),
    ("Mic Boost", "0"),
    ("Capture", "100%"),
    ("ADC High Pass Filter", "on"),
    ("Output Mixer HiFi", "on"),
    ("Master", "98%"),
    ("Sidetone", "100%"),
]

HEADER = "# Written by the OASIS drapi plugin (plugins/drapi/install.py); remove the plugin to remove it.\n"


def add_block(text):
    """(text, changed): our block, once and current."""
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
    while 0 < start < len(lines) and lines[start - 1] == "" and lines[start] == "":
        del lines[start]
    return "\n".join(lines), True


def conflicts(text):
    """The DRAWS wants the same header and I2S bus (a commented line does not count)."""
    return any(line.strip() == DRAWS for line in text.splitlines())


def fan_hat(text):
    """The 52Pi EP-0152 is fitted (its fan overlay on GPIO 14): its LEDs drive GPIO 5, our status LED."""
    return fan_curve.holds_pin(text, 14)


def mixer_script():
    def q(s):
        return "'" + s.replace("'", "'\\''") + "'"
    sets = "\n".join(f"amixer -c {CARD} sset -- {q(c)} {q(v)} >/dev/null" for c, v in MIXER)
    return f"""#!/bin/sh
{HEADER}# Applies the DRA-Pi mixer baseline once, the first time the card appears, and
# stores it; after that the levels the operator tunes are what boot restores.
set -e
[ -e {STAMP} ] && exit 0
{sets}
alsactl store {CARD}
mkdir -p {os.path.dirname(STAMP)}
date -u +%Y-%m-%dT%H:%M:%SZ > {STAMP}
echo "DRA-Pi mixer baseline applied and stored"
"""


MIXER_UNIT_TEXT = HEADER + f"""[Unit]
Description=OASIS DRA-Pi mixer baseline (once, when the card first appears)
After=alsa-restore.service sound.target

[Service]
Type=oneshot
ExecStart={MIXER_SCRIPT}
"""

UDEV_TEXT = HEADER + f"""# The codec: out of the desktop audio stack, and the mixer baseline on first sight.
SUBSYSTEM=="sound", KERNEL=="card*", ATTR{{id}}=="{CARD}", ENV{{ACP_IGNORE}}="1", TAG+="systemd", ENV{{SYSTEMD_WANTS}}+="{MIXER_UNIT}"
"""

ALSA_TEXT = HEADER + f"""# dsnoop lets several programs hear the radio at once (the TNC, a level meter);
# plug converts for whatever format they ask. A named pcm: plug:dsnoop:CARD=...
# inline breaks ALSA's parser.
pcm.{SHARED_PCM} {{
    type plug
    slave.pcm "dsnoop:CARD={CARD},DEV=0"
}}
"""


def _write_config(ctx, text):
    """config.txt is on the FAT boot partition: a temp file renamed into place."""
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
        ctx.step("DRAWS", ok=False, error="config.txt loads the DRAWS overlay: one HAT at a time")
        raise RuntimeError("the DRAWS overlay is loaded")
    if fan_hat(text):
        ctx.step("EP-0152", ok=False, error="config.txt loads the 52Pi EP-0152's fan: its LEDs use GPIO 5")
        raise RuntimeError("the EP-0152 is fitted")
    if not ctx.dry_run and not Path(OVERLAY).exists():
        ctx.step("overlay", ok=False, error=f"{OVERLAY} is missing: update the system (apt full-upgrade)")
        raise RuntimeError("audioinjector-wm8731-audio.dtbo missing")
    ctx.apt_install()
    refresh(ctx, text)
    if _card_present():
        ctx.run("systemctl", "start", MIXER_UNIT)
        ctx.step("DRA-Pi card present: mixer baseline applied")
    else:
        ctx.step("config.txt: DRA-Pi overlay added; reboot to bring the board up", reboot=True)


def refresh(ctx, text=None):
    """The root-owned files only, as this version writes them. Run by install,
    and by the root worker after an update (a refresh_feature job)."""
    if text is None:
        text = Path(CONFIG).read_text() if not ctx.dry_run else ""
    ctx.write_root_file(ALSA_CONF, ALSA_TEXT)
    ctx.write_root_file(MIXER_SCRIPT, mixer_script(), 0o755)
    ctx.write_root_file(f"/etc/systemd/system/{MIXER_UNIT}", MIXER_UNIT_TEXT)
    ctx.write_root_file(UDEV_RULE, UDEV_TEXT)
    ctx.run("systemctl", "daemon-reload")
    ctx.run("udevadm", "control", "--reload")
    ctx.step("mixer baseline (once, at first sight of the card), shared capture, PipeWire kept off")
    new, changed = add_block(text)
    if changed:
        _write_config(ctx, new)
        if _card_present():
            ctx.step("config.txt: DRA-Pi block updated; reboot for it to take effect", reboot=True)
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
    ctx.step("DRA-Pi overlay and files removed; the stored mixer levels kept", reboot=changed)
