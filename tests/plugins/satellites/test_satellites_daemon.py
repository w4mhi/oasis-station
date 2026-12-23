"""oasis-satpredict (plugins/satellites/__main__.py) over HTTP, against a temp
data folder, and the operator's settings (settings.py)."""
import calendar
import json
import threading
import urllib.error
import urllib.request

import pytest

pytest.importorskip("sgp4")
from oasis.common import db  # noqa: E402
from oasis.plugins.satellites import __main__ as daemon, roster, settings  # noqa: E402

ISS = {"norad": 25544, "name": "ISS", "designator": None, "orbit": "LEO", "status": "alive",
       "labels": ["VOICE", "FM", "CREWED"], "downlinks": [{"mode": "FM", "freq_mhz": 145.8, "uplink_mhz": 145.99}],
       "l1": "1 25544U 98067A   08264.51782528 -.00002182  00000-0 -11606-4 0  2927",
       "l2": "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.72125391563537"}
NOW = calendar.timegm((2008, 9, 20, 13, 0, 0))


def test_settings_are_checked_and_kept(tmp_path):
    path = tmp_path / "s" / settings.FILE
    assert settings.load(path) == {"monitored": [], "min_elev": 10.0, "use_mask": True, "decode_after": "hand"}       # decoding by hand
    assert settings.save({"monitored": [7530, 25544, 7530], "min_elev": 15}, path) == {
        "monitored": [7530, 25544], "min_elev": 15.0, "use_mask": True, "decode_after": "hand"}
    assert settings.load(path)["monitored"] == [7530, 25544]
    assert settings.save({"decode_after": "auto"}, path)["decode_after"] == "auto"
    for bad in ({"min_elev": 75}, {"min_elev": "high"}, {"monitored": ["ISS"]}, {"monitored": [True]}, [], {"decode_after": "now"}, {"use_mask": "yes"}):
        with pytest.raises(ValueError):
            settings.clean(bad)


