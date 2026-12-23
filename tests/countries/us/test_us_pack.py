"""The US pack: the FCC database built from ULS-shaped files, the lookups the
net logger and the grid calculator use, and the pack's place among features
(installed by choosing the country, served at /countries/us/ only then)."""
import io
import zipfile

import pytest

from oasis.common import db, features, jobs, layout, maidenhead
from oasis.countries.us import fcc
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def _uls(path):
    # EN.dat: 1 USI, 4 callsign, 7 entity, 8 first, 10 last, 16 city, 17 state, 18 ZIP.
    def en(usi, call, first, last, city, state, zipc):
        f = [""] * 30
        f[0], f[1], f[4], f[7], f[8], f[10], f[16], f[17], f[18] = "EN", usi, call, "", first, last, city, state, zipc
        return "|".join(f)

    def hd(usi, status):
        f = [""] * 10
        f[0], f[1], f[5] = "HD", usi, status
        return "|".join(f)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("EN.dat", "\r\n".join([
            en("1", "N0CALL", "Jane", "Doe", "Anytown", "CT", "06001-1234"),
            en("2", "N9CALL", "John", "Example", "Othertown", "CT", "06002"),
            en("3", "N0CALZ", "Old", "Expired", "Faraway", "NC", "28801"),
            en("4", "N0CALM", "José", "Núñez", "Anytown", "CT", "06001"),
        ]).encode("latin-1"))
        z.writestr("HD.dat", "\n".join([hd("1", "A"), hd("2", "A"), hd("3", "E"), hd("4", "A")]))


def _zips(path):
    rows = ["US\t06001\tAnytown\tConnecticut\tCT\t\t\t\t\t41.7114\t-72.7305\t4",
            "US\t06002\tOthertown\tConnecticut\tCT\t\t\t\t\t41.7801\t-72.7206\t4"]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("US.txt", "\n".join(rows))


@pytest.fixture
def built(tmp_path):
    _uls(tmp_path / "l_amat.zip")
    _zips(tmp_path / "US.zip")
    dest = tmp_path / "fcc.sqlite"
    records = fcc.build(tmp_path / "l_amat.zip", tmp_path / "US.zip", dest, lambda line: None)
    return dest, records


def test_active_licences_only_with_a_grid_from_the_zip(built):
    dest, records = built
    assert records == 3                                          # N0CALZ's licence expired
    conn = fcc.connect(dest)
    r = fcc.by_callsign(conn, "n0call")
    assert r == {"callsign": "N0CALL", "name": "JANE DOE", "city": "ANYTOWN", "state": "CT", "zip": "06001",
                 "grid": maidenhead.latlon_to_grid(41.7114, -72.7305), "lat": 41.7114, "lon": -72.7305}
    assert fcc.by_callsign(conn, "N0CALZ") is None
    assert [x["callsign"] for x in fcc.by_prefix(conn, "N0CAL")] == ["N0CALL", "N0CALM"]
    assert fcc.by_name(conn, "doe")[0]["callsign"] == "N0CALL"
    assert fcc.by_name(conn, "núñez", "jos")[0]["callsign"] == "N0CALM"     # latin-1 kept
    assert {x["callsign"] for x in fcc.by_grid(conn, "fn31")} == {"N0CALL", "N0CALM", "N9CALL"}
    st = fcc.status(dest)
    assert st["present"] and st["records"] == 3 and st["age_days"] == 0
    assert fcc.status(dest.with_name("none.sqlite"))["present"] is False


def test_a_build_never_leaves_half_a_database(tmp_path, built):
    dest, _ = built
    assert not dest.with_name(dest.name + ".building").exists()


@pytest.fixture
def station(tmp_path, monkeypatch, built):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    (tmp_path / "downloads" / "us").mkdir(parents=True)
    built[0].rename(tmp_path / "downloads" / "us" / "fcc.sqlite")
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.record_installed(conn, "us", "2.28.0")
    conn.close()
    return tmp_path


def test_the_api_the_net_logger_uses(station):
    c = create_app().test_client()
    d = c.get("/api/lookup?callsign=n9call").get_json()
    assert d["ok"] and d["found"] and d["result"]["grid"] == maidenhead.latlon_to_grid(41.7801, -72.7206)
    assert c.get("/api/lookup?callsign=N0CALZ").get_json() == {"ok": True, "found": False, "callsign": "N0CALZ"}
    p = c.get("/api/lookup?callsign=N0*").get_json()
    assert p["prefix"] is True and p["count"] == 2
    assert c.get("/api/lookup?callsign=N*").status_code == 400
    assert c.get("/api/lookup/grid?grid=FN31").get_json()["count"] == 3
    assert c.get("/api/us/fcc/status").get_json()["records"] == 3


def test_the_pack_is_served_and_listed_only_while_installed(station, monkeypatch):
    c = create_app().test_client()
    assert c.get("/countries/us/lookup/").status_code == 200
    assert c.get("/plugins/us/lookup/").status_code == 404              # a pack lives at /countries/
    assert "fcc" in [i["id"] for s in layout.nav() for i in s["items"]]
    rows = {r["id"]: r for r in c.get("/api/setup/features").get_json()["features"]}
    assert rows["us"]["setup"] == "/countries/us/setup"
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert c.get("/countries/us/lookup/").status_code == 404
    assert c.get("/api/lookup?callsign=N0CALL").status_code == 404     # its API too


def test_offered_only_where_it_belongs():
    assert "us" in [m["id"] for m in features.offered("US")]
    assert "us" not in [m["id"] for m in features.offered("RO")]


