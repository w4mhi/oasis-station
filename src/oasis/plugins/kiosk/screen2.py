"""The second screen: the web dashboard full screen on the output that is not the
kiosk's (the kiosk's SCREEN key; routes.py starts this as the user unit oasis-screen2).
The kiosk's screen is the built-in panel (DSI) when there is one, else the output at
0,0 (common/screen.py puts the kiosk there); ours is the first other enabled one. A labwc
window rule in rc.xml, between OASIS's markers, puts the window there. An HDMI port
with nothing plugged in at boot gets no sound profile, and WirePlumber never probes it
again: opening, WirePlumber is restarted once when a monitor's card has none. Stdlib only."""
import json
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from oasis.common import screen

UNIT = "oasis-screen2"
CLASS = "oasis-screen2"
URL = "http://localhost:8083/?listen"          # ?listen: the dashboard never speaks here
BEGIN = "<!-- >>> OASIS second screen (the kiosk plugin; remove the plugin to remove it) -->"
END = "<!-- <<< OASIS second screen -->"
POLL_S = 2                                     # unplugged: the window goes within this
FLAGS = [f for f in screen.FLAGS if not f.startswith("--autoplay-policy")]
EMPTY = '<?xml version="1.0"?>\n<openbox_config xmlns="http://openbox.org/3.4/rc">\n</openbox_config>\n'


def kiosk_output(outputs):
    on = [o for o in outputs if o.get("enabled")]
    for o in on:
        if o["name"].startswith("DSI-"):
            return o["name"]
    for o in on:
        pos = o.get("position") or {}
        if (pos.get("x", 0), pos.get("y", 0)) == (0, 0):
            return o["name"]
    return None


def second_output(outputs):
    kiosk = kiosk_output(outputs)
    if kiosk is None:
        return None
    return next((o["name"] for o in outputs if o.get("enabled") and o["name"] != kiosk), None)


def monitors_heard(asound="/proc/asound"):
    """ALSA cards whose HDMI port has a monitor that takes sound (a valid ELD)."""
    cards = set()
    for eld in Path(asound).glob("card*/eld#*"):
        try:
            m = re.search(r"^eld_version\s+\[0x([0-9a-f]+)\]", eld.read_text(), re.M)
        except OSError:
            continue
        if m and int(m.group(1), 16):
            cards.add(int(eld.parent.name[4:]))
    return cards


def silent_cards(dump, heard):
    """Cards with a monitor heard but no output profile in PipeWire (pw-dump's objects)."""
    out = []
    for o in dump:
        info = o.get("info") or {}
        props = info.get("props") or {}
        if props.get("media.class") != "Audio/Device":
            continue
        try:
            card = int(props.get("api.alsa.card"))
        except (TypeError, ValueError):
            continue
        profiles = (info.get("params") or {}).get("EnumProfile") or []
        if card in heard and not any(str(e.get("name", "")).startswith("output:") for e in profiles):
            out.append(card)
    return sorted(out)


def pw_dump():
    try:
        return json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=10).stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def rule(output):
    return (f"\t{BEGIN}\n\t<windowRules>\n\t\t<windowRule identifier=\"{CLASS}\">\n"
            f"\t\t\t<action name=\"MoveToOutput\" output=\"{output}\"/>\n"
            f"\t\t</windowRule>\n\t</windowRules>\n\t{END}\n")


def without_rule(text):
    out, skip = [], False
    for line in text.splitlines(keepends=True):
        if line.strip() == BEGIN:
            skip = True
        elif line.strip() == END:
            skip = False
        elif not skip:
            out.append(line)
    return "".join(out)


def with_rule(text, output):
    base = without_rule(text) or EMPTY
    at = base.rfind("</openbox_config>")
    if at < 0:
        raise ValueError("rc.xml has no </openbox_config>")
    return base[:at] + rule(output) + base[at:]


def connected(drm_root="/sys/class/drm"):
    names = []
    for status in Path(drm_root).glob("card*-*/status"):
        try:
            if status.read_text().strip() == "connected":
                names.append(status.parent.name.split("-", 1)[1])
        except OSError:
            pass
    return sorted(names)


def argv(home):
    return ["chromium", "--ozone-platform=wayland", f"--class={CLASS}",
            f"--user-data-dir={home}/.cache/{UNIT}", *FLAGS, URL]


def main():
    home = Path.home()
    outputs = json.loads(subprocess.run(["wlr-randr", "--json"], capture_output=True, text=True,
                                        timeout=10, check=True).stdout)
    output = second_output(outputs)
    if output is None:
        print("oasis-screen2: no second screen", file=sys.stderr)
        return 1
    rc = home / ".config" / "labwc" / "rc.xml"
    rc.parent.mkdir(parents=True, exist_ok=True)
    rc.write_text(with_rule(rc.read_text() if rc.exists() else "", output))
    subprocess.run(["labwc", "--reconfigure"], timeout=10)         # LABWC_PID: the user manager has it
    silent = silent_cards(pw_dump(), monitors_heard())
    if silent:
        print(f"oasis-screen2: HDMI card(s) {silent} have a monitor but no sound: restarting wireplumber",
              file=sys.stderr)
        subprocess.run(["systemctl", "--user", "restart", "wireplumber"], timeout=15)
    (home / ".cache").mkdir(exist_ok=True)
    with open(home / ".cache" / f"{UNIT}.log", "w") as log:
        child = subprocess.Popen(argv(home), stdout=log, stderr=subprocess.STDOUT)
        signal.signal(signal.SIGTERM, lambda *_: child.terminate())
        while child.poll() is None:
            time.sleep(POLL_S)
            if len(connected()) < 2:
                child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
