"""The station's offline maps: the three sources, the format check, the archive route, the upload."""
import gzip
import json
import struct

import pytest

from oasis.common import maps
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

OMT = ["water", "waterway", "landcover", "landuse", "park", "transportation", "transportation_name",
       "place", "boundary", "building", "aeroway"]
WRITE = {OASIS_REQUEST_HEADER: "1"}         # every write carries it (app.py)
PROTOMAPS = ["earth", "water", "landcover", "landuse", "roads", "places", "boundaries", "buildings", "pois"]


def pmtiles(layers, *, compression=2, tile_type=1, center=(-122.3, 47.6, 7),
            bounds=(-124.8, 45.5, -116.9, 49.0), metadata=None):
    """A PMTiles v3 archive with a header and a metadata section, no tiles."""
    raw = json.dumps(metadata if metadata is not None else
                     {"vector_layers": [{"id": i, "fields": {}} for i in layers]}).encode()
    if compression == 2:
        raw = gzip.compress(raw)
    e7 = lambda v: round(v * 1e7)
    header = b"PMTiles" + bytes([3])
    header += struct.pack("<QQQQQQQQQQQ", 127, 0, 127, len(raw), 0, 0, 127 + len(raw), 0, 0, 0, 0)
    header += struct.pack("<BBBBBB", 1, compression, 2, tile_type, 0, 14)
    header += struct.pack("<4i", *(e7(v) for v in bounds))
    header += struct.pack("<B2i", center[2], e7(center[0]), e7(center[1]))
    assert len(header) == 127
    return header + raw


@pytest.fixture
def folders(tmp_path, monkeypatch):
    gw, data = tmp_path / "graywolf", tmp_path / "data"
    gw.mkdir()
    (data / "maps").mkdir(parents=True)
    monkeypatch.setenv(maps.GRAYWOLF_DIR_ENV, str(gw))
    monkeypatch.setenv("OASIS_DATA_DIR", str(data))
    monkeypatch.setenv(maps.USB_ROOTS_ENV, "")               # no drive, whatever this machine has mounted
    return gw, data / "maps"


@pytest.fixture
def client():
    return create_app().test_client()


def test_an_openmaptiles_archive_is_omt_with_its_header(tmp_path):
    path = tmp_path / "wa.pmtiles"
    path.write_bytes(pmtiles(OMT))
    info = maps.describe(path)
    assert info["kind"] == "omt"
    assert info["bounds"] == pytest.approx([-124.8, 45.5, -116.9, 49.0])
    assert info["center"] == pytest.approx([-122.3, 47.6, 7])
    assert (info["minzoom"], info["maxzoom"]) == (0, 14)


def test_uncompressed_metadata_is_read_too(tmp_path):
    path = tmp_path / "wa.pmtiles"
    path.write_bytes(pmtiles(OMT, compression=1))
    assert maps.describe(path)["kind"] == "omt"


@pytest.mark.parametrize("build", [
    lambda: pmtiles(PROTOMAPS),                     # Protomaps: earth, roads, places
    lambda: pmtiles(OMT, tile_type=2),              # raster tiles under OMT names
    lambda: pmtiles([], metadata={"name": "no layers"}),
])
def test_anything_else_is_other(tmp_path, build):
    path = tmp_path / "x.pmtiles"
    path.write_bytes(build())
    assert maps.describe(path)["kind"] == "other"


@pytest.mark.parametrize("data", [
    b"",
    b"not a map at all" * 20,
    b"PMTiles" + bytes([2]) + bytes(119),           # version 2
    pmtiles(OMT)[:100],                             # a truncated header
    pmtiles(OMT)[:140],                             # truncated metadata
    pmtiles(OMT, compression=3),                    # brotli: the stdlib cannot read it
    pmtiles([], metadata=["a", "list"]),
    pmtiles([], metadata={"vector_layers": 5}),
])
def test_garbage_is_unreadable(tmp_path, data):
    path = tmp_path / "x.pmtiles"
    path.write_bytes(data)
    assert maps.describe(path) == {"kind": "unreadable"}


def test_a_metadata_bomb_is_not_inflated(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "METADATA_LIMIT", 1000)
    path = tmp_path / "x.pmtiles"
    path.write_bytes(pmtiles([], metadata={"pad": "x" * 5000}))
    assert maps.describe(path) == {"kind": "unreadable"}


