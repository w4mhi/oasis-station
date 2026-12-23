"""The traffic map page (plugins/traffic/web/map/): reached from the MAPS group
(framed, NEW WINDOW) while the traffic plugin is installed, modules only, every
module small."""
import re
from pathlib import Path

from oasis.common import features, layout

WEB = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "traffic" / "web"
HREF = "/plugins/traffic/map/"


def _nav_hrefs():
    return [item["href"] for sec in layout.nav() for item in sec["items"]]


def test_the_map_is_a_maps_panel_not_a_page_link(monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"traffic"})
    assert HREF not in _nav_hrefs()                           # SYSOP's link went (2026-10-14): MAPS has it
    assert any(p.get("page") == HREF for p in layout.definition()["panels"])


def test_the_page_runs_modules_only_and_no_inline_handlers():
    for page in (WEB / "map" / "index.html", WEB / "panel" / "panel.html"):
        src = page.read_text()
        assert not re.search(r"\son[a-z]+\s*=", src, re.I), page.name
        for tag in re.findall(r"<script\b[^>]*>", src, re.I):
            assert 'type="module"' in tag and "src=" in tag, tag
        assert not re.search(r"<script\b[^>]*>(?!\s*</script>)", src), page.name


def test_every_map_and_list_module_stays_small():
    for path in sorted((WEB / "map").glob("*.js")) + sorted((WEB / "list").glob("*.js")):
        lines = len(path.read_text().splitlines())
        assert lines <= 400, f"{path.name} has {lines} lines"


def test_the_map_wears_the_lists_bar_and_has_no_drawer():
    # 2026-10-12: the list is the TRAFFIC tab's; the map keeps its bar, whose
    # filters decide what is plotted. Neither page writes the list's markup.
    for page in (WEB / "map" / "index.html", WEB / "panel" / "panel.html"):
        assert "tr-rows" not in page.read_text() and "traffic.col.call" not in page.read_text(), page.name
    assert "from '../workspace.js'" in (WEB / "panel" / "panel.js").read_text()
    assert "from './list/list.js'" in (WEB / "workspace.js").read_text()
    assert "from '../list/list.js'" in (WEB / "map" / "map.js").read_text()
    page = (WEB / "map" / "index.html").read_text()
    assert 'id="tm-bar"' in page and "map-drawer" not in page and "tm-list-btn" not in page
    assert not (WEB / "map" / "drawer.js").exists()
    assert "visible: false" in (WEB / "map" / "map.js").read_text()
    assert "@import url('../list/list.css')" in (WEB / "panel" / "panel.css").read_text()
    assert 'href="../list/list.css"' in (WEB / "map" / "index.html").read_text()
