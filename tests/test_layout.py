"""The index layout: structure, registry, and the rules that keep it small."""
import re
from pathlib import Path

import pytest

from oasis.common import layout, paths
from oasis.server.app import create_app

WEB = paths.web_root()

# Line budgets. Raising one is a recorded decision, not drift: old oasis's
# index.html doubled from 5,664 to 11,144 lines in 13 days.
BUDGETS = {
    "index.html": 120,
    "layout/*.js": 150,
    "panels/*/panel.js": 800,
    "panels/*/panel.html": 300,
}


def _html_files():
    return sorted(p for p in WEB.rglob("*.html"))


def test_html_has_no_inline_handlers():
    pattern = re.compile(r"\son[a-z]+\s*=", re.I)
    for path in _html_files():
        for n, line in enumerate(path.read_text().splitlines(), 1):
            assert not pattern.search(line), f"{path.relative_to(WEB)}:{n} inline handler"


def test_html_has_no_inline_or_classic_scripts():
    for path in _html_files():
        src = path.read_text()
        for tag in re.findall(r"<script\b[^>]*>", src, re.I):
            assert 'type="module"' in tag and "src=" in tag, f"{path.relative_to(WEB)}: {tag}"
        assert not re.search(r"<script\b[^>]*>(?!\s*</script>)", src), f"{path.relative_to(WEB)}: inline script body"


@pytest.mark.parametrize("pattern,limit", BUDGETS.items())
def test_size_ratchet(pattern, limit):
    for path in WEB.glob(pattern):
        lines = len(path.read_text().splitlines())
        assert lines <= limit, f"{path.relative_to(WEB)} has {lines} lines; budget {limit}"


def test_every_panel_folder_is_registered_and_complete():
    known = {p["id"] for p in layout.definition()["panels"]}
    panels_dir = WEB / "panels"
    for folder in (panels_dir.iterdir() if panels_dir.is_dir() else []):
        if folder.is_dir():
            assert folder.name in known, f"panels/{folder.name} is not in layout.json"
            assert (folder / "panel.js").is_file() and (folder / "panel.html").is_file(), folder.name


def test_panels_are_shown_only_when_present(tmp_path, monkeypatch):
    shown = {p["id"] for p in layout.panels()}
    for p in layout.definition()["panels"]:
        present = (WEB / "panels" / p["id"] / "panel.js").is_file()
        assert (p["id"] in shown) == present


def test_nav_items_point_at_existing_pages():
    for sec in layout.nav():
        for item in sec["items"]:
            assert layout._page_exists(item["href"]), item["href"]


def test_masthead_has_warnings_placeholder():
    # System Health is a card of the first row; DATA is that row's last, before the services (2026-10-12).
    js = (WEB / "layout" / "cards.js").read_text()
    assert re.search(r'id="masthead-warnings">\$\{esc\(t\(\'layout.warnings.placeholder\'\)\)\}', js)
    assert "assign() + network() + warnings() + data() + serviceCards.map(serviceCard)" in js
    # The services' row: Web SSH last (the corner an announcement may cover).
    assert [c["id"] for c in layout.definition()["service_cards"]] == ["wlrf", "rmsgw", "gw", "feed", "adsb", "nwr", "webssh"]
    assert 'id="masthead-items"' in js                     # the plugins' items: the network tile's first line


def test_api_layout():
    body = create_app().test_client().get("/api/layout").get_json()
    assert body["ok"] and isinstance(body["panels"], list) and isinstance(body["nav"], list)
    ids = [p["id"] for p in body["panels"]]
    assert body["default_panel"] in ids or (not ids and body["default_panel"] is None)


def test_css_is_layered():
    for path in (WEB / "css").glob("*.css"):
        if path.name == "fonts.css":                               # font faces only: nothing to layer
            continue
        if path.name == "buttons.css":                             # imported INTO common (2.278.36)
            assert "@import url('/css/buttons.css') layer(common);" in (WEB / "css" / "common.css").read_text()
            continue
        assert "@layer common" in path.read_text(), path.name


