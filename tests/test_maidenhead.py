import pytest

from oasis.common import db, maidenhead


@pytest.mark.parametrize("grid,lat,lon", [
    ("EM73", 33.5, -85.0), ("FN31", 41.5, -73.0), ("FN31pr", 41.7292, -72.7083),
    ("em73xx", 33.9792, -84.0417),
])
def test_grid_to_latlon(grid, lat, lon):
    assert maidenhead.grid_to_latlon(grid) == (lat, lon)


@pytest.mark.parametrize("grid", ["", "ZZ99", "EM7", "EM73x", None])
def test_invalid_grid(grid):
    assert maidenhead.grid_to_latlon(grid) is None


def test_round_trip_from_a_position():
    assert maidenhead.latlon_to_grid(41.7292, -72.7083) == "FN31pr"
    assert maidenhead.latlon_to_grid(91, 0) is None


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(c)
    yield c
    c.close()


def test_setting_the_grid_derives_the_position(conn):
    v = db.set_station_settings(conn, {"grid": "EM73"})
    assert (v["latitude"], v["longitude"]) == (33.5, -85.0)


def test_changing_the_grid_moves_the_position(conn):
    db.set_station_settings(conn, {"grid": "EM73"})
    v = db.set_station_settings(conn, {"grid": "FN31"})
    assert (v["latitude"], v["longitude"]) == (41.5, -73.0)


def test_typed_coordinates_win(conn):
    v = db.set_station_settings(conn, {"grid": "EM73", "latitude": 33.91, "longitude": -83.38})
    assert (v["latitude"], v["longitude"]) == (33.91, -83.38)


def test_a_save_without_the_grid_keeps_typed_coordinates(conn):
    db.set_station_settings(conn, {"grid": "EM73", "latitude": 33.91, "longitude": -83.38})
    v = db.set_station_settings(conn, {"callsign": "N0CALL"})
    assert (v["latitude"], v["longitude"]) == (33.91, -83.38)
