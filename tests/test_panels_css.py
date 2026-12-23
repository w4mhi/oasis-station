"""A panel's CSS never styles its own container's display or position: the
layout owns those (css/layout.css .panel-wrap > .panel, and .panel[hidden]).
An id rule beats the class rule, so once a panel was opened it never hid
again: STATION covered TRAFFIC and NET LOGGER (.46, 2026-10-02); TRAFFIC's
position: relative shrank it to its header the same day."""
import re
from pathlib import Path

PANELS = Path(__file__).resolve().parent.parent / "src" / "oasis" / "web" / "panels"


def test_no_panel_styles_its_own_container():
    bad = []
    for css in sorted(PANELS.glob("*/panel.css")):
        text = re.sub(r"/\*.*?\*/", "", css.read_text(), flags=re.S)
        own = f"#{css.parent.name}-panel"
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            if selector.strip() == own and re.search(r"\b(display|position)\s*:", body):
                bad.append(f"{css.parent.name}: {selector.strip()} {{{body.strip()}}}")
    assert not bad, bad
