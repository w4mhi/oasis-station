"""The card rules (css/cards.css, CARD STATES, decided 2026-10-01): every
masthead card is a .card whose state is one class; the state colours live in
one section and nowhere else; the clock never takes a state."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "src" / "oasis" / "web"
CSS = (WEB / "css" / "cards.css").read_text()
STATES = ("up", "warn", "down", "absent")


def _section():
    start = CSS.index("CARD STATES")
    return CSS[start:CSS.index("\n\n", CSS.index(".card-badge", start))]


def test_every_masthead_card_is_a_card():
    js = (WEB / "layout" / "cards.js").read_text()
    kinds = {"gps-card", "svc-card", "side-card", "spare-card", "clk-placeholder", "cpu-card"}
    # Class lists as tokens: "gps-card-hdr" is not "gps-card".
    cards = [c for c in re.findall(r'<div class="([^"]*)"', js) if set(c.split()) & kinds]
    # The masthead's are tiles (2026-10-08): one template, its classes given per tile.
    tiles = [c for c in re.findall(r"cls: '([^']*)'", js) if set(c.split()) & kinds]
    assert '<div class="card tile ${cls}"' in js
    assert len(cards) + len(tiles) == 6, (cards, tiles)
    for classes in cards:
        assert "card" in classes.split(), classes


def test_state_colours_live_in_one_section():
    section = _section()
    outside = CSS.replace(section, "")
    for state in STATES:
        # Whole class names: ".card-status" is not ".card" (a "-" is a \b).
        rx = rf"\.(?:card|gps-card|svc-card)(?![\w-])[^{{]*\.{state}(?![\w-])"
        assert re.search(rx, section), state
        assert not re.search(rx, outside), f".{state} card rule outside CARD STATES"
    # Colours are tokens, never literals: the old rgba() copies are gone.
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", section)
    for token in ("--green", "--blue", "--amber", "--red"):
        assert token in section, token


def test_the_painter_sets_one_state_and_never_on_the_clock():
    js = (WEB / "layout" / "status.js").read_text()
    assert "function cardState(" in (WEB / "layout" / "state.js").read_text()
    assert "import { cardState } from './state.js';" in js
    assert "cardState($('gps-card')" in (WEB / "layout" / "gps.js").read_text()
    assert "cardState($('cpu-card')" in js
    assert "cardState($('clk-placeholder')" in (WEB / "layout" / "core.js").read_text()   # CORE's own module
    assert "cardState(card," in js                      # the service cards
    for path in (WEB / "layout").glob("*.js"):
        text = path.read_text()
        assert not re.search(r"clk-card['\"]?\)?\.classList\.(add|toggle)\(['\"](up|warn|down|absent)", text), path.name


def test_the_gps_status_lines_keep_the_classes_that_place_them():
    # gps.js set className on the STATUS line, wiping the class that lifted it,
    # and it sat on top of the RTC line (.46, 2026-10-01).
    for name in ("gps.js", "rtc.js"):
        js = (WEB / "layout" / name).read_text()
        assert not re.search(r"\$\('gps-(status|rtc)'\)\.className\s*=", js), name
    # In the tile's drawer (2026-10-08) the status lines stack in order, not lifted.
    assert ".tile-more :is(.card-status, .cpu-power) { position: static; }" in CSS
