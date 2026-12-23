"""Install and remove the kiosk: Chromium full screen on the station's own
display at /plugins/kiosk/, started with the desktop session (common/screen.py,
shared with the Web Dashboard). Run as root by the worker. Remove also takes the
second screen's window rule out of labwc's rc.xml (screen2.py)."""
import pwd
from pathlib import Path

from oasis.common import screen
from oasis.plugins.kiosk import screen2

URL = "http://localhost:8083/plugins/kiosk/"
SCREEN = screen.Screen("kiosk", URL, "kiosk")
LAUNCHER = SCREEN.launcher_path
BEGIN, END = SCREEN.begin, SCREEN.end
launcher = SCREEN.launcher
with_block = SCREEN.with_block
without_block = SCREEN.without_block
install = SCREEN.install
refresh = SCREEN.refresh


def strip_screen2_rule(home):
    rc = Path(home) / ".config" / "labwc" / "rc.xml"
    if rc.exists() and screen2.BEGIN in rc.read_text():
        rc.write_text(screen2.without_rule(rc.read_text()))


def remove(ctx):
    SCREEN.remove(ctx)
    user = (getattr(ctx, "payload", {}) or {}).get("user")
    if user and not ctx.dry_run:
        strip_screen2_rule(pwd.getpwnam(user).pw_dir)
