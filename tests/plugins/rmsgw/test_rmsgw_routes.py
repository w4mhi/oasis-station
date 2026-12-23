"""The gateway's settings over HTTP (plugins/rmsgw/routes.py): the password
is written and never read back; a bad value is refused by its field."""
import pytest

from oasis.common import db, features
from oasis.plugins.rmsgw import settings
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.set_station_settings(conn, {"callsign": "n0call", "grid": "AA00aa"})
    conn.close()
    monkeypatch.setattr(features, "installed_now", lambda: {"rmsgw", "ax25"})
    return create_app().test_client()


def test_the_password_is_saved_and_never_shown(app):
    d = app.get("/api/rmsgw/settings").get_json()
    assert d["password_set"] is False and "password" not in d["settings"]
    assert d["station"] == {"callsign": "N0CALL", "grid": "AA00aa"} and d["settings"]["callsign"] == ""
    d = app.put("/api/rmsgw/settings", json={"callsign": "n0call-10", "password": "s3cret", "power": 25}, headers=H).get_json()
    assert d["password_set"] is True and d["settings"]["callsign"] == "N0CALL-10" and d["settings"]["power"] == 25
    assert "s3cret" not in app.get("/api/rmsgw/settings").get_data(as_text=True)


def test_an_empty_password_keeps_the_one_stored(app):
    app.put("/api/rmsgw/settings", json={"password": "s3cret"}, headers=H)
    assert app.put("/api/rmsgw/settings", json={"password": "", "city": "X"}, headers=H).get_json()["password_set"]
    assert settings.load()["password"] == "s3cret"


def test_a_bad_value_is_refused_by_its_field_and_nothing_stored(app):
    r = app.put("/api/rmsgw/settings", json={"callsign": "N0CALL/P", "city": "X"}, headers=H)
    assert r.status_code == 400 and r.get_json()["field"] == "callsign"
    assert "AX.25" in r.get_json()["error"]
    assert settings.load()["city"] == ""
    assert app.put("/api/rmsgw/settings", data="nope", headers=H).status_code == 400


def test_a_write_without_the_header_is_refused(app):
    assert app.put("/api/rmsgw/settings", json={"city": "X"}).status_code != 200
