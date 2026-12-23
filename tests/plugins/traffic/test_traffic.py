"""oasis-traffic: the bus for what is heard on the air, its sources host, and
ADS-B's source on dump1090-fa's SBS stream."""
import asyncio
import json
import os
import socket
import tempfile
import time

import pytest

from oasis import __version__
from oasis.common import db, features, services
from oasis.plugins.adsb import traffic as adsb_traffic
from oasis.state.server import Server
from oasis.plugins.traffic import sources
from oasis.plugins.traffic.state import TrafficState


# -- the bus's state ----------------------------------------------------------------

def test_every_station_is_retained_and_gone_deletes_it():
    st = TrafficState()
    assert st.accepts("traffic.adsb.a1b2c3") and not st.accepts("hardware.devices")
    st.relay("traffic.adsb.a1b2c3", {"call": "N0CALL"}, "oasis-traffic-sources")
    assert st.retained["traffic.adsb.a1b2c3"]["data"] == {"call": "N0CALL"}
    out = st.relay("traffic.adsb.a1b2c3", {"gone": True}, "oasis-traffic-sources")
    assert "traffic.adsb.a1b2c3" not in st.retained
    assert out[0]["data"] == {"gone": True} and out[0]["retained"] is False


def test_the_sources_going_takes_what_they_said_with_them():
    st = TrafficState()
    st.client("oasis-traffic-sources", True)
    st.relay("traffic.adsb.a1", {"call": "A"}, "oasis-traffic-sources")
    st.relay("traffic.adsb.b2", {"call": "B"}, "oasis-traffic-sources")
    out = st.client("oasis-traffic-sources", False)
    assert sorted(e["topic"] for e in out) == ["traffic.adsb.a1", "traffic.adsb.b2"] and st.retained == {}


def test_the_bus_end_to_end_on_its_socket():
    # The same server as oasis-state: a source publishes, a late subscriber gets
    # what is heard now, then the live events, then a station gone.
    async def run():
        path = os.path.join(tempfile.mkdtemp(), "t.sock")
        server = await Server(TrafficState(), path).start()
        r1, w1 = await asyncio.open_unix_connection(path)
        w1.write(b'{"hello": "oasis-traffic-sources"}\n')
        w1.write(json.dumps({"publish": "traffic.adsb.a1", "data": {"call": "A"}}).encode() + b"\n")
        w1.write(json.dumps({"publish": "weather.alert", "data": {}}).encode() + b"\n")    # not this bus's
        await w1.drain()
        refused = json.loads(await asyncio.wait_for(r1.readline(), 2))
        r2, w2 = await asyncio.open_unix_connection(path)
        w2.write(b'{"subscribe": ["traffic.*"]}\n')
        await w2.drain()
        first = json.loads(await asyncio.wait_for(r2.readline(), 2))["event"]
        w1.write(json.dumps({"publish": "traffic.adsb.a1", "data": {"gone": True}}).encode() + b"\n")
        await w1.drain()
        second = json.loads(await asyncio.wait_for(r2.readline(), 2))["event"]
        for w in (w1, w2):
            w.close()
        await server.close()
        return refused, first, second
    refused, first, second = asyncio.run(run())
    assert "cannot publish" in refused["error"]
    assert (first["topic"], first["data"]) == ("traffic.adsb.a1", {"call": "A"})
    assert second["data"] == {"gone": True}


# -- ADS-B's source ---------------------------------------------------------------------

def sbs(hex_id, call="", alt="", gs="", track="", lat="", lon="", squawk="", emergency="", ground=""):
    f = ["MSG", "3", "1", "1", hex_id, "1", "2026/10/02", "08:00:00.000", "2026/10/02", "08:00:00.000",
         call, alt, gs, track, lat, lon, "", squawk, "0", emergency, "0", ground]
    return ",".join(f)


def test_an_sbs_line_carries_only_some_fields():
    assert adsb_traffic.parse(sbs("a1b2c3", alt="3500", lat="47.5", lon="-122.3")) == (
        "A1B2C3", {"alt_ft": 3500, "lat": 47.5, "lon": -122.3})
    assert adsb_traffic.parse(sbs("a1b2c3", call="N0CALL  ")) == ("A1B2C3", {"call": "N0CALL"})
    assert adsb_traffic.parse("garbage") is None