def test_the_listing_holds_both_sources_sorted(folders, client):
    gw, station = folders
    (gw / "washington.pmtiles").write_bytes(pmtiles(OMT))
    (gw / "oregon.pmtiles").write_bytes(pmtiles(PROTOMAPS))
    (station / "home.pmtiles").write_bytes(b"junk")
    (station / "notes.txt").write_text("not a map")
    (station / "bad name.pmtiles").write_bytes(pmtiles(OMT))     # cannot be named in a URL: left out
    body = client.get("/api/maps").get_json()
    assert body["ok"] is True
    got = [(m["source"], m["name"], m["kind"]) for m in body["maps"]]
    assert got == [("graywolf", "oregon", "other"), ("graywolf", "washington", "omt"),
                   ("station", "home", "unreadable")]
    wa = body["maps"][1]
    assert wa["size"] == len(pmtiles(OMT)) and wa["url"] == "/api/maps/graywolf/washington.pmtiles"
    assert wa["center"] == pytest.approx([-122.3, 47.6, 7])


def test_a_missing_folder_lists_nothing(tmp_path, monkeypatch, client):
    monkeypatch.setenv(maps.GRAYWOLF_DIR_ENV, str(tmp_path / "absent"))
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "absent-too"))
    monkeypatch.setenv(maps.USB_ROOTS_ENV, str(tmp_path / "no-stick"))
    assert client.get("/api/maps").get_json() == {"ok": True, "maps": []}


def test_an_archive_is_served_in_ranges(folders, client):
    gw, _ = folders
    blob = pmtiles(OMT)
    (gw / "washington.pmtiles").write_bytes(blob)
    whole = client.get("/api/maps/graywolf/washington.pmtiles")
    assert whole.status_code == 200 and whole.data == blob
    part = client.get("/api/maps/graywolf/washington.pmtiles", headers={"Range": "bytes=0-126"})
    assert part.status_code == 206 and part.data == blob[:127]
    assert part.headers["Content-Range"] == f"bytes 0-126/{len(blob)}"
    assert part.headers.get("ETag")                    # pmtiles.js notices a replaced file by it


def test_the_station_folder_is_served_too(folders, client):
    _, station = folders
    (station / "home.v2_x.pmtiles").write_bytes(pmtiles(OMT))
    assert client.get("/api/maps/station/home.v2_x.pmtiles").status_code == 200


@pytest.mark.parametrize("url,code", [
    ("/api/maps/sd/washington.pmtiles", "maps.unknown_source"),
    ("/api/maps/usb/washington.pmtiles", "maps.not_found"),
    ("/api/maps/graywolf/nope.pmtiles", "maps.not_found"),
    ("/api/maps/graywolf/wa%20shington.pmtiles", "maps.bad_name"),
    ("/api/maps/graywolf/..%2Fsecret.pmtiles", "not_found"),      # a slash never reaches the route
    ("/api/maps/graywolf/../station/home.pmtiles", "not_found"),
    ("/api/maps/station/..pmtiles", "maps.not_found"),
])
def test_refusals_are_404_in_the_house_shape(folders, client, url, code):
    gw, station = folders
    (gw / "washington.pmtiles").write_bytes(pmtiles(OMT))
    (station / "home.pmtiles").write_bytes(pmtiles(OMT))
    (gw.parent / "secret.pmtiles").write_bytes(b"outside")
    r = client.get(url)
    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False and body["code"] == code and body["error"]


def test_a_symlink_out_of_the_folder_is_refused(folders, tmp_path):
    gw, _ = folders
    outside = tmp_path / "secret.pmtiles"
    outside.write_bytes(pmtiles(OMT))
    (gw / "link.pmtiles").symlink_to(outside)
    assert maps.resolve("graywolf", "link") is None
    assert maps.listing() == []


def test_the_csp_lets_maplibre_run_its_workers_and_images(client):
    # MapLibre builds its worker from a blob: URL; without worker-src the map stays blank.
    directives = dict(d.split(" ", 1) for d in client.get("/").headers["Content-Security-Policy"].split("; "))
    assert directives["worker-src"] == "'self' blob:"
    assert directives["img-src"] == "'self' data: blob:"
    assert "'unsafe-eval'" not in directives["script-src"]


def test_the_engine_files_are_served(client):
    # MapLibre asks for a glyph range with the font stack URL-encoded.
    for url in ("/vendor/fonts/Open%20Sans%20Regular/0-255.pbf", "/vendor/maplibre-gl.js",
                "/vendor/pmtiles.js", "/vendor/maplibre-gl.css", "/css/map.css", "/js/map/engine.js"):
        assert client.get(url).status_code == 200, url


