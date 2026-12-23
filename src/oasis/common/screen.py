"""The station's own screen: one OASIS page in Chromium, full screen, started
with the operator's desktop session. The kiosk and the Web Dashboard features
each make one (their name keeps the launcher, the log and the autostart apart);
they are not with each other, so the screen shows one page. Run as root by the
worker.

  - /usr/local/bin/oasis-<name> (root's): waits for oasis-web, sets the session's
    default speaker to 100 % (the screen's own knob then has the range), puts a
    labwc rule for its window in rc.xml when there is a built-in panel, then
    Chromium on its own profile (a browser already open on the default one would
    take the page, and its window would not carry our class), with the kiosk flags, the autoplay one included (Jenny speaks on a
    screen nobody has touched).
  - Exactly one autostart for the operator's session (Pi OS Trixie's labwc
    honours both its own autostart and XDG's, and a page written to both came
    up twice): the line in ~/.config/labwc/autostart between OASIS's markers
    when the desktop is labwc, else ~/.config/autostart/oasis-<name>.desktop.

Nothing is started here: the page comes up at the next login (or run the
launcher from the desktop). Remove takes both away.
"""
import os
import pwd
from pathlib import Path

FLAGS = [
    "--kiosk", "--noerrdialogs", "--disable-infobars", "--password-store=basic",
    "--autoplay-policy=no-user-gesture-required", "--touch-events=enabled",
    "--overscroll-history-navigation=0", "--disable-pinch", "--check-for-update-interval=31536000",
    "--disable-background-networking", "--disable-component-update", "--disable-sync",
    "--disable-domain-reliability", "--disable-breakpad",
    "--use-gl=angle", "--enable-gpu-rasterization", "--ignore-gpu-blocklist", "--disable-smooth-scrolling",
]


def labwc(home):
    """Whether the operator's desktop is labwc (its config folder, or labwc installed)."""
    return (Path(home) / ".config" / "labwc").is_dir() or Path("/usr/bin/labwc").exists()


def _write_as(path, text, user):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    pw = pwd.getpwnam(user)
    for p in (path, path.parent):
        os.chown(p, pw.pw_uid, pw.pw_gid)