def test_on_the_ground_is_believed_only_at_taxi_speed():
    # .46, 2026-10-06: weak messages at the edge of range called airborne aircraft grounded.
    assert adsb_traffic.parse(sbs("a1", ground="-1"))[1] == {"on_ground": True}
    assert adsb_traffic.on_ground({"on_ground": True, "speed_kt": 332.0}) is False
    assert adsb_traffic.on_ground({"on_ground": True, "speed_kt": 102.0}) is False
    assert adsb_traffic.on_ground({"on_ground": True, "speed_kt": 12.0}) is True
    assert adsb_traffic.on_ground({"on_ground": True}) is True                  # no speed: dump1090's word
    assert adsb_traffic.on_ground({"on_ground": False, "speed_kt": 5.0}) is False
    assert adsb_traffic.on_ground({}) is None
    assert adsb_traffic.row("A1", {"on_ground": True, "speed_kt": 332.0, "alt_ft": 10975}, 1.0)["on_ground"] is False


def test_an_aircraft_is_drawn_by_its_category_and_military_by_its_block():
    sym = adsb_traffic.symbol
    assert sym("A12345", {}) == "/'"
    assert sym("A12345", {"category": "A3"}) == "\\^" and sym("A12345", {"category": "A5"}) == "\\^"
    assert sym("A12345", {"category": "A7"}) == "/X"
    assert sym("A12345", {"category": "B1"}) == "/g"
    assert sym("AE1234", {"category": "A3"}) == "/g"                       # a military block: the glider, as old oasis
    mil = adsb_traffic.military
    assert mil("AE1234", {}) == "confirmed"
    assert mil("AE1234", {"category": "A3"}) is None                        # a known category wins
    assert mil("A12345", {"speed_kt": 400.0}) == "suspected"                # anonymous and fast
    assert mil("A12345", {"alt_ft": 41000}) == "suspected"
    assert mil("A12345", {"speed_kt": 400.0, "call": "ASA1"}) is None
    assert mil("A12345", {"speed_kt": 300.0}) is None
    assert mil("~A12345", {}) is None and adsb_traffic.hex_military("zz") is False
    row = adsb_traffic.row("AE1234", {"squawk": "7700", "category": "A3"}, 1.0)
    assert (row["category"], row["military"], row["symbol"], row["emergency"]) == ("A3", None, "/g", True)
    assert "comment" not in row


def test_categories_come_from_aircraft_json_only_while_one_is_missing():
    doc = {"aircraft": [{"hex": "a1b2c3", "category": "A3"}, {"hex": "ffffff"}, {"hex": "c0ffee", "category": 7}]}
    assert adsb_traffic.categories(doc) == {"A1B2C3": "A3"}
    assert adsb_traffic.categories(None) == {}
    c = Clock()
    a = adsb_traffic.Aircraft(clock=c)
    a.feed(sbs("a1b2c3", alt="3500"))
    assert a.lacking()
    a.due()
    c.now += 1
    a.set_categories({"A1B2C3": "A3", "999999": "A1"})
    assert not a.lacking()
    assert [d["category"] for _, d in a.due()] == ["A3"]                       # the change is published
    a.set_categories({"A1B2C3": "A3"})
    c.now += 1
    assert a.due() == []                                                       # unchanged: nothing


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_aircraft_are_built_from_their_messages_coalesced_and_aged_out():
    c = Clock()
    a = adsb_traffic.Aircraft(clock=c)
    a.feed(sbs("a1b2c3", call="N0CALL"))
    a.feed(sbs("a1b2c3", alt="3500", lat="47.5", lon="-122.3"))
    out = a.due()
    assert [t for t, _ in out] == ["traffic.adsb.a1b2c3"]
    row = out[0][1]
    assert (row["call"], row["alt_ft"], row["lat"], row["via"], row["type"]) == ("N0CALL", 3500, 47.5, "adsb", "aircraft")
    a.feed(sbs("a1b2c3", alt="3600"))
    assert a.due() == []                                   # within COALESCE_S: one event for a burst
    c.now += adsb_traffic.COALESCE_S
    assert a.due()[0][1]["alt_ft"] == 3600
    a.feed(sbs("a1b2c3", alt="3600"))                      # nothing new: nothing to say
    c.now += adsb_traffic.COALESCE_S
    assert a.due() == []
    c.now += adsb_traffic.EXPIRE_S + 1
    assert a.due() == [("traffic.adsb.a1b2c3", {"gone": True})]