@pytest.fixture
def served(tmp_path):
    roster.save({"built_at": "2008-09-20T00:00:00Z", "count": 1, "satellites": [ISS]}, tmp_path / "satellites" / "roster.json")
    conn = db.connect(tmp_path / "state.db")
    db.set_station_settings(conn, {"latitude": 41.71, "longitude": -72.73})
    conn.close()
    sky = daemon.Sky(tmp_path, clock=lambda: NOW)
    srv = daemon.Server(sky, ("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", tmp_path, srv
    srv.shutdown()
    srv.server_close()


def get(base, path, origin=None):
    req = urllib.request.Request(base + path, headers={"Origin": origin} if origin else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read()), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), e.headers


def test_status_roster_and_the_passes(served):
    base, data, _ = served
    code, st, _ = get(base, "/status")
    assert code == 200 and st["present"] and st["count"] == 1 and st["station"] == {"lat": 41.71, "lon": -72.73}
    assert st["min_elev"] == 10.0 and 0 < st["tle_age_days"] < 1
    _, ro, _ = get(base, "/roster")
    assert ro["satellites"][0]["norad"] == 25544 and "l1" not in ro["satellites"][0] and ro["satellites"][0]["epoch"]
    _, ps, _ = get(base, "/passes?hours=24")
    passes = ps["passes"]["25544"]
    assert passes and all(p["max_el"] >= 10 and p["aos"] < NOW + 24 * 3600 for p in passes)
    settings.save({"min_elev": 40}, data / "satellites" / settings.FILE)
    _, ps40, _ = get(base, "/passes?hours=24")
    assert ps40["min_elev"] == 40 and all(p["max_el"] >= 40 for p in ps40["passes"]["25544"])


def test_positions_track_and_sky(served):
    base, _, _ = served
    _, pos, _ = get(base, "/positions?seconds=60&step=10")
    pts = pos["sats"]["25544"]
    assert pos["t0"] == NOW and pos["step"] == 10 and len(pts) == 7 and len(pts[0]) == 6
    _, tr, _ = get(base, "/track/25544")
    assert len(tr["past"]) > 150 and len(tr["next"]) > 150
    _, ps, _ = get(base, "/passes")
    p = ps["passes"]["25544"][0]
    _, sk, _ = get(base, f"/sky/25544?aos={p['aos']}&los={p['los']}")
    assert sk["path"][0][0] == p["aos"]
    assert get(base, "/track/1")[0] == 404 and get(base, "/sky/25544?aos=5&los=1")[0] == 400


def test_only_this_host_may_read_it_from_a_page(served):
    base, _, _ = served
    _, _, h = get(base, "/status", origin="http://127.0.0.1:8083")
    assert h["Access-Control-Allow-Origin"] == "http://127.0.0.1:8083"
    _, _, h = get(base, "/status", origin="http://evil.example")
    assert "Access-Control-Allow-Origin" not in h


def test_no_roster_or_no_position_says_so(tmp_path):
    sky = daemon.Sky(tmp_path, clock=lambda: NOW)
    srv = daemon.Server(sky, ("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert get(base, "/status")[1]["present"] is False
        code, body, _ = get(base, "/passes")
        assert code == 503 and body["code"] == "satellites.no_roster"
        roster.save({"count": 1, "satellites": [ISS]}, tmp_path / "satellites" / "roster.json")
        code, body, _ = get(base, "/passes")
        assert code == 503 and body["code"] == "satellites.no_station"
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_position_request_is_bounded_whatever_it_asks():
    # The audit, 2026-10-08 (finding 7).
    assert daemon.position_window(180, 10) == (180, 10)                  # what the page asks: as asked
    assert daemon.position_window(600, 1) == (daemon.MAX_SECONDS, daemon.MIN_STEP)
    seconds, step = daemon.position_window(10 ** 6, 0)
    assert seconds // step + 1 <= 61
    assert daemon.position_window(-5, 999) == (0, 60)


def test_the_mask_counts_only_while_it_is_used(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    db.set_station_settings(conn, {"latitude": 41.71, "longitude": -72.73})
    conn.close()
    doc = {"lat": 41.71, "lon": -72.73, "step": 2, "mask": [5.0] * 180, "dist_km": [1.0] * 180}
    (tmp_path / "satellites").mkdir()
    (tmp_path / "satellites" / "horizon.json").write_text(json.dumps(doc))
    sky = daemon.Sky(tmp_path, clock=lambda: NOW)
    assert sky.horizon()["mask"] == doc["mask"]
    settings.save({"use_mask": False}, tmp_path / "satellites" / settings.FILE)
    assert sky.horizon() is None                               # MASK off: the minimum elevation alone
    settings.save({"use_mask": True}, tmp_path / "satellites" / settings.FILE)
    assert sky.horizon()["mask"] == doc["mask"]


# -- a day of passes: who computes it, and when (2026-10-25) ------------------------------

@pytest.fixture
def sky_at(tmp_path, monkeypatch):
    """A Sky over ISS whose clock the test moves, recording each search as (from, to)."""
    roster.save({"built_at": "2008-09-20T00:00:00Z", "count": 1, "satellites": [ISS]}, tmp_path / "satellites" / "roster.json")
    conn = db.connect(tmp_path / "state.db")
    db.set_station_settings(conn, {"latitude": 41.71, "longitude": -72.73})
    conn.close()
    clock = {"t": NOW}
    calls = []
    real = daemon.predict.extend

    def counted(*a, **k):
        calls.append((a[2]["t"], a[3]))
        return real(*a, **k)
    monkeypatch.setattr(daemon.predict, "extend", counted)
    return daemon.Sky(tmp_path, clock=lambda: clock["t"]), clock, calls, tmp_path


def test_a_request_is_served_the_day_it_has_and_only_the_keeper_refreshes_it(sky_at):
    sky, clock, calls, _ = sky_at
    first = sky.day()
    assert len(calls) == 1                                   # none yet: the first asker computes
    clock["t"] += daemon.PASSES_EVERY_S + 60
    assert sky.day() is first and len(calls) == 1            # old, but a request never waits on a refresh
    stopped = sky.cursors[25544]["t"]
    assert sky.day(refresh=True) is not first and len(calls) == 2
    assert calls[1] == (stopped, clock["t"] + daemon.MAX_HOURS * 3600 + daemon.MARGIN_S)   # only the time it lacked


def test_new_settings_are_computed_for_at_once_whoever_asks(sky_at):
    sky, _, calls, data = sky_at
    sky.day()
    settings.save({"min_elev": 40}, data / "satellites" / settings.FILE)
    assert all(p["max_el"] >= 40 for p in sky.day()[25544]) and len(calls) == 2


def test_one_computation_at_a_time(sky_at, monkeypatch):
    sky, _, calls, _ = sky_at
    real = daemon.predict.extend
    started = threading.Event()

    def slow(*a, **k):
        started.set()
        threading.Event().wait(0.3)
        return real(*a, **k)
    monkeypatch.setattr(daemon.predict, "extend", slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(sky.day())) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 3 and got[0] is got[1] is got[2] and len(calls) == 1   # once: the others waited for it


def test_the_day_is_24_hours_whole_until_the_next_refresh(sky_at):
    sky, clock, calls, _ = sky_at
    srv = daemon.Server(sky, ("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        _, ps, _ = get(base, "/passes?hours=48")             # more than a day is not served
        assert ps["passes"]["25544"] and all(p["aos"] < NOW + daemon.MAX_HOURS * 3600 for p in ps["passes"]["25544"])
        # Computed past the day by the margin: a refresh up to 15 minutes late still covers 24 h.
        assert calls == [(daemon.predict.cursor(NOW)["t"], NOW + daemon.MAX_HOURS * 3600 + daemon.MARGIN_S)]
        assert daemon.MARGIN_S > daemon.PASSES_EVERY_S
        first = sky.day()[25544][0]
        clock["t"] = first["los"] + 1                       # a pass over since: no longer served
        over = [p for p in sky.day()[25544] if p["los"] <= clock["t"]]
        _, ps, _ = get(base, "/passes?hours=24")
        assert over and not {p["aos"] for p in over} & {p["aos"] for p in ps["passes"]["25544"]}
    finally:
        srv.shutdown()
        srv.server_close()
