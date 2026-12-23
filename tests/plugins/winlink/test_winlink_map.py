"""WINLINK on the traffic map: the RMS gateways from Pat's list and the users of
the NEARBY reply the operator applied, only those reported in the last 24 h;
the layers reach the map through the manifest's "map_layers"."""
import json
from datetime import datetime, timezone

import pytest

from oasis.common import features, layout
from oasis.plugins.winlink import data, map_data, routes

# The shape of .46's reply, 2026-10-21, with made-up callsigns and places.
NEARBY = """ List of users nearby N0CALL
 Position: 41-42.50N  072-43.80W  posted at: 10/21/2026 1:08:00 AM
(NOTE: All dates in UTC, distance in nautical miles and bearings true great circle.)

Winlink 2000 Nearby Mobile Users
 (Only the latest report for each call within the past 10 days is listed.

CALL     Dist(nm @ DegT)        POSITION             REPORTED            COMMENT
N0CALL         0.0 @ 180   41-42.50N 072-43.80W  2026/10/21 01:08  
N1CALL         1.9 @ 275   41-42.66N 072-46.52W  2026/10/20 20:34  =20
N2CALL        21.6 @ 332   42-01.80N 072-56.83W  2026/10/20 03:14  Testing a setup
N3CALL       123.7 @ 323   49-11.34S 123-56.87E  2026/10/16 23:07  Moored.
"""
NOW = datetime(2026, 10, 21, 2, 0, tzinfo=timezone.utc)


def test_nearby_is_read_from_its_columns_the_asker_left_out():
    doc = map_data.parse(NEARBY)
    assert doc["asker"] == "N0CALL"
    assert [s["call"] for s in doc["stations"]] == ["N1CALL", "N2CALL", "N3CALL"]
    one, _, far = doc["stations"]
    assert (one["lat"], one["lon"], one["dist_nm"], one["bearing"]) == (41.711, -72.77533, 1.9, 275)
    assert one["comment"] == ""                                  # "=20": a blank, quoted-printable
    assert far["lat"] < 0 < far["lon"]
    assert one["reported"] == "2026-10-20T20:34:00+00:00"


def test_only_the_last_24_hours_go_on_the_map(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    assert map_data.nearby(NOW) is None
    map_data.save_nearby(map_data.parse(NEARBY), "2026-10-21T01:32:00+00:00")
    doc = map_data.nearby(NOW)
    assert [f["properties"]["call"] for f in doc["features"]] == ["N1CALL", "N2CALL"]
    assert (doc["older"], doc["hours"]) == (1, 24)
    assert doc["features"][0]["geometry"]["coordinates"] == [-72.77533, 41.711]


def test_gateways_carry_their_channels_and_bands():
    doc = map_data.gateways_of({"Gateways": [
        {"Callsign": "N0CALL-10", "Latitude": 41.7, "Longitude": -72.7, "HoursSinceStatus": 2,
         "GatewayChannels": [{"Frequency": 145050000, "SupportedModes": "Packet 1200", "OperatingHours": "00-23",
                              "Gridsquare": "FN31pr"},
                             {"Frequency": 7101200, "SupportedModes": "VARA", "OperatingHours": "00-23"}]},
        {"Callsign": "N1CALL-10", "Latitude": 0, "Longitude": 0, "GatewayChannels": []}]})
    assert len(doc["features"]) == 1                             # no position, not drawn
    p = doc["features"][0]["properties"]
    assert (p["call"], p["grid"], p["vhf"], p["hf"]) == ("N0CALL-10", "FN31pr", True, True)
    assert json.loads(p["channels"])[0] == {"mhz": 145.05, "mode": "Packet 1200", "hours": "00-23"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"winlink", "traffic"})
    from oasis.common import db
    from oasis.server.app import create_app
    db.connect(tmp_path / "state.db").close()
    return create_app().test_client()


def test_the_map_routes_say_when_there_is_nothing(app, tmp_path, monkeypatch):
    monkeypatch.setattr(data, "rmslist_path", lambda home=None: tmp_path / "none.json")
    assert app.get("/api/winlink/map/gateways").get_json()["code"] == "winlink.no_rmslist"
    assert app.get("/api/winlink/map/nearby").get_json()["code"] == "winlink.no_nearby"
    (tmp_path / "rms.json").write_text(json.dumps({"Gateways": [
        {"Callsign": "N0CALL-10", "Latitude": 1.0, "Longitude": 2.0, "GatewayChannels": []}]}))
    monkeypatch.setattr(data, "rmslist_path", lambda home=None: tmp_path / "rms.json")
    assert len(app.get("/api/winlink/map/gateways").get_json()["features"]) == 1


def test_the_layers_are_declared_and_listed(app):
    layers = app.get("/api/maps/layers").get_json()["layers"]
    assert [(x["plugin"], x["id"]) for x in layers] == [("winlink", "gateways"), ("winlink", "nearby")]
    assert layout.map_layers() == layers
    for x in layers:
        assert (features.folder("winlink") / "web" / x["module"].split("/plugins/winlink/")[1]).is_file()
