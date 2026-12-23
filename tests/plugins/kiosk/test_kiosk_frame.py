"""The kiosk's frame (spec D8, D9, D15): seven slots in the agreed order (MONITOR
two wide, WEATHER where PAGES was, the maintainer 2026-10-24; APRS and NETWORK swapped
2026-10-25), one folder per card, each card module honouring the contract kiosk.js relies on.
Cards land one at a time (the maintainer, 2026-10-24): kiosk.js mounts those
already built, in slot order, and every built card is mounted."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "kiosk" / "web"
ORDER = ["time", "aprs", "monitor", "network", "adsb", "satellites", "weather"]


def built():
    return sorted((p.parent.name for p in (WEB / "cards").glob("*/card.js")), key=ORDER.index)


def test_the_frame_has_the_seven_slots_in_order():
    html = (WEB / "index.html").read_text()
    assert re.findall(r'data-card="([a-z]+)"', html) == ORDER


def test_kiosk_js_mounts_every_built_card_in_slot_order():
    js = (WEB / "kiosk.js").read_text()
    imported = [folder for _, folder in re.findall(r"import \* as (\w+) from './cards/(\w+)/card\.js'", js)]
    assert imported == built()
    names = re.search(r"const CARDS = \[([^\]]*)\]", js).group(1)
    assert [n.strip() for n in names.split(",")] == imported


def test_every_card_is_its_own_module():
    assert built(), "no card yet"
    for card in built():
        js = (WEB / "cards" / card / "card.js").read_text()
        assert f"export const id = '{card}';" in js, card
        for name in ("export const topics", "export function mount", "export function update"):
            assert name in js, (card, name)


def test_the_old_kiosk_is_gone():
    for old in ("buttons.js", "fold.js", "model.js", "overlay.js", "sats.js", "traffic.js"):
        assert not (WEB / old).exists(), old


def test_the_board_is_laid_by_the_layout_engine():
    js = (WEB / "kiosk.js").read_text()
    assert "from './core/layout.js'" in js
    assert "subscribe('state.plugins'" in js
    css = (WEB / "kiosk.css").read_text()
    assert "repeat(var(--k-cols, 4), 1fr)" in css and "repeat(6, 1fr)" in css
    assert 'grid-column: span 2' not in css            # MONITOR's place comes from the engine now


def test_the_stack_has_a_shape():
    js = (WEB / "cards" / "weather" / "card.js").read_text()
    assert "export function shape(" in js


def test_the_board_follows_the_operators_choice():
    js = (WEB / "kiosk.js").read_text()
    assert "subscribe('kiosk.layout'" in js
    assert "'/api/kiosk/layout'" in js


def test_layout_opens_on_the_kiosk():
    # LAYOUT is a key in control mode (2026-10-29), no longer in the bar.
    html = (WEB / "index.html").read_text()
    view = (WEB / "core" / "control-view.js").read_text()
    assert 'id="k-layout"' not in html and '/plugins/kiosk/setup.css' in html
    assert 'data-act="layout"' in view and "t('kiosk.layout.open')" in view
    assert (WEB / "views" / "layout" / "view.js").exists() and "views/layout/view.js" in view


def test_the_opener_is_in_times_corner_and_the_speaker_a_lamp_in_the_bar():
    html = (WEB / "index.html").read_text()
    time = (WEB / "cards" / "time" / "card.js").read_text()
    assert html.index('id="k-items"') < html.index('id="k-live"')
    assert 'id="k-opener"' in time and 'id="k-items"' not in time
    js = (WEB / "kiosk.js").read_text()
    assert "installControl()" in js and "control.tick(now)" in js