def test_an_emergency_squawk_is_an_emergency():
    row = adsb_traffic.row("A1", {"squawk": "7700"}, 1.0)
    assert row["emergency"] is True and row["squawk"] == "7700"                # TRAFFIC writes the comment
    assert adsb_traffic.row("A1", {"emergency_flag": True}, 1.0)["emergency"] is True
    assert adsb_traffic.row("A1", {"squawk": "1200"}, 1.0)["emergency"] is False


# -- the sources host and who runs it --------------------------------------------------

def test_the_host_runs_installed_sources_and_restarts_when_they_change():
    assert sources.declared()["adsb"] == "oasis.plugins.adsb.traffic:Source"
    started = []
    host = sources.Host(traffic_path="/nonexistent", state_path="/nonexistent",
                        entry=lambda ref: (lambda publish: started.append(ref) or object()))
    host.load({"adsb", "gps"})
    assert started == ["oasis.plugins.adsb.traffic:Source"] and host.running == {"adsb"}
    host._plugins({"data": {"installed": ["adsb", "gps", "bluetooth"]}})
    assert host.stop is False                              # the same traffic sources
    host._plugins({"data": {"installed": ["gps"]}})
    assert host.stop is True                               # ADS-B removed: start again without it


def test_a_source_answers_its_calls_and_a_summary_goes_to_oasis_state():
    class Src:
        calls = ("nwr.ack",)

        def __init__(self, publish):
            self.publish = publish

        def handle(self, call, args, source):
            return {"call": call, "args": args}
    host = sources.Host(traffic_path="/nonexistent", state_path="/nonexistent", entry=lambda ref: Src)
    host.load({"nwr"})
    assert host.traffic.provides == ["nwr.ack"]
    assert host._request("nwr.ack", {"ids": ["a"]}, "oasis-web") == {"call": "nwr.ack", "args": {"ids": ["a"]}}
    sent = []
    host.traffic.send = lambda topic, data: sent.append(("traffic", topic))
    host.control.send = lambda topic, data: sent.append(("state", topic))
    host.publish("traffic.nwr.a", {})
    host.publish("nwr.alerts", {})
    assert sent == [("traffic", "traffic.nwr.a"), ("state", "nwr.alerts")]


def test_the_reconciler_keeps_the_bus_and_its_sources_while_traffic_is_installed():
    assert ("traffic", ["oasis-traffic.service", "oasis-traffic-sources.service"]) in services.kept_running({"traffic"})
    assert not any(sid == "traffic" for sid, _ in services.kept_running({"adsb", "gps"}))   # traffic itself decides


def test_the_units_run_the_operators_venv_even_from_the_root_workers_copy(tmp_path, monkeypatch):
    # 2.263.1: the worker runs on /usr/bin/python3, which has no oasis; units named
    # sys.executable and oasis-traffic-sources failed "No module named 'oasis'" (.46).
    import sys
    from oasis.common import paths
    from oasis.plugins.traffic import install
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path / "oasis-station")
    written = {}
    ctx = features.Context(lambda line: None, {}, dry_run=True)
    ctx.payload = {"user": "op"}
    monkeypatch.setattr(ctx, "write_root_file", lambda path, text, *a, **k: written.__setitem__(path, text))
    install.refresh(ctx)
    venv = tmp_path / "oasis-station" / ".venv" / "bin" / "python"
    assert len(written) == 2
    for text in written.values():
        assert f"ExecStart={venv} -m oasis.plugins.traffic" in text and "/usr/bin/python3" not in text


