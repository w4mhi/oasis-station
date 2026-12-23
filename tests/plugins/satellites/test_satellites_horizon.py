"""The horizon mask (plugins/satellites/horizon.py): the terrain tiles' PNG,
the skyline's geometry, and the mask a ridge makes."""
import math
import struct
import urllib.error
import zlib

import pytest

from oasis.plugins.satellites import horizon


def _png(rows, filters):
    """An 8-bit RGB PNG of rows (bytes), each row written with its filter."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    w, h = len(rows[0]) // 3, len(rows)
    raw, prev = bytearray(), bytes(len(rows[0]))
    for row, f in zip(rows, filters):
        out = bytearray()
        for i, x in enumerate(row):
            a = row[i - 3] if i >= 3 else 0
            b = prev[i]
            c = prev[i - 3] if i >= 3 else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            pred = (0, a, b, (a + b) >> 1, a if pa <= pb and pa <= pc else b if pb <= pc else c)[f]
            out.append((x - pred) & 255)
        raw += bytes([f]) + out
        prev = row
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


def test_every_png_filter_decodes_back():
    rows = [bytes((x * 37 + y * 11 + k) & 255 for x in range(8) for k in range(3)) for y in range(5)]
    w, h, got = horizon.decode_png(_png(rows, [0, 1, 2, 3, 4]))
    assert (w, h) == (8, 5) and got == rows
    with pytest.raises(ValueError):
        horizon.decode_png(b"not a png")


def test_a_terrarium_pixel_is_metres():
    assert horizon.terrarium(128, 0, 0) == 0
    assert horizon.terrarium(128, 100, 128) == 100.5
    assert horizon.terrarium(127, 156, 0) == -100


def test_the_angle_takes_off_the_curve_and_refraction():
    assert horizon.angle(1000, 5000) == pytest.approx(math.degrees(math.atan(998.5 / 5000)), abs=0.01)
    # Flat ground 50 km away sits below the eye: about 0.17 degree with 4/3 Earth.
    assert horizon.angle(0, 50000) == pytest.approx(-0.169, abs=0.005)


class Ridge:
    """Flat ground at 50 m; a 1050 m ridge from 5 to 6 km east of the station."""

    def __init__(self, lat, lon):
        self.lat, self.lon = lat, lon

    def height(self, lat, lon, z):
        east = math.radians(lon - self.lon) * horizon.EARTH_M * math.cos(math.radians(self.lat))
        north = math.radians(lat - self.lat) * horizon.EARTH_M
        return 1050.0 if 5000 <= east <= 6000 and abs(north) < 3000 else 50.0


def test_a_ridge_to_the_east_rises_in_the_mask_and_nowhere_else():
    doc = horizon.build(41.7, -72.7, Ridge(41.7, -72.7))
    assert doc["step"] == 2 and len(doc["mask"]) == 180 and doc["ground_m"] == 50.0
    east = doc["mask"][90 // 2]
    assert east == pytest.approx(math.degrees(math.atan(998 / 5000)), abs=0.5) and doc["dist_km"][45] == pytest.approx(5.0, abs=0.2)
    assert doc["mask"][270 // 2] <= 0 and doc["mask"][0] <= 0        # open: the flat ground just under the antenna


def test_the_floor_is_the_skyline_or_the_minimum_the_higher():
    doc = {"step": 2, "mask": [0.0] * 180}
    doc["mask"][45], doc["mask"][46] = 8.0, 6.0                        # 90 and 92 degrees
    assert horizon.at(doc, 91) == pytest.approx(7.0)
    assert horizon.at(doc, 451) == pytest.approx(7.0)                  # round the circle
    assert horizon.at(None, 91) == 0.0
    assert horizon.floor(doc, 90, 3.0) == 8.0 and horizon.floor(doc, 200, 3.0) == 3.0


def test_a_mask_belongs_to_where_it_was_built():
    doc = {"lat": 41.7, "lon": -72.7}
    assert not horizon.moved(doc, 41.7005, -72.7)                     # 55 m
    assert horizon.moved(doc, 41.71, -72.7)                           # 1.1 km


def test_the_tiles_cover_every_band_round_the_station():
    tiles = horizon.tiles_for(41.7, -72.7)
    assert len(tiles) == len(set(tiles)) and 20 < len(tiles) < 80
    for z, _ in horizon.BANDS:
        x, y = horizon.tile_xy(41.7, -72.7, z)
        assert (z, int(x), int(y)) in tiles


def test_a_saved_mask_loads_and_a_broken_one_does_not(tmp_path):
    doc = horizon.build(41.7, -72.7, Ridge(41.7, -72.7))
    horizon.save(doc, tmp_path / "horizon.json")
    assert horizon.load(tmp_path / "horizon.json")["mask"] == doc["mask"]
    (tmp_path / "bad.json").write_text('{"step": 2, "mask": [1, 2]}')
    assert horizon.load(tmp_path / "bad.json") is None and horizon.load(tmp_path / "none.json") is None


def _build_with(monkeypatch, tmp_path, fetch):
    from oasis.plugins.satellites import routes
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(horizon, "tiles_for", lambda lat, lon: [(10, 1, 1)])
    monkeypatch.setattr(horizon, "fetch_tile", fetch)
    monkeypatch.setattr(routes, "_build", dict(routes._build))    # the module's job, put back after
    routes._run(41.7, -72.7)
    return dict(routes._build)


def test_a_build_says_no_internet_only_when_the_network_failed(monkeypatch, tmp_path):
    def offline(cache, z, x, y):
        raise urllib.error.URLError("no route")
    assert _build_with(monkeypatch, tmp_path, offline)["error"] == "fetch"


def test_a_folder_it_cannot_write_is_not_called_no_internet(monkeypatch, tmp_path):
    # .31, 2026-10-11: data/downloads was root's, the cache could not be made, and the page said "no internet?".
    def unwritable(cache, z, x, y):
        raise PermissionError(13, "Permission denied", str(cache))
    assert _build_with(monkeypatch, tmp_path, unwritable)["error"] == "store"


def test_the_tiles_are_kept_in_the_plugins_own_folder(monkeypatch, tmp_path):
    seen = []

    def fetch(cache, z, x, y):
        seen.append(cache)
        raise urllib.error.URLError("stop here")
    _build_with(monkeypatch, tmp_path, fetch)
    assert seen == [tmp_path / "satellites" / "terrain"]