def test_choosing_the_country_installs_its_pack_and_drops_the_old_one(tmp_path, monkeypatch):
    from oasis.server import api_station
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    submitted = []
    monkeypatch.setattr(jobs, "submit", lambda kind, payload: submitted.append((kind, payload["feature"])) or kind)
    assert api_station._country_packs(conn, "RO", "US") == ["install_feature"]          # the RO pack is not installed
    assert submitted == [("install_feature", "us")]
    db.record_installed(conn, "us", "2.28.0")
    assert api_station._country_packs(conn, "RO", "US") == []                         # already there
    assert api_station._country_packs(conn, "US", "US") == []                         # no change
    assert api_station._country_packs(conn, "US", "RO") == ["remove_feature", "install_feature"]
    assert submitted[-2:] == [("remove_feature", "us"), ("install_feature", "ro")]
    conn.close()


def test_the_ics_forms_can_be_saved_only_while_the_pack_is_installed(station, monkeypatch):
    from oasis.common import userfiles
    assert {"ics-205", "ics-213", "ics-214", "ics-309", "net-log"} <= userfiles.form_kinds()
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert userfiles.form_kinds() == {"net-log"}


def test_the_net_logger_hands_off_to_the_packs_309():
    from pathlib import Path
    io = (Path(__file__).resolve().parents[3] / "src/oasis/web/panels/netlog/io.js").read_text()
    assert "sendToICS309(formTime, '/countries/us/ics/ics-309/')" in io
    assert "ics309" in features.manifest("us")["capabilities"]


CHIRP = ("Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,RxDtcsCode,"
         "CrossMode,Mode,TStep,Skip,Power,Comment,URCALL,RPT1CALL,RPT2CALL,DVCODE\n"
         '0,Beacon Hill,52.870000,-,1.700000,TSQL,88.5,103.5,023,NN,023,Tone->Tone,FM,5.00,,50W,'
         '"N0CALL near Anytown, Any County OPEN",,,,\n'
         "1,Tiger,146.620000,-,0.600000,Tone,103.5,88.5,023,NN,023,Tone->Tone,FM,5.00,,50W,,,,,\n")


def test_repeaterbook_upload_is_checked_and_its_plans_go_where_ics205_reads(station):
    c = create_app().test_client()
    assert c.get("/api/us/repeaterbook/status").get_json()["present"] is False
    bad = c.post("/api/us/repeaterbook", json={"content": "a,b\n1,2\n"}, headers=H)
    assert bad.status_code == 400 and bad.get_json()["code"] == "us.csv_not_chirp"
    assert c.post("/api/us/repeaterbook", json={"content": CHIRP}, headers=H).get_json() == {"ok": True, "rows": 2}
    st = c.get("/api/us/repeaterbook/status").get_json()
    assert st["present"] and st["rows"] == 2
    assert c.get("/api/files/get?root=repeaterbook&path=repeaterbook.csv").data.decode() == CHIRP
    saved = c.post("/api/us/chirp", json={"filename": "20261001-1712_repeaters.csv", "content": CHIRP}, headers=H)
    assert saved.get_json() == {"ok": True, "saved": "20261001-1712_repeaters.csv"}
    names = [e["name"] for e in c.get("/api/files/browse?root=chirp").get_json()["entries"]]
    assert "20261001-1712_repeaters.csv" in names
    assert c.post("/api/us/chirp", json={"filename": "../x.csv", "content": CHIRP}, headers=H).status_code == 400


def test_the_repeaterbook_folder_exists_only_with_the_pack(station, monkeypatch):
    from oasis.common import userfiles
    assert "repeaterbook" in userfiles.roots()
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert "repeaterbook" not in userfiles.roots()


def test_install_hands_the_downloads_folder_to_the_operator_too(tmp_path, monkeypatch):
    # .31, 2026-10-11: root made data/downloads on the way to data/downloads/us and kept it.
    from oasis.countries.us import fcc, install

    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(fcc, "status", lambda: {"present": True, "records": 1, "built_at": "now"})

    class Ctx:
        dry_run, payload, runs = False, {"user": "op"}, []

        def step(self, *a, **k):
            pass

        def run(self, *args):
            self.runs.append(args)

    ctx = Ctx()
    install.install(ctx)
    assert ("chown", "op:", str(tmp_path / "downloads")) in ctx.runs
    assert ("chown", "-R", "op:", str(tmp_path / "downloads" / "us")) in ctx.runs


def _put(c, changes):
    r = c.put("/api/station", json=changes, headers={"X-OASIS-Request": "1"})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["values"]


def test_a_new_country_proposes_its_packs_defaults_and_keeps_the_operators(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    conn.close()
    monkeypatch.setattr(jobs, "submit", lambda kind, payload: kind)
    c = create_app().test_client()
    v = _put(c, {"country": "RO"})                                   # untouched: RO's own
    assert (v["units"], v["aprs_frequency"]) == ("metric", 144.8)
    assert v["voice"] == "ro_RO-mihai-medium"                        # RO's voice
    v = _put(c, {"country": "US"})                                   # still RO's: back to US's
    assert (v["units"], v["aprs_frequency"], v["voice"]) == ("imperial", 144.39, "en_GB-jenny_dioco-medium")
    _put(c, {"units": "metric"})                                     # the operator's now
    v = _put(c, {"country": "RO"})
    assert v["units"] == "metric" and v["aprs_frequency"] == 144.8
    _put(c, {"aprs_frequency": 144.39})                              # the operator's under RO
    v = _put(c, {"country": "US", "units": "metric"})                # the same save wins
    assert v["units"] == "metric" and v["aprs_frequency"] == 144.39


def test_every_packs_defaults_are_valid_station_settings():
    from oasis.common import station
    for m in features.manifests().values():
        for key, value in (m.get("defaults") or {}).items() if m.get("kind") == "country" else ():
            assert station.validate(key, value) == value, (m["id"], key)