def test_traffic_writes_its_units_and_the_plugins_that_hear_need_it():
    from oasis.plugins.traffic import install
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.payload = {"user": "op"}
    install.install(ctx)
    assert any("oasis-traffic.service" in ln for ln in lines) and any("oasis-traffic-sources.service" in ln for ln in lines)
    assert "-m oasis.plugins.traffic\n" in install.bus_unit("op", "/r", "/py", "/d")
    assert "-m oasis.plugins.traffic.sources" in install.sources_unit("op", "/r", "/py", "/d")
    for pid in sources.declared():                          # every plugin with a source, but traffic's own (its alerts)
        assert pid == "traffic" or "traffic" in features.manifest(pid).get("needs", []), pid


# -- the recorder ------------------------------------------------------------------------

from oasis.plugins.traffic import recorder as rec_mod


def ev(sid, **data):
    return {"topic": f"traffic.{sid}", "data": dict({"source": "adsb", "call": "N0CALL", "type": "aircraft"}, **data)}


def put(r, env):
    return r.record(env["topic"], env["data"])


def test_the_recorder_keeps_one_row_per_station_and_meaningful_records(tmp_path):
    c = Clock()
    r = rec_mod.Recorder(path=tmp_path / "traffic.db", clock=c, start=False)
    put(r, ev("adsb.a1", heard_at=1000.0, alt_ft=3500, lat=47.5, lon=-122.3))
    put(r, ev("adsb.a1", heard_at=1001.0, alt_ft=3520, lat=47.5, lon=-122.3))      # 20 ft, same place: no record
    put(r, ev("adsb.a1", heard_at=1002.0, alt_ft=3700, lat=47.5, lon=-122.3))      # climbed: a record
    put(r, {"topic": "traffic.adsb.a1", "data": {"gone": True}})                    # gone is not forgotten
    r.flush()
    conn = rec_mod.connect(tmp_path / "traffic.db")
    rows = rec_mod.heard_since(conn, 0)
    assert len(rows) == 1 and (rows[0]["key"], rows[0]["first_heard"], rows[0]["last_heard"]) == ("adsb.a1", 1000.0, 1002.0)
    assert [x["alt_ft"] for x in rec_mod.records(conn, "adsb.a1")] == [3500, 3700]
    put(r, ev("adsb.a1", heard_at=1100.0, alt_ft=3700, lat=47.5, lon=-122.3))      # a minute on: a record
    r.flush()
    rows = rec_mod.heard_since(conn, 0)
    assert (rows[0]["first_heard"], rows[0]["last_heard"]) == (1000.0, 1100.0)     # first heard is kept across batches
    assert len(rec_mod.records(conn, "adsb.a1")) == 3
    conn.close()


def test_the_same_beacon_heard_another_way_is_a_record(tmp_path):
    r = rec_mod.Recorder(path=tmp_path / "traffic.db", clock=Clock(), start=False)
    put(r, ev("aprs.n0call-6", heard_at=1000.0, lat=47.5, lon=-122.3, via="is"))    # from the internet first
    put(r, ev("aprs.n0call-6", heard_at=1001.0, lat=47.5, lon=-122.3, via="rf"))    # then on the air: the list turns RF
    put(r, ev("aprs.n0call-6", heard_at=1002.0, lat=47.5, lon=-122.3, via="rf"))    # an unchanged repeat: no record
    r.flush()
    conn = rec_mod.connect(tmp_path / "traffic.db")
    assert [x["via"] for x in rec_mod.records(conn, "aprs.n0call-6")] == ["is", "rf"]
    conn.close()


def test_records_older_than_retention_are_pruned(tmp_path):
    c = Clock()
    r = rec_mod.Recorder(path=tmp_path / "traffic.db", clock=c, start=False)
    put(r, ev("adsb.old", heard_at=1000.0, lat=47.5, lon=-122.3))
    r.flush()
    c.now = 1000.0 + rec_mod.RETAIN_H * 3600 + 10
    r.next_prune = 0
    put(r, ev("adsb.new", heard_at=c.now, lat=47.5, lon=-122.3))
    r.flush()
    conn = rec_mod.connect(tmp_path / "traffic.db")
    assert [x["key"] for x in rec_mod.heard_since(conn, 0)] == ["adsb.new"]
    assert rec_mod.records(conn, "adsb.old") == []
    conn.close()


