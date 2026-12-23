"""The kiosk's layout choice in oasis-web (plugins/kiosk/routes.py, layout.py)."""
import pytest

from oasis.common import features
from oasis.plugins.kiosk import layout
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

WRITE = {OASIS_REQUEST_HEADER: "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"kiosk"})
    return create_app().test_client()


def test_auto_until_chosen(client):
    assert client.get("/api/kiosk/layout").get_json() == {"ok": True, "auto": True, "flags": None}


def test_a_choice_is_kept_and_published_for_the_kiosk(client, monkeypatch):
    from oasis.plugins.kiosk import routes
    sent = []
    monkeypatch.setattr(routes.client, "publish", lambda topic, data, **_: sent.append((topic, data)) or True)
    r = client.put("/api/kiosk/layout", json={"auto": False, "flags": "10111"}, headers=WRITE)
    assert r.get_json() == {"ok": True, "auto": False, "flags": "10111"}
    assert client.get("/api/kiosk/layout").get_json() == {"ok": True, "auto": False, "flags": "10111"}
    assert client.put("/api/kiosk/layout", json={"auto": True}, headers=WRITE).get_json() == {"ok": True, "auto": True, "flags": None}
    assert sent == [("kiosk.layout", {"auto": False, "flags": "10111"}), ("kiosk.layout", {"auto": True, "flags": None})]


@pytest.mark.parametrize("body", [{}, {"auto": "yes"}, {"auto": False}, {"auto": False, "flags": "1011"},
                                  {"auto": False, "flags": "10112"}, {"auto": False, "flags": 10111}, []])
def test_a_wrong_layout_is_refused(client, body):
    r = client.put("/api/kiosk/layout", json=body, headers=WRITE)
    assert r.status_code == 400 and r.get_json()["code"] == "kiosk.bad_layout"


def test_without_the_request_header_nothing_changes(client):
    assert client.put("/api/kiosk/layout", json={"auto": False, "flags": "10111"}).status_code in (400, 403)
    assert client.get("/api/kiosk/layout").get_json()["auto"] is True


def test_ads_b_without_aprs_is_kept_as_chosen_but_means_nothing(tmp_path):
    # The kiosk's rule (core/layout.js): the flag is stored as ticked; the board ignores it.
    path = tmp_path / "layout.json"
    assert layout.save({"auto": False, "flags": "01111"}, path) == {"auto": False, "flags": "01111"}
    assert layout.load(path) == {"auto": False, "flags": "01111"}


def test_a_broken_file_reads_as_auto(tmp_path):
    path = tmp_path / "layout.json"
    path.write_text("{not json")
    assert layout.load(path) == {"auto": True, "flags": None}


def test_the_put_is_masters():
    import json
    from pathlib import Path
    m = json.loads((Path(layout.__file__).parent / "manifest.json").read_text())
    assert m["access"]["PUT /api/kiosk/layout"] == "master"
    assert "kiosk.layout" in m["publishes"]["retained"]
