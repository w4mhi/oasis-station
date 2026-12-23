"""Install and remove the Web Dashboard on the station's own screen: Chromium
full screen at the dashboard, started with the desktop session
(common/screen.py, shared with the kiosk). Run as root by the worker."""
from oasis.common import screen

URL = "http://localhost:8083/"
SCREEN = screen.Screen("dashboard", URL, "Web Dashboard")
install = SCREEN.install
refresh = SCREEN.refresh
remove = SCREEN.remove
