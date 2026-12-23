"""Plugin and panel CSS is layered (CLAUDE.md, CSS uses @layer): unlayered CSS
beats every layered rule whatever its specificity, so one unlayered sheet
overrides the page it lands on (RADIO's did, on the kiosk)."""
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"

# Served at Pat's origin over Bootstrap (unlayered): a layer there would lose to it.
PAT = SRC / "plugins" / "winlink" / "web" / "patui"


def sheets():
    for root in (SRC / "plugins", SRC / "countries", SRC / "web" / "panels"):
        for p in sorted(root.rglob("*.css")):
            if PAT not in p.parents and "vendor" not in p.parts:
                yield p


def test_there_are_sheets_to_check():
    assert len(list(sheets())) > 10


def test_plugin_and_panel_css_is_layered():
    bare = [str(p.relative_to(SRC)) for p in sheets() if "@layer" not in p.read_text()]
    assert bare == []