def test_graywolfs_own_layout_most_detailed_first(folders, client):
    # .46, 2026-10-07: GrayWolf keeps world.pmtiles at its top, country/ and state/ below it.
    gw, _ = folders
    (gw / "state").mkdir()
    (gw / "country").mkdir()
    (gw / "world.pmtiles").write_bytes(pmtiles(OMT))
    (gw / "country" / "ro.pmtiles").write_bytes(pmtiles(OMT))
    (gw / "state" / "washington.pmtiles").write_bytes(pmtiles(OMT))
    (gw / "catalog.json").write_text("{}")
    maps_ = client.get("/api/maps").get_json()["maps"]
    assert [(m["name"], m["label"], m["group"]) for m in maps_] == [
        ("state.washington", "washington", "state"), ("country.ro", "ro", "country"), ("world", "world", "")]
    assert client.get("/api/maps/graywolf/state.washington.pmtiles").status_code == 200
    assert client.get("/api/maps/graywolf/washington.pmtiles").status_code == 404


def test_a_usb_stick_lists_its_top_and_one_folder_down(folders, tmp_path, monkeypatch, client):
    stick = tmp_path / "media" / "MAPS 2026"
    (stick / "regions" / "deeper").mkdir(parents=True)
    (stick / "or.pmtiles").write_bytes(pmtiles(OMT))
    (stick / "regions" / "id.pmtiles").write_bytes(pmtiles(OMT))
    (stick / "regions" / "deeper" / "mt.pmtiles").write_bytes(pmtiles(OMT))    # two folders down: never walked
    monkeypatch.setenv(maps.USB_ROOTS_ENV, str(stick))
    got = [(m["source"], m["name"], m["group"]) for m in client.get("/api/maps").get_json()["maps"]]
    assert got == [("usb", "MAPS_2026.or", "MAPS 2026"), ("usb", "MAPS_2026.regions.id", "MAPS 2026")]
    assert client.get("/api/maps/usb/MAPS_2026.regions.id.pmtiles").data == pmtiles(OMT)


def test_the_mounts_are_read_from_proc_with_their_spaces(monkeypatch, tmp_path):
    monkeypatch.delenv(maps.USB_ROOTS_ENV, raising=False)
    mounts = "/dev/sda1 /media/op/MY\\040STICK vfat rw 0 0\n/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/sdb1 /mnt/x ext4 rw 0 0\n"
    real = maps.Path.read_text
    monkeypatch.setattr(maps.Path, "read_text", lambda self, *a, **k: mounts if str(self) == "/proc/mounts" else real(self, *a, **k))
    assert maps.usb_roots() == [maps.Path("/media/op/MY STICK"), maps.Path("/mnt/x")]


def test_an_upload_is_kept_whole_or_not_at_all(folders, client):
    _, station = folders
    blob = pmtiles(OMT)
    put = lambda name, data, q="": client.put(f"/api/maps/station/{name}.pmtiles{q}", data=data, headers=WRITE,
                                              content_type="application/octet-stream")
    r = put("home", blob)
    assert r.status_code == 200 and r.get_json()["map"]["kind"] == "omt"
    assert (station / "home.pmtiles").read_bytes() == blob
    assert put("home", blob).get_json()["code"] == "maps.exists"
    assert put("home", pmtiles(PROTOMAPS), "?replace=1").status_code == 200
    r = put("junk", b"not a map at all")
    assert (r.status_code, r.get_json()["code"]) == (400, "maps.not_pmtiles")
    assert sorted(p.name for p in station.iterdir()) == ["home.pmtiles"]        # no part file left behind
    assert put("bad name", blob).status_code in (400, 404)
    assert client.put("/api/maps/graywolf/x.pmtiles", data=blob, headers=WRITE).get_json()["code"] == "maps.read_only"


def test_each_upload_has_its_own_part_and_old_parts_are_swept(folders, client):
    # The audit, 2026-10-08 (finding 5): two uploads of one name shared ".name.part".
    import os
    import time
    from oasis.server import api_maps
    _, station = folders
    stale = station / ".home.dead.part"
    stale.write_bytes(b"cut off by a power cut")
    os.utime(stale, (time.time() - 2 * api_maps.STALE_PART_S,) * 2)
    fresh = station / ".home.other.part"                    # another upload of the same name, under way
    fresh.write_bytes(b"still coming")
    r = client.put("/api/maps/station/home.pmtiles", data=pmtiles(OMT), headers=WRITE,
                   content_type="application/octet-stream")
    assert r.status_code == 200
    assert not stale.exists() and fresh.read_bytes() == b"still coming"     # swept / left alone
    assert sorted(p.name for p in station.iterdir()) == [".home.other.part", "home.pmtiles"]


def test_an_upload_that_would_fill_the_disk_is_refused(folders, client, monkeypatch):
    monkeypatch.setattr(maps, "free_bytes", lambda source="station": 1000)
    r = client.put("/api/maps/station/big.pmtiles", data=pmtiles(OMT), headers=WRITE)
    assert (r.status_code, r.get_json()["code"]) == (507, "maps.no_space")


