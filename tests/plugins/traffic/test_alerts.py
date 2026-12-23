"""The operator's placed alerts and cleared hazards (plugins/traffic/alerts.py):
station-wide in data/traffic/alerts.json, on the traffic bus for every screen,
never recorded as a station heard, nothing transmitted."""
import json

import pytest

from oasis.common import features
from oasis.plugins.traffic import alerts, recorder, routes
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

WRITE = {OASIS_REQUEST_HEADER: "1"}


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"traffic"})     # its routes answer while it is installed
    return tmp_path


def test_the_types_are_old_oasiss_sixteen_with_their_symbols():
    kinds = {t["id"]: t for t in alerts.types()}
    assert len(kinds) == 16 and kinds["fire"]["symbol"] == "/:" and kinds["eoc"]["abbr"] == "EOC"


def test_place_note_remove_and_refusals(data):
    a = alerts.place("flood", 47.5, -122.3, "x" * 80)
    assert a["note"] == "x" * alerts.NOTE_MAX and len(a["id"]) == 8
    assert alerts.note(a["id"], "road under water")["note"] == "road under water"
    assert alerts.load()["alerts"][0]["note"] == "road under water"
    for args, code in ((("volcano", 1, 1), "alert_type"), (("fire", 91, 1), "alert_position"), (("fire", "1", 1), "alert_position")):
        with pytest.raises(alerts.Refused, match=code):
            alerts.place(*args)
    alerts.remove(a["id"])
    assert alerts.load()["alerts"] == []
    with pytest.raises(alerts.Refused, match="alert_not_found"):
        alerts.remove(a["id"])


def test_a_hazard_is_cleared_for_one_report(data):
    alerts.clear("aprs.fire-1", 1000.5)
    assert alerts.load()["cleared"] == {"aprs.fire-1": 1000.5}
    alerts.restore()
    assert alerts.load()["cleared"] == {}
    with pytest.raises(alerts.Refused):
        alerts.clear("", 1)


def test_a_broken_file_reads_as_none(data):
    (data / "traffic").mkdir()
    (data / "traffic" / "alerts.json").write_text("{not json")
    assert alerts.load() == {"alerts": [], "cleared": {}, "tracked": [], "announce": False, "excluded": []}


def test_the_source_publishes_each_alert_retained_and_a_removed_one_gone(data):
    sent = []
    a = alerts.place("fire", 41.0, -72.0)
    src = alerts.Source(lambda t, d: sent.append((t, d)))
    assert (f"traffic.alerts.{a['id']}", "alert_placed") in [(t, d.get("type")) for t, d in sent]
    assert sent[-2] == ("traffic.alerts.cleared", {"type": "alert_cleared", "cleared": {}})
    assert sent[-1] == ("traffic.alerts.tracked", {"type": "tracked", "patterns": [], "announce": False, "excluded": []})
    alerts.remove(a["id"])
    sent.clear()
    assert src.handle(alerts.RELOAD, {}, "oasis-web") == {"ok": True}
    assert (f"traffic.alerts.{a['id']}", {"gone": True}) in sent


def test_an_alert_is_never_recorded_as_a_station(tmp_path):
    rec = recorder.Recorder(path=tmp_path / "t.db", start=False)
    data = {"type": "alert_placed", "id": "ab12cd34", "heard_at": 1.0}
    assert rec.record("traffic.alerts.ab12cd34", data) is data and rec.heard == {}


def test_the_routes_write_and_tell_the_bus(data, monkeypatch):
    calls = []
    monkeypatch.setattr(routes.client, "call", lambda name, args, **k: calls.append(name))
    c = create_app().test_client()
    r = c.post("/api/traffic/alerts", json={"type": "eoc", "lat": 47.6, "lon": -122.3, "note": "open"}, headers=WRITE)
    aid = r.get_json()["alert"]["id"]
    assert r.status_code == 200 and calls == [alerts.RELOAD]
    got = c.get("/api/traffic/alerts").get_json()
    assert [a["id"] for a in got["alerts"]] == [aid] and len(got["types"]) == 16
    assert c.patch(f"/api/traffic/alerts/{aid}", json={"note": "closed"}, headers=WRITE).get_json()["alert"]["note"] == "closed"
    assert c.post("/api/traffic/cleared", json={"key": "aprs.x", "heard_at": 5}, headers=WRITE).status_code == 200
    assert c.delete("/api/traffic/cleared", headers=WRITE).status_code == 200
    assert c.delete(f"/api/traffic/alerts/{aid}", headers=WRITE).status_code == 200
    r = c.delete(f"/api/traffic/alerts/{aid}", headers=WRITE)
    assert r.status_code == 404 and r.get_json()["code"] == "traffic.alert_not_found"
    assert c.post("/api/traffic/alerts", json={"type": "nope", "lat": 1, "lon": 1}, headers=WRITE).status_code == 400
    assert json.loads((data / "traffic" / "alerts.json").read_text())["alerts"] == []


def test_the_bus_down_is_not_an_error(data, monkeypatch):
    def down(*a, **k):
        raise routes.client.StateUnavailable("no bus")
    monkeypatch.setattr(routes.client, "call", down)
    r = create_app().test_client().post("/api/traffic/alerts", json={"type": "fire", "lat": 1, "lon": 1}, headers=WRITE)
    assert r.status_code == 200


