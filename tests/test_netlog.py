import re

import pytest

from oasis.common import db, net_log, paths
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}
PANEL = paths.web_root() / "panels" / "netlog"


def test_normalise_keeps_the_fcc_answer():
    doc = net_log.normalise({"rows": [{"seq": 1, "call": "N0CALL", "fcc": True},
                                      {"seq": 2, "call": "K0XYZ", "fcc": False},
                                      {"seq": 3, "call": "VE7ABC"}]})
    assert [r["fcc"] for r in doc["rows"]] == [True, False, None]


def test_normalise_never_invents_a_coordinate():
    row = net_log.normalise({"rows": [{"seq": 1, "lat": "", "lon": "nan"}]})["rows"][0]
    assert row["lat"] is None and row["lon"] is None


def test_seq_is_lifted_above_the_highest_row():
    assert net_log.normalise({"rows": [{"seq": 7}], "seq": 2})["seq"] == 8


def test_text_is_capped_and_unknown_keys_dropped():
    row = net_log.normalise({"rows": [{"seq": 1, "notes": "x" * 900, "evil": 1}]})["rows"][0]
    assert len(row["notes"]) == net_log.MAX_TEXT and "evil" not in row


def test_garbage_is_a_blank_log():
    assert net_log.normalise("nope") == net_log.blank()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    return create_app().test_client()


def test_api_round_trip(client):
    assert client.get("/api/net-log").get_json()["rows"] == []
    r = client.post("/api/net-log", json={"rows": [{"seq": 1, "call": "N0CALL", "fcc": True}],
                                           "header": {"nn": "ARES"}}, headers=H)
    assert r.get_json()["rows"][0]["call"] == "N0CALL"
    got = client.get("/api/net-log").get_json()
    assert got["header"]["nn"] == "ARES" and got["rows"][0]["fcc"] is True and got["seq"] == 2


def test_api_needs_the_header_and_a_document(client):
    assert client.post("/api/net-log", json={"rows": []}).status_code == 403
    assert client.post("/api/net-log", data="x", headers=H).status_code == 400


# -- the panel's structure ----------------------------------------------------

def _html():
    return (PANEL / "panel.html").read_text()


def test_every_id_is_namespaced():
    ids = re.findall(r'\sid="([^"]+)"', _html())
    assert ids and all(i.startswith("nl-") for i in ids), ids


def test_header_and_empty_row_agree_on_columns():
    html = _html()
    ths = len(re.findall(r"<th\b", html.split("<thead>")[1].split("</thead>")[0]))
    colspan = int(re.search(r'class="nl-empty"', html) and re.search(r'colspan="(\d+)"', html).group(1))
    assert ths == colspan == 11


def test_panel_controls_are_card_buttons():
    html = _html()
    assert 'class="ctl-btn ok" id="nl-log-btn"' in html
    # Closing the net ends it: a negative act, not a dismiss.
    assert 'class="ctl-btn cancel" id="nl-close-btn"' in html


def test_print_is_gated_on_this_panel():
    css = (PANEL / "panel.css").read_text()
    print_block = css[css.index("@media print"):]
    rules = [line for line in print_block.splitlines() if "{" in line and "@media" not in line]
    assert rules and all("body.nl-printing" in r for r in rules)


def test_no_map_engine_is_loaded():
    for path in [PANEL / "panel.js", PANEL / "io.js", paths.web_root() / "index.html"]:
        assert "maplibre" not in path.read_text().lower()


def test_lookup_is_only_used_when_installed():
    js = (PANEL / "panel.js").read_text()
    assert "st.canLookup" in js and "callsign_lookup" in js
