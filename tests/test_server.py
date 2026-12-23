import pytest

from oasis.common import db
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    conn.close()
    return tmp_path


@pytest.fixture
def client():
    return create_app().test_client()


def test_index_is_served_with_csp(client):
    r = client.get("/")
    assert r.status_code == 200
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]
    assert r.headers["Cache-Control"] == "no-cache"


@pytest.mark.parametrize("path", [
    "/configuration/core/station.json", "/configuration/core/station.json", "/../pyproject.toml", "/%2e%2e/pyproject.toml",
    "/data/state.db", "/src/oasis/version.json", "/server/app.py", "/__init__.py",
    "/common/db.py",
])
def test_nothing_outside_web_is_reachable(client, path):
    assert client.get(path).status_code == 404


def test_api_is_not_cached(client):
    assert client.get("/api/version").headers["Cache-Control"] == "no-store"


def test_mutating_api_needs_the_oasis_header(client, data):
    assert client.put("/api/station", json={"callsign": "N0CALL"}).status_code == 403
    assert client.put("/api/station", json={"callsign": "N0CALL"}, headers=H).status_code == 200


def test_station_round_trip(client, data):
    r = client.put("/api/station", json={"callsign": "N0CALL", "grid": "EM73"}, headers=H)
    assert r.get_json()["values"]["callsign"] == "N0CALL"
    got = client.get("/api/station").get_json()
    assert got["values"]["grid"] == "EM73" and "callsign" in got["fields"]


def test_invalid_setting_is_400_and_writes_nothing(client, data):
    r = client.put("/api/station", json={"units": "furlongs"}, headers=H)
    assert r.status_code == 400 and r.get_json()["ok"] is False
    assert client.get("/api/station").get_json()["values"]["units"] == "imperial"


def test_missing_data_dir_is_503(client, tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "absent"))
    r = client.get("/api/station")
    assert r.status_code == 503 and "install" in r.get_json()["error"]


def test_unknown_api_is_json_404(client):
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.get_json()["ok"] is False


def test_folder_urls_serve_their_index(client):
    assert client.get("/static/radio-cards/").status_code == 200
    assert client.get("/files/?root=manuals").status_code == 200
    assert client.get("/static/handbook/").status_code == 200


def test_every_nav_page_is_served(client):
    from oasis.common import layout
    for sec in layout.nav():
        for item in sec["items"]:
            assert client.get(item["href"]).status_code == 200, item["href"]


def test_definition_order_survives_json(client, data):
    from oasis.common import station
    assert list(client.get("/api/station").get_json()["fields"]) == list(station.fields())


def test_event_history_is_read_newest_first(client, data):
    conn = db.connect(data / "state.db")
    for i, topic in enumerate(["hardware.present", "state.client", "hardware.absent"]):
        conn.execute("INSERT INTO event (at, topic, source, data) VALUES (?, ?, 'oasis-state', ?)",
                     (f"2026-10-01T10:00:0{i}+00:00", topic, '{"n": %d}' % i))
    conn.close()
    body = client.get("/api/events").get_json()
    assert [e["topic"] for e in body["events"]] == ["hardware.absent", "state.client", "hardware.present"]
    body = client.get("/api/events?family=hardware&limit=1").get_json()
    assert [e["data"] for e in body["events"]] == [{"n": 2}]


def test_the_event_stream_port_is_allowed(client):
    csp = client.get("/").headers["Content-Security-Policy"]
    assert "connect-src 'self' http://*:8087" in csp


def test_a_plugins_stream_port_is_allowed(client):
    # RADIO's spectrum and audio come from the receiver on 8090: blocked, the
    # waterfall stayed empty and nothing played, while every status read healthy.
    connect = next(d for d in client.get("/").headers["Content-Security-Policy"].split("; ")
                   if d.startswith("connect-src"))
    assert "http://*:8090" in connect and "https://*:8090" in connect


def test_the_web_ssh_page_frames_ttyd_with_home_on_screen(client):
    # A kiosk browser has no tabs or back button: ttyd's bare page was a dead end.
    csp = client.get("/").headers["Content-Security-Policy"]
    assert "frame-src 'self' blob: http://*:7681" in csp
    page = client.get("/services/frame/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'class="ph-home" href="/"' in html and 'id="term"' in html
    cards = {c["id"]: c for c in client.get("/api/layout").get_json()["service_cards"]}
    assert (cards["webssh"]["page"], cards["webssh"]["open_port"]) == ("/services/frame/?card=webssh", 7681)
    # GrayWolf's web UI, framed the same way.
    assert (cards["gw"]["page"], cards["gw"]["open_port"]) == ("/services/frame/?card=gw", 8080)
    assert "http://*:8080" in csp


def test_the_favicon_is_served(client):
    r = client.get("/favicon.ico")
    assert r.status_code == 200 and r.mimetype == "image/svg+xml"