def test_a_failed_write_keeps_the_batch(tmp_path, monkeypatch):
    import sqlite3
    r = rec_mod.Recorder(path=tmp_path / "traffic.db", start=False)
    put(r, ev("adsb.a1", heard_at=1000.0))
    monkeypatch.setattr(r, "_write", lambda heard, track: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O")))
    with pytest.raises(sqlite3.OperationalError):
        r.flush()
    assert "adsb.a1" in r.heard and r.track


def test_the_history_api_reads_the_recorder(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"traffic"})     # its routes answer while it is installed
    from oasis.server.app import create_app
    monkeypatch.setattr(rec_mod, "db_path", lambda: tmp_path / "traffic.db")
    c = create_app().test_client()
    assert c.get("/api/traffic").get_json() == {"ok": True, "stations": []}       # nothing recorded yet
    r = rec_mod.Recorder(path=tmp_path / "traffic.db", start=False)
    put(r, ev("adsb.a1", heard_at=time.time(), alt_ft=3500))
    r.flush()
    stations = c.get("/api/traffic?minutes=15").get_json()["stations"]
    assert [s["key"] for s in stations] == ["adsb.a1"]
    assert c.get("/api/traffic/records?id=adsb.a1").get_json()["records"][0]["alt_ft"] == 3500
    assert c.get("/api/traffic?minutes=x").status_code == 400
    put(r, {"topic": "traffic.nwr.b2", "data": {"type": "alert", "source": "nwr", "heard_at": time.time()}})
    r.flush()
    assert [s["key"] for s in c.get("/api/traffic?minutes=15&type=alert").get_json()["stations"]] == ["nwr.b2"]


def test_every_row_carries_its_record_count_and_restarts_keep_it(tmp_path):
    c = Clock()
    c.now = time.time()
    r = rec_mod.Recorder(path=tmp_path / "traffic.db", clock=c, start=False)
    assert put(r, ev("adsb.a1", heard_at=c.now, alt_ft=3500))["records"] == 1
    assert put(r, ev("adsb.a1", heard_at=c.now + 1, alt_ft=3520))["records"] == 1      # not kept: same count
    assert put(r, ev("adsb.a1", heard_at=c.now + 2, alt_ft=3700))["records"] == 2
    r.flush()
    again = rec_mod.Recorder(path=tmp_path / "traffic.db", clock=c)                     # a restart counts from the file
    assert again.counts == {"adsb.a1": 2}
    assert put(again, ev("adsb.a1", heard_at=c.now + 3, alt_ft=3900))["records"] == 3
    c.now += rec_mod.RETAIN_H * 3600 + 10
    again.flush()
    conn = rec_mod.connect(tmp_path / "traffic.db")
    again.prune(conn, c.now)                                                             # pruned: counted again
    conn.close()
    assert again.counts == {}


def test_the_host_records_what_it_publishes_and_nothing_comes_back():
    class Rec:
        def record(self, topic, data):
            return dict(data, records=7)
    host = sources.Host(traffic_path="/nonexistent", state_path="/nonexistent", entry=lambda ref: None, recorder=Rec())
    assert host.traffic.subscribe == []                    # no echo of every station
    sent = []
    host.traffic.send = lambda topic, data: sent.append(data)
    host.publish("traffic.adsb.a1", {"call": "N0CALL"})
    assert sent == [{"call": "N0CALL", "records": 7}]


def test_records_limit_keeps_newest_and_breaks_ties_by_insertion(tmp_path):
    with rec_mod.connect(tmp_path / "test.db") as conn:
        for index, at in enumerate([5, 1, 2, 5, 4, 4]):
            conn.execute("INSERT INTO track(id,t,data) VALUES (?,?,?)", ("x", at, json.dumps({"i": index})))
        assert [r["i"] for r in rec_mod.records(conn, "x", 3)] == [5, 0, 3]
    conn.close()