def test_tracking_a_callsign_or_a_pattern(data):
    assert alerts.track(" n0call-9 ") == ["N0CALL-9"]                  # upper case, trimmed
    assert alerts.track("N0CALL-*") == ["N0CALL-9", "N0CALL-*"]
    assert alerts.track("N0CALL-9") == ["N0CALL-9", "N0CALL-*"]        # once
    assert alerts.untrack("n0call-9") == ["N0CALL-*"]
    assert alerts.untrack("NOT-THERE") == ["N0CALL-*"]                 # nothing to stop is not an error
    for bad in ("", "*", "**", "A", "N0CALL 9", "N0CALL-9-TOO-LONG", "<b>", None):
        with pytest.raises(alerts.Refused):
            alerts.track(bad)
    assert alerts.load()["tracked"] == ["N0CALL-*"]
    # A hand-edited file's bad entries are dropped on reading.
    (data / "traffic" / "alerts.json").write_text(json.dumps({"tracked": ["N0CALL-1", "*", 7, "x y"]}))
    assert alerts.load()["tracked"] == ["N0CALL-1"]


def test_the_station_tracks_fifty_at_most(data):
    for n in range(alerts.MAX_TRACKED):
        alerts.track(f"N0CALL-{n}")
    with pytest.raises(alerts.Refused) as exc:
        alerts.track("N0CALL-*")
    assert str(exc.value) == "traffic.track_full"


def test_the_tracked_callsigns_ride_the_bus_and_the_routes_write_them(data, monkeypatch):
    calls = []
    monkeypatch.setattr(routes.client, "call", lambda name, args, **k: calls.append(name))
    c = create_app().test_client()
    r = c.post("/api/traffic/tracked", json={"pattern": "n0call-*"}, headers=WRITE)
    assert r.get_json()["tracked"] == ["N0CALL-*"] and calls == [alerts.RELOAD]
    r = c.post("/api/traffic/tracked", json={"pattern": "*"}, headers=WRITE)
    assert r.status_code == 400 and r.get_json()["code"] == "traffic.track_pattern"
    sent = []
    alerts.Source(lambda t, d: sent.append((t, d)))
    assert sent[-1] == ("traffic.alerts.tracked", {"type": "tracked", "patterns": ["N0CALL-*"], "announce": False, "excluded": []})
    assert c.delete("/api/traffic/tracked", json={"pattern": "N0CALL-*"}, headers=WRITE).get_json()["tracked"] == []
    assert c.post("/api/traffic/tracked", json={"pattern": "N0CALL-9"}).status_code != 200        # a write needs the header


def test_announce_is_one_switch_for_the_tracked_list_station_wide(data, monkeypatch):
    calls = []
    monkeypatch.setattr(routes.client, "call", lambda name, args, **kw: calls.append(name))
    c = create_app().test_client()
    assert alerts.load()["announce"] is False                    # silent until the operator says
    r = c.put("/api/traffic/tracked/announce", json={"on": True}, headers=WRITE)
    assert r.get_json() == {"ok": True, "announce": True} and calls == [alerts.RELOAD]
    alerts.track("N0CALL-9")
    assert alerts.load()["announce"] is True                     # tracking another leaves it
    sent = []
    alerts.Source(lambda topic, d: sent.append((topic, d)))
    assert sent[-1] == ("traffic.alerts.tracked", {"type": "tracked", "patterns": ["N0CALL-9"], "announce": True, "excluded": []})
    assert c.put("/api/traffic/tracked/announce", json={"on": "yes"}, headers=WRITE).status_code == 400
    assert c.put("/api/traffic/tracked/announce", json={"on": False}).status_code != 200      # a write needs the header
    assert c.put("/api/traffic/tracked/announce", json={"on": False}, headers=WRITE).get_json()["announce"] is False


def test_one_callsign_is_left_out_of_the_pattern_that_covers_it(data):
    alerts.track("N0CALL-*")
    assert alerts.untrack("N0CALL-7") == ["N0CALL-*"]             # the pattern stays
    assert alerts.load()["excluded"] == ["N0CALL-7"]
    alerts.untrack("N0CALL-7")
    assert alerts.load()["excluded"] == ["N0CALL-7"]              # once
    alerts.untrack("K0OTHER")                                     # nothing covers it: nothing to exclude
    assert alerts.load()["excluded"] == ["N0CALL-7"]
    sent = []
    alerts.Source(lambda topic, d: sent.append((topic, d)))
    assert sent[-1][1]["excluded"] == ["N0CALL-7"]
    assert alerts.track("N0CALL-7") == ["N0CALL-*"]               # back under its pattern, no entry of its own
    assert alerts.load()["excluded"] == []


def test_an_exclusion_goes_with_its_pattern_and_a_callsign_tracked_twice_stops_in_one_press(data):
    alerts.track("N0CALL-*")
    alerts.untrack("N0CALL-7")
    alerts.untrack("N0CALL-*")
    assert alerts.load()["tracked"] == [] and alerts.load()["excluded"] == []
    alerts.track("N0CALL-5")
    alerts.track("N0CALL-*")
    assert alerts.untrack("N0CALL-5") == ["N0CALL-*"] and alerts.load()["excluded"] == ["N0CALL-5"]
    assert alerts.tracks("N0CALL-12", "N0*-1*") and not alerts.tracks("N0CALL-7", "N0CALL-1*")
    assert not alerts.tracks("N.CALL-7", "N0CALL-*") and not alerts.covered("N0CALL-*", ["N0CALL-*"])