def test_a_side_column_is_benchs_traffics_and_radios():
    # 2026-10-08: BENCH's run, best and saved sweeps are a column in its panel, no
    # longer an overlay over the links. 2026-10-12: TRAFFIC's scope is one too,
    # and RADIO's memories.
    entries = {p["id"]: p for p in layout.definition()["panels"]}
    assert [pid for pid, p in entries.items() if p.get("side")] == ["traffic", "sigint", "radio", "bench"]
    assert not any("overlay" in p for p in entries.values())
    assert '"side"' in layout.definition()["_comment"]


def test_the_side_flag_reaches_the_page(monkeypatch):
    doc = {"panels": [{"id": "x", "side": True}], "default_panel": "x", "nav": []}
    monkeypatch.setattr(layout, "definition", lambda: doc)
    monkeypatch.setattr(layout, "plugin_panels", lambda: {"x": "/plugins/x/panel/"})
    assert layout.panels()[0]["side"] is True


def test_every_panel_is_in_exactly_one_group_of_the_rail():
    # 2026-10-12, the maintainer's groups: on the air, messages, maps, station;
    # 2026-10-14 STATION's became SYSOP's, with Setup's link.
    doc = layout.definition()
    assert [g["id"] for g in doc["groups"]] == ["air", "messages", "maps", "sysop"]
    grouped = [pid for g in doc["groups"] for pid in g["panels"]]
    assert sorted(grouped) == sorted(p["id"] for p in doc["panels"])            # none left out, none twice
    by = {g["id"]: g["panels"] for g in doc["groups"]}
    assert by["air"] == ["traffic", "sigint", "radio", "netlog", "survey"] and by["maps"] == ["map", "satellites"]
    assert by["messages"][:2] == ["winlink", "weather"] and by["sysop"] == ["setup", "station", "bench", "diag", "syslog"]
    assert [k["href"] for g in doc["groups"] for k in g.get("links", [])] == []      # Setup is a panel (2.206)
    assert "sysop" not in [s["key"] for s in doc["nav"]]                        # one SYSOP: the group
    # The rail is at the left and holds both; the tab row and the right rail are gone.
    index = (WEB / "index.html").read_text()
    assert 'id="rail-groups"' in index and 'id="rail-pages"' in index and 'id="drawer"' in index
    assert "section-hdr-titles" not in index


def test_a_group_offers_only_the_panels_shown_and_goes_when_it_has_none(monkeypatch):
    doc = {"panels": [{"id": "a"}, {"id": "b"}, {"id": "c"}], "default_panel": "a", "nav": [], "service_cards": [],
           "groups": [{"id": "air", "panels": ["a", "b"]}, {"id": "maps", "panels": ["c"]}]}
    monkeypatch.setattr(layout, "definition", lambda: doc)
    monkeypatch.setattr(layout, "plugin_panels", lambda: {"a": "/plugins/a/panel/", "b": "/plugins/b/panel/"})
    groups = layout.document()["groups"]
    assert [(g["id"], g["panels"]) for g in groups] == [("air", ["a", "b"])]     # c is not installed: no MAPS
    assert groups[0]["title"] == "ON AIR"


def test_the_panel_tabs_in_their_order():
    # 2026-10-08: TRAFFIC first and the default. (The tabs moved into the rail's
    # drawers on 2026-10-12; a group's own list gives their order there.)
    entries = layout.definition()["panels"]
    assert [p["id"] for p in entries] == ["traffic", "sigint", "radio", "weather", "winlink", "netlog", "survey", "setup", "station", "syslog",
                                          "bench", "map", "satellites", "diag"]
    # Page panels live only while selected.
    assert {p["id"]: p["page"] for p in entries if p.get("page")} == {
        "map": "/plugins/traffic/map/", "satellites": "/plugins/satellites/map/"}
    assert not [p for p in entries if "place" in p]
    assert layout.definition()["default_panel"] == "traffic"
    assert 'id="panel-tabs"' in (WEB / "index.html").read_text()