def test_a_glyph_range_is_never_missing(client):
    # .46, 2026-10-07: "Tla’amin First Nation" asked for 8192-8447, it answered 404, and
    # MapLibre dropped the whole tile (a city blank on the world map at zoom 9.6).
    font = "/vendor/fonts/Open%20Sans%20Regular"
    shipped = client.get(f"{font}/8192-8447.pbf")
    assert shipped.status_code == 200 and len(shipped.data) > 1000          # the punctuation, vendored
    empty = client.get(f"{font}/40960-41215.pbf")
    assert empty.status_code == 200 and empty.data == maps.empty_glyphs("Open Sans Regular", "40960-41215")
    assert len(empty.data) == 34                                         # openmaptiles/fonts' own empty range
    for bad in (f"{font}/100-355.pbf", f"{font}/0-511.pbf", f"{font}/65536-65791.pbf",
                "/vendor/fonts/No%20Such%20Font/0-255.pbf", "/vendor/fonts/../0-255.pbf"):
        assert client.get(bad).status_code == 404, bad


ZONES = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"name": "Zone 1"},
     "geometry": {"type": "Polygon", "coordinates": [[[-72.73, 41.73], [-72.72, 41.73], [-72.72, 41.74], [-72.73, 41.73]]]}}]}


def test_overlays_are_listed_and_served(folders, client):
    ov = maps.overlays_dir()
    ov.mkdir(parents=True)
    (ov / "zones.geojson").write_text(json.dumps(ZONES))
    (ov / "notes.txt").write_text("not an overlay")
    listed = client.get("/api/maps/overlays").get_json()["overlays"]
    assert [o["name"] for o in listed] == ["zones"]
    assert listed[0]["url"] == "/api/maps/overlays/zones.geojson"
    r = client.get(listed[0]["url"])
    assert r.status_code == 200 and r.mimetype == "application/geo+json" and r.get_json() == ZONES
    # an overlay is not a map: the picker's listing never shows it
    assert maps.listing() == []


def test_no_overlay_folder_lists_none(folders, client):
    assert client.get("/api/maps/overlays").get_json() == {"ok": True, "overlays": []}


@pytest.mark.parametrize("url,code", [
    ("/api/maps/overlays/nope.geojson", "maps.no_overlay"),
    ("/api/maps/overlays/wa%20zones.geojson", "maps.no_overlay"),
    ("/api/maps/overlays/link.geojson", "maps.no_overlay"),
    ("/api/maps/overlays/..%2Fsecret.geojson", "not_found"),
])
def test_overlay_refusals_are_404(folders, client, tmp_path, url, code):
    ov = maps.overlays_dir()
    ov.mkdir(parents=True)
    (tmp_path / "secret.geojson").write_text("{}")
    (ov / "link.geojson").symlink_to(tmp_path / "secret.geojson")
    r = client.get(url)
    assert r.status_code == 404 and r.get_json()["code"] == code


def test_the_old_overlays_move_once_and_never_over_a_file(folders):
    _, station = folders
    old, new = station / "overlays", maps.overlays_dir()
    old.mkdir()
    (old / "zones.geojson").write_text(json.dumps(ZONES))
    (old / "areas.geojson").write_text("old areas")
    new.mkdir(parents=True)
    (new / "areas.geojson").write_text("the one already there")
    assert maps.move_old_overlays() == (["zones.geojson"], ["areas.geojson"])
    assert json.loads((new / "zones.geojson").read_text()) == ZONES
    assert (new / "areas.geojson").read_text() == "the one already there"     # never overwritten
    assert (old / "areas.geojson").read_text() == "old areas" and not (old / "zones.geojson").exists()
    assert maps.move_old_overlays() == ([], ["areas.geojson"])               # once
    (old / "areas.geojson").unlink()
    assert maps.move_old_overlays() == ([], []) and not old.exists()          # the empty old folder goes


def test_no_old_folder_moves_nothing(folders):
    assert maps.move_old_overlays() == ([], [])
    assert not maps.overlays_dir().exists()


def test_the_server_start_moves_them_and_the_map_lists_them(folders):
    _, station = folders
    (station / "overlays").mkdir()
    (station / "overlays" / "zones.geojson").write_text(json.dumps(ZONES))
    c = create_app().test_client()
    assert [o["name"] for o in c.get("/api/maps/overlays").get_json()["overlays"]] == ["zones"]
    assert (maps.overlays_dir() / "zones.geojson").exists() and not (station / "overlays").exists()


def test_the_overlays_are_a_user_file_area(folders, client):
    ov = maps.overlays_dir()
    ov.mkdir(parents=True)
    (ov / "zones.geojson").write_text(json.dumps(ZONES))
    r = client.get("/api/files/browse?root=overlays").get_json()
    assert r["ok"] and [e["name"] for e in r["entries"]] == ["zones.geojson"]