class Screen:
    def __init__(self, name, url, label):
        self.name, self.url, self.label = name, url, label
        self.launcher_path = f"/usr/local/bin/oasis-{name}"
        self.log = f".cache/oasis-{name}.log"                     # in the operator's home
        self.begin = f"# >>> OASIS {label} (the {name} plugin; remove the plugin to remove it)"
        self.end = f"# <<< OASIS {label}"
        self.window = f"oasis-{name}"                                # Chromium's --class, labwc's identifier
        self.rc_begin = f"<!-- >>> OASIS {label} window (the {name} plugin; remove the plugin to remove it) -->"
        self.rc_end = f"<!-- <<< OASIS {label} window -->"

    def launcher(self):
        return f"""#!/bin/sh
# Written by the OASIS {self.name} plugin (oasis/common/screen.py); remove the plugin to remove it.
# Waits for the station's web server, then shows {self.url} full screen.
# Chromium's output goes to {self.log}, replaced at each start, with what it
# started with; each line carries the seconds since boot too (the wall clock of
# a Pi with no clock battery jumps when chrony sets it, uptime never does).
LOG="$HOME/{self.log}"
up() {{ echo "$(date -Is) up $(cut -d' ' -f1 /proc/uptime)s"; }}
mkdir -p "$(dirname "$LOG")"
echo "$(up) session=$XDG_SESSION_TYPE wayland=$WAYLAND_DISPLAY display=$DISPLAY" > "$LOG"
for i in $(seq 1 60); do
  curl -fs -m 3 -o /dev/null http://localhost:8083/api/version && break    # -m: a server still starting never holds a try
  sleep 2
done
echo "$(up) web server answered after $i look(s)" >> "$LOG"
wpctl set-volume @DEFAULT_AUDIO_SINK@ 1.0 2>/dev/null || true
{self.placement()}
exec chromium --class={self.window} --user-data-dir="$HOME/.cache/{self.window}" {' '.join(FLAGS)} {self.url} >> "$LOG" 2>&1
"""

    def placement(self):
        """Shell: a built-in panel (DSI) is this screen's. A monitor present at boot
        takes the desktop's first place, so a labwc rule puts our window on the panel;
        no panel, no rule (the window opens on the first screen)."""
        return f"""RC="$HOME/.config/labwc/rc.xml"
PANEL=""
for s in /sys/class/drm/card*-DSI-*/status; do
  [ "$(cat "$s" 2>/dev/null)" = connected ] && PANEL=$(basename "$(dirname "$s")" | cut -d- -f2-) && break
done
if [ -n "$PANEL" ] || grep -qF '{self.rc_begin}' "$RC" 2>/dev/null; then
  mkdir -p "$(dirname "$RC")"
  [ -f "$RC" ] || printf '%s\\n' '<?xml version="1.0"?>' '<openbox_config xmlns="http://openbox.org/3.4/rc">' '</openbox_config>' > "$RC"
  awk -v out="$PANEL" -v b='{self.rc_begin}' -v e='{self.rc_end}' -v id='{self.window}' '
    index($0, b) {{ skip = 1; next }}
    index($0, e) {{ skip = 0; next }}
    skip {{ next }}
    /<\\/openbox_config>/ && out != "" {{
      print "\\t" b; print "\\t<windowRules>"; print "\\t\\t<windowRule identifier=\\"" id "\\">"
      print "\\t\\t\\t<action name=\\"MoveToOutput\\" output=\\"" out "\\"/>"
      print "\\t\\t</windowRule>"; print "\\t</windowRules>"; print "\\t" e
    }}
    {{ print }}' "$RC" > "$RC.oasis" && mv "$RC.oasis" "$RC"
  echo "$(up) built-in panel: ${{PANEL:-none}}" >> "$LOG"
  if [ -n "$LABWC_PID" ]; then labwc --reconfigure; fi
fi"""

    def desktop_entry(self):
        return f"""[Desktop Entry]
Type=Application
Name=OASIS {self.label}
Comment=Written by the OASIS {self.name} plugin; remove the plugin to remove it.
Exec={self.launcher_path}
X-GNOME-Autostart-enabled=true
"""

    def with_block(self, text, line):
        """text with this screen's block (begin, line, end) in place of any earlier one."""
        return self.without_block(text).rstrip("\n") + ("\n" if text.strip() else "") + f"{self.begin}\n{line}\n{self.end}\n"

    def without_block(self, text):
        out, skip = [], False
        for row in text.splitlines():
            if row == self.begin:
                skip = True
            elif row == self.end:
                skip = False
            elif not skip:
                out.append(row)
        return "\n".join(out) + ("\n" if out else "")

    def without_rule(self, text):
        """rc.xml without this screen's window rule."""
        out, skip = [], False
        for line in text.splitlines(keepends=True):
            if line.strip() == self.rc_begin:
                skip = True
            elif line.strip() == self.rc_end:
                skip = False
            elif not skip:
                out.append(line)
        return "".join(out)

    def _places(self, user):
        home = Path(pwd.getpwnam(user).pw_dir)
        return home, home / ".config" / "labwc" / "autostart", home / ".config" / "autostart" / f"oasis-{self.name}.desktop"

    def install(self, ctx):
        user = (getattr(ctx, "payload", {}) or {}).get("user")
        if not user:
            ctx.step(f"the {self.label}", ok=False, error="no operator to start it for")
            raise RuntimeError("no user")
        self.refresh(ctx)
        home, autostart, xdg = self._places(user)
        if ctx.dry_run:
            return ctx.step(f"the {self.label} at {self.url} (dry run)")
        if labwc(home):
            _write_as(autostart, self.with_block(autostart.read_text() if autostart.exists() else "",
                                                 f"{self.launcher_path} &"), user)
            xdg.unlink(missing_ok=True)
            where = str(autostart)
        else:
            _write_as(xdg, self.desktop_entry(), user)
            where = str(xdg)
        return ctx.step(f"the {self.label} starts with the desktop ({where}): log in again, "
                        f"or run {os.path.basename(self.launcher_path)}")

    def refresh(self, ctx):
        """The root-owned launcher as this version writes it (after an update)."""
        ctx.write_root_file(self.launcher_path, self.launcher(), 0o755)
        return ctx.step(f"the {self.label}'s launcher")

    def remove(self, ctx):
        user = (getattr(ctx, "payload", {}) or {}).get("user")
        ctx.remove_file(self.launcher_path)
        if user and not ctx.dry_run:
            home, autostart, xdg = self._places(user)
            if autostart.exists():
                autostart.write_text(self.without_block(autostart.read_text()))
            xdg.unlink(missing_ok=True)
            rc = home / ".config" / "labwc" / "rc.xml"
            if rc.exists() and self.rc_begin in rc.read_text():
                rc.write_text(self.without_rule(rc.read_text()))
        ctx.step(f"the {self.label} removed: it no longer starts with the desktop")