def test_a_whole_page_is_offered_only_while_it_is_there(monkeypatch):
    doc = {"panels": [{"id": "map", "place": "workspace", "page": "/plugins/traffic/map/"},
                      {"id": "satellites", "place": "workspace", "page": "/plugins/satellites/map/"}],
           "default_panel": "satellites", "nav": [], "service_cards": []}
    monkeypatch.setattr(layout, "definition", lambda: doc)
    monkeypatch.setattr(layout, "_page_exists", lambda href: href == "/plugins/traffic/map/")
    assert [p["id"] for p in layout.panels()] == ["map"]
    assert layout.document()["default_panel"] == "map"           # the default not offered: the first chosen


def test_bench_alone_takes_the_whole_board():
    # Decided with the maintainer, 2026-10-08: a measurement session takes the board,
    # never the masthead; CLOSE waits for STOP during a run (layout/full.js).
    entries = layout.definition()["panels"]
    assert [p["id"] for p in entries if p.get("full")] == ["bench"]
    full = (WEB / "layout" / "full.js").read_text()
    assert "oasis:busy" in full and "st.busy[st.id]" in full
    bench = (WEB.parent / "plugins" / "bench" / "web" / "panel" / "panel.js").read_text()
    assert "new CustomEvent('oasis:busy', { detail: { panel: 'bench', busy: !!(v && isLive(v)) } })" in bench


def test_no_id_twice_in_a_panel():
    """A panel's markup names each id once: its code finds the first, and a second
    one silently stops updating (WINLINK's header box and its status line, 2.196.0)."""
    src = WEB.parent
    for path in sorted([*src.glob('web/panels/*/panel.html'), *src.glob('plugins/*/web/panel/panel.html')]):
        ids = re.findall(r'\bid="([^"]+)"', path.read_text())
        twice = sorted({i for i in ids if ids.count(i) > 1})
        assert not twice, f"{path}: {twice}"


def test_traffic_shows_only_while_something_lists_stations(monkeypatch):
    # .17, 2026-10-19: NWR pulls the traffic bus in, but TRAFFIC has nothing to list without APRS or ADS-B.
    doc = {"panels": [{"id": "traffic", "when": "stations_heard"}, {"id": "netlog"}], "default_panel": "traffic",
           "first_run_panel": "netlog", "nav": [], "service_cards": []}
    monkeypatch.setattr(layout, "definition", lambda: doc)
    monkeypatch.setattr(layout, "plugin_panels", lambda: {"traffic": "/plugins/traffic/panel/"})
    monkeypatch.setattr(layout, "capabilities", lambda: ["traffic"])
    assert [p["id"] for p in layout.panels()] == ["netlog"]
    monkeypatch.setattr(layout, "capabilities", lambda: ["traffic", "stations_heard"])
    assert [p["id"] for p in layout.panels()] == ["traffic", "netlog"]
    from oasis.common import features
    for pid in ("aprs", "adsb"):
        assert "stations_heard" in features.manifests()[pid]["capabilities"]
    assert "stations_heard" not in features.manifests()["nwr"].get("capabilities", [])


def test_a_station_with_nothing_installed_opens_on_setup(monkeypatch):
    from oasis.common import features
    monkeypatch.setattr(features, "installed_now", lambda: {"base", "webssh"})
    doc = layout.document()
    assert doc["first_run"] is True and doc["default_panel"] == "setup"
    monkeypatch.setattr(features, "installed_now", lambda: {"base", "radio", "receiver", "rtl_sdr"})
    doc = layout.document()
    assert doc["first_run"] is False and doc["default_panel"] != "setup"
    assert layout.definition()["first_run_panel"] == "setup"
    assert "!firstRun && ids.includes(remembered)" in (WEB / "layout" / "panels.js").read_text()
