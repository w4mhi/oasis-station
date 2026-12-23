"""The aprs plugin: the feed (configure, relay, flow), the GrayWolf traffic
source, and the installer."""
import importlib.machinery
import importlib.util
import io
import json
import sqlite3
import time
from pathlib import Path

import pytest

from oasis.common import features
from oasis.plugins.aprs import feed, flow, install, traffic

HELPER_PATH = Path(features.folder("aprs")) / "aprs-feed-configure"


def helper():
    loader = importlib.machinery.SourceFileLoader("aprs_feed_configure", str(HELPER_PATH))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("aprs_feed_configure", loader))
    loader.exec_module(mod)
    return mod


# -- the feed -------------------------------------------------------------------------

def test_the_helper_tunes_the_connected_dongle_to_the_stations_frequency(tmp_path):
    h = helper()
    env = tmp_path / "oasis-aprs-feed"
    assert h.main(["--device", "rtl-sdr-1", "--identity", "00000001", "--params", '{"gain": "auto", "ppm": -3}',
                   "--station", '{"aprs_frequency": 144.8}'], env=str(env)) == 0
    text = env.read_text()
    assert "SERIAL=00000001" in text and "FREQ_MHZ=144.8000" in text and "GAIN=auto" in text and "PPM=-3" in text
    assert h.main(["--device", "x", "--identity", "0;rm", "--station", "{}"], env=str(env)) == 2
    assert h.main(["--device", "x", "--identity", "01", "--station", '{"aprs_frequency": 430}'], env=str(env)) == 2


def test_the_helper_addresses_the_pluto_by_name_not_a_serial(tmp_path):
    h = helper()
    env = tmp_path / "oasis-aprs-feed"
    assert h.main(["--device", "pluto", "--params", '{"gain": "40"}', "--station", '{"aprs_frequency": 144.39}'],
                  env=str(env)) == 0
    text = env.read_text()
    assert "SOURCE=pluto:ip:pluto.local\nSERIAL=\n" in text and "GAIN=40" in text
    assert h.main(["--device", "rtl-sdr-1", "--identity", "00000001", "--station", "{}"], env=str(env)) == 0
    assert "SOURCE=rtl\nSERIAL=00000001\n" in env.read_text()


def test_the_plutos_audio_carries_the_afsk_tones():
    np = pytest.importorskip("numpy")
    from oasis.plugins.radio import fm, sources
    rate = fm.RATE * fm.DECIM
    t = np.arange(int(rate * 0.2)) / rate
    tone = np.where(t < 0.1, 1200.0, 2200.0)                            # mark, then space
    phase = 2 * np.pi * (rate // 4) * t + 2 * np.pi * 3000 * np.cumsum(np.sin(2 * np.pi * np.cumsum(tone) / rate)) / rate
    iq = 0.5 * np.exp(1j * phase)
    raw = np.empty(iq.size * 2, dtype="<i2")
    raw[0::2], raw[1::2] = np.round(iq.real * 2047), np.round(iq.imag * 2047)
    pluto = sources.PlutoSource(run=lambda argv: "")
    audio = np.frombuffer(fm.Demodulated(io.BytesIO(raw.tobytes()), pluto).read(10 ** 7), dtype="<i2").astype(float)
    assert audio.size == pytest.approx(feed.RATE * 0.2, rel=0.02)          # 48 kHz out of 2.304 MS/s
    for half, want in ((audio[: audio.size // 2], 1200), (audio[audio.size // 2:], 2200)):
        spec = np.abs(np.fft.rfft(half[500:]))
        freqs = np.fft.rfftfreq(half[500:].size, 1 / feed.RATE)
        assert abs(freqs[spec.argmax()] - want) < 40


def test_the_feed_command_never_reads_a_serial_as_an_index_nor_auto_as_zero_gain():
    cmd = feed.command("144.39", "auto", "0", ["-d", "1"])
    assert cmd[:3] == ["rtl_fm", "-f", "144.3900M"] and "-g" not in cmd and cmd[-3:] == ["-d", "1", "-"]
    assert feed.command("144.39", "32.8", "2", ["-d", "0"])[7:9] == ["-g", "32.8"]


def test_the_relay_forwards_every_byte_and_counts_samples():
    sent, stats = [], []
    clock = iter([0, 1, 2, 6, 7, 8]).__next__
    stream = io.BytesIO(b"\x00" * (feed.CHUNK * 3))
    feed.relay(stream, sent.append, lambda sps, now: stats.append(round(sps)), clock=clock, wall=lambda: 1.0)
    assert sum(len(d) for d in sent) == feed.CHUNK * 3 and all(len(d) <= feed.CHUNK for d in sent)
    assert stats[0] == 0 and stats[1] == round(feed.CHUNK * 3 / 2 / 6)


def test_the_flow_is_the_feeds_own_count(tmp_path):
    stats = tmp_path / "stats.json"
    assert flow.measure(stats)["flowing"] is None                      # not running
    stats.write_text(json.dumps({"samples_per_s": 48000, "device": "00000001", "at": time.time()}))
    got = flow.measure(stats)
    assert (got["flowing"], got["level"], got["device"]) == (True, 1.0, "00000001")
    assert got["reading"] == {"key": "aprs.reading", "vars": {"khz": 48}} and got["lead"] is None
    stats.write_text(json.dumps({"samples_per_s": 0, "device": "00000001", "at": time.time()}))
    assert flow.measure(stats)["flowing"] is False                     # rtl_fm hung: SILENT
    stats.write_text(json.dumps({"samples_per_s": 48000, "device": "00000001", "at": time.time() - 60}))
    assert (flow.measure(stats)["flowing"], flow.measure(stats)["level"]) == (False, 0.0)   # the relay stopped


# -- GrayWolf's stations onto the traffic bus --------------------------------------------

def graywolf_db(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE stations (key TEXT PRIMARY KEY, callsign TEXT, is_object INTEGER, symbol TEXT, comment TEXT, last_heard TEXT);
        CREATE TABLE positions (id INTEGER PRIMARY KEY, station_key TEXT, timestamp TEXT, lat REAL, lon REAL, alt REAL,
                                has_alt INTEGER DEFAULT 1, speed REAL, course REAL, has_course INTEGER, comment TEXT, via TEXT, path TEXT);
    """)
    conn.executemany("INSERT INTO stations VALUES (?,?,?,?,?,?)", [
        ("stn:N0CALL-9", "N0CALL-9", 0, "/>", "mobile", None), ("obj:EOC", "EOC", 1, "\\E", "", None)])
    return conn


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def test_new_positions_become_rows_latest_per_station_via_per_packet(tmp_path):
    db = tmp_path / "graywolf-history.db"
    conn = graywolf_db(db)
    now = time.time()
    conn.executemany("INSERT INTO positions (station_key, timestamp, lat, lon, alt, speed, course, has_course, comment, via, path)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
                         ("stn:N0CALL-9", iso(now - 60), 41.6, -72.8, 100.0, 30.0, 90.0, 1, "", "is", '["TCPIP"]'),
                         ("stn:N0CALL-9", iso(now - 10), 41.7, -72.8, 120.0, 35.0, 92.0, 1, "on the road", "rf",
                          '["N0CALL-2*","WIDE2-1"]'),
                         ("obj:EOC", iso(now - 5), 41.8, -72.7, None, None, None, 0, "", "rf", "not json")])
    conn.commit()
    reader = traffic.Reader()
    by = {r["call"]: r for r in reader.read(conn)}
    assert set(by) == {"N0CALL-9", "EOC"}
    w = by["N0CALL-9"]
    assert (w["via"], w["lat"], w["alt_ft"], w["speed_kt"], w["course"], w["comment"]) == ("rf", 41.7, 394, 35.0, 92.0, "on the road")
    assert (by["EOC"]["type"], by["EOC"]["course"], by["EOC"]["alt_ft"]) == ("object", None, None)
    assert (w["path"], by["EOC"]["path"]) == (["N0CALL-2*", "WIDE2-1"], None)      # the packet's own path
    assert (traffic.hops("[]"), traffic.hops(None)) == ([], None)                   # heard with none / not known
    assert reader.read(conn) == []                                     # nothing new
    assert traffic.topic("N0CALL-9") == "traffic.aprs.n0call-9"
    conn.close()


def test_a_position_rewritten_in_place_is_still_news(tmp_path):
    # .46, 2026-10-06: GrayWolf rewrites a station's row when it has not moved (row 38
    # kept its id and took a new time, between rows from four days before); reading
    # only new ids missed 655 of 2656 positions in 5 hours, the digipeaters among them.
    conn = graywolf_db(tmp_path / "g.db")
    now = time.time()
    conn.execute("INSERT INTO positions (id, station_key, timestamp, lat, lon, via) VALUES (38, 'stn:N0CALL-9', ?, 41.6, -72.7, 'rf')",
                 (iso(now - 4 * 86400),))
    conn.execute("INSERT INTO positions (id, station_key, timestamp, lat, lon, via) VALUES (900, 'obj:EOC', ?, 41.8, -72.7, 'rf')",
                 (iso(now - 60),))
    conn.execute("UPDATE stations SET last_heard = 'a'")
    reader = traffic.Reader()
    assert {r["call"] for r in reader.read(conn)} == {"N0CALL-9", "EOC"}
    conn.execute("UPDATE positions SET timestamp = ? WHERE id = 38", (iso(now),))
    conn.execute("UPDATE stations SET last_heard = 'b' WHERE key = 'stn:N0CALL-9'")
    rows = reader.read(conn)
    assert [r["call"] for r in rows] == ["N0CALL-9"] and rows[0]["heard_at"] == pytest.approx(now, abs=1)
    conn.execute("UPDATE stations SET last_heard = 'c' WHERE key = 'stn:N0CALL-9'")       # a status packet, no new position
    assert reader.read(conn) == []
    conn.close()


def test_a_station_unheard_for_an_hour_is_gone():
    sent = []
    clock = [1000.0]
    s = traffic.Source(lambda t, d: sent.append((t, d)), start=False, clock=lambda: clock[0])
    s.take([{"call": "N0CALL-9", "heard_at": 1000.0}])
    clock[0] += traffic.EXPIRE_S + 1
    s.expire()
    assert sent[-1] == ("traffic.aprs.n0call-9", {"gone": True}) and s.heard == {}


def test_graywolf_timestamps_read_either_way():
    assert traffic.epoch(1790000000) == 1790000000.0
    assert traffic.epoch(1790000000000) == 1790000000.0                 # milliseconds
    assert traffic.epoch("2026-10-02T10:00:00Z") == pytest.approx(1790935200.0)
    assert traffic.epoch("garbage") is None


# -- install ---------------------------------------------------------------------------

def test_graywolf_is_pinned_and_comes_through_ctx_download(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.manifest = features.manifest("aprs")
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "armhf")              # 0.14.14 has an armhf build
    install.install(ctx)
    assert any("graywolf_0.14.14_armhf.deb" in ln for ln in lines)
    assert ctx.manifest["downloads"]["graywolf"]["version"] == "0.14.14"


def test_install_leaves_graywolf_to_the_reconciler_and_feed_is_its_own(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.payload = {"user": "op"}
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
    ctx.manifest = features.manifest("aprs")
    install.install(ctx)
    assert "$ systemctl disable --now graywolf.service" in lines and not any("aprs-feed" in ln for ln in lines)
    assert any("graywolf.service.d/oasis.conf" in ln for ln in lines) and "Restart=no" in install.DROPIN_TEXT
    assert all(s["ok"] for s in ctx.steps) and not any("oasis-traffic" in ln for ln in lines)   # traffic's own install
    feed = []
    fctx = features.Context(feed.append, {}, dry_run=True)
    fctx.payload, fctx.manifest = {"user": "op"}, features.manifest("aprs.feed")
    install.install_feed(fctx)
    assert any("oasis-aprs-feed.service" in ln for ln in feed) and any("aprs-feed-configure" in ln for ln in feed)
    unit = install.feed_unit("op", "/r")
    assert "User=op" in unit and "EnvironmentFile=/etc/default/oasis-aprs-feed" in unit and "Restart" not in unit
    assert "ExecStart=/usr/bin/python3 -m oasis.plugins.aprs.feed" in unit and "PYTHONPATH=/r/src" in unit


def test_both_installers_free_port_8080_for_graywolf(monkeypatch):
    # dump1090-fa depends on lighttpd (SkyAware on 8080): GrayWolf could not bind (.46).
    from oasis.plugins.adsb import install as adsb_install
    for mod in (install, adsb_install):
        lines = []
        ctx = features.Context(lines.append, {}, dry_run=True)
        ctx.payload = {"user": "op"}
        ctx.manifest = features.manifest(mod.__name__.split(".")[2])
        monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
        monkeypatch.setattr(ctx, "apt_install", lambda *p: None)
        mod.install(ctx)
        assert "$ systemctl disable --now lighttpd.service" in lines, mod.__name__


def test_graywolf_0_14_14s_shape_no_altitude_and_nanoseconds(tmp_path):
    # Read on .46: alt is 0 when unknown (has_alt says), timestamps carry nanoseconds.
    conn = graywolf_db(tmp_path / "g.db")
    conn.execute("INSERT INTO positions (station_key, timestamp, lat, lon, alt, has_alt, speed, course, has_course, comment, via)"
                 " VALUES ('stn:N0CALL-9', '2026-10-02 17:45:02.526251751+00:00', 41.65, -72.77, 0, 0, 0, 0, 0, 'Anytown', 'rf')")
    rows = traffic.Reader().read(conn)
    assert rows[0]["alt_ft"] is None and rows[0]["heard_at"] == pytest.approx(1790963102.526, abs=0.01)
    conn.close()


def test_a_comment_that_is_not_utf8_never_stops_the_feed(tmp_path):
    # .46, 2026-10-02: one station's mangled Mic-E comment failed every read
    # after it, and TRAFFIC stopped hearing APRS for an hour.
    db = tmp_path / "graywolf-history.db"
    conn = graywolf_db(db)
    conn.execute("INSERT INTO positions (station_key, timestamp, lat, lon, comment, via) VALUES (?,?,?,?,?,?)",
                 ("stn:N0CALL-9", iso(time.time()), 41.7, -72.8, b"146.820MHr\xb3\x01 -060".decode("latin-1"), "rf"))
    conn.execute("UPDATE positions SET comment = CAST(? AS TEXT)", (b"146.820MHr\xb3 -060",))
    conn.commit()
    conn.close()
    src = traffic.Source(lambda t, d: None, db=str(db), start=False)
    ro = src._open()
    rows = traffic.Reader().read(ro)
    assert len(rows) == 1 and rows[0]["comment"].startswith("146.820MHr�")
    ro.close()


def test_an_argument_the_helper_does_not_know_is_ignored(tmp_path):
    h = helper()
    env = tmp_path / "oasis-aprs-feed"
    assert h.main(["--device", "rtl-sdr-1", "--identity", "00000001", "--station", "{}",
                   "--added-later", "x"], env=str(env)) == 0


# -- FEED's audio is TUNE's: gain, ppm, FIR and volume, all the SDR's (2026-10-05) --

def test_the_helper_passes_fir_and_volume_and_refuses_bad_ones(tmp_path):
    h = helper()
    env = tmp_path / "oasis-aprs-feed"
    assert h.main(["--device", "rtl-sdr-1", "--identity", "00000001", "--station", "{}"], env=str(env)) == 0
    assert "FIR=off\n" in env.read_text() and "VOL=1.0\n" in env.read_text()      # unset: as FEED always ran
    assert h.main(["--device", "rtl-sdr-1", "--identity", "00000001", "--station", "{}",
                   "--params", '{"fir": "3", "vol": 0.5}'], env=str(env)) == 0
    assert "FIR=3\n" in env.read_text() and "VOL=0.5\n" in env.read_text()
    for bad in ('{"fir": "3; rm"}', '{"fir": "10"}', '{"vol": 0}', '{"vol": "x"}', '{"vol": 9}'):
        assert h.main(["--device", "rtl-sdr-1", "--identity", "00000001", "--station", "{}", "--params", bad],
                      env=str(env)) == 2, bad


def test_the_feed_command_carries_the_fir_filter():
    assert "-F" not in feed.command("144.39", "32.8", "0", ["-d", "0"], fir="off")
    cmd = feed.command("144.39", "32.8", "0", ["-d", "0"], fir="3")
    assert cmd[cmd.index("-F") + 1] == "3" and cmd[-1] == "-"


def test_the_feed_scales_its_audio_and_measures_the_level():
    import array
    pcm = array.array("h", [16000, -16000] * 960).tobytes()
    s = feed.Scaled(io.BytesIO(pcm), 0.5)
    out = array.array("h", s.read(feed.CHUNK))
    assert out[:2].tolist() == [8000, -8000] and s.take_level() == 24 and s.take_level() == 0


def test_the_flow_reads_the_audio_level_when_the_feed_sends_it(tmp_path):
    stats = tmp_path / "stats.json"
    stats.write_text(json.dumps({"samples_per_s": 48000, "device": "00000001", "at": time.time(), "audio": 52}))
    got = flow.measure(stats)
    assert got["level"] == 0.52 and got["reading"] == {"key": "aprs.reading", "vars": {"khz": 48}}
    assert got["lead"] == {"key": "aprs.lead", "vars": {"level": 52}}


# The packets a minute: GrayWolf's own count of the frames it received on the air.

METRICS = """# HELP graywolf_rx_frames_total AX.25 frames successfully received, by channel.
# TYPE graywolf_rx_frames_total counter
graywolf_rx_bad_fcs_total{channel="1"} 5457
graywolf_rx_frames_total{channel="1"} 8082
graywolf_rx_frames_total{channel="2"} 18
graywolf_tx_deduped_total 0
"""


def test_the_frames_are_graywolfs_count_over_every_channel():
    assert flow.frames(METRICS) == 8100
    assert flow.frames("graywolf_child_up 1\n") is None             # no such line: no figure
    assert flow.frames("") is None


def test_packets_a_minute_are_what_the_total_grew_in_the_last_minute():
    p = flow.Packets()
    assert p.per_min(0) is None
    p.add(100, 0)
    p.add(104, 20)
    assert p.per_min(20) is None                                    # under 30 s of history
    p.add(106, 30)
    assert p.per_min(30) == 12                                      # 6 in 30 s
    for i, total in enumerate((108, 110, 112, 114, 116, 118), start=1):
        p.add(total, 30 + 10 * i)
    assert p.per_min(90) == 12 and p.seen[0][0] == 30               # the last 60 s only
    p.add(None, 95)                                                 # GrayWolf did not answer: nothing added
    assert p.per_min(95) == 12
    assert p.per_min(125) is None                                   # ... and an old total is no figure
    p.add(3, 130)                                                   # GrayWolf restarted: the count starts again
    assert p.per_min(130) is None and len(p.seen) == 1


def _flowing(audio=35):
    lead = {"key": "aprs.lead", "vars": {"level": audio}} if audio is not None else None
    return {"flowing": True, "device": "00000042", "level": 0.35, "lead": lead,
            "reading": {"key": "aprs.reading", "vars": {"khz": 48}}, "quality": None}


def test_the_card_reads_packets_a_minute_and_the_rate_joins_the_audio():
    got = flow.with_packets(_flowing(), 7)
    assert got["reading"] == {"key": "aprs.packets", "vars": {"n": 7}}
    assert got["lead"] == {"key": "aprs.lead_rate", "vars": {"level": 35, "khz": 48}}
    assert flow.with_packets(_flowing(None), 0)["lead"] == {"key": "aprs.reading", "vars": {"khz": 48}}
    assert flow.with_packets(_flowing(), None) == _flowing()        # no figure: the card as it was
    silent = dict(_flowing(), flowing=False)
    assert flow.with_packets(silent, 7) == silent


def test_the_flow_counts_only_while_the_feed_runs():
    sent, total, state = [], iter(range(100, 1000, 2)), {"data": _flowing()}
    f = flow.Flow({}, lambda topic, data, level=None: sent.append(data), measure=lambda: state["data"],
                  start=False, log_enabled=lambda: True, frames=lambda: next(total))
    for now in range(0, 45, 5):
        f.tick(now)
    assert sent[0]["reading"]["key"] == "aprs.reading"              # no minute yet
    assert sent[-1]["reading"] == {"key": "aprs.packets", "vars": {"n": 24}}
    state["data"] = {"flowing": None, "device": None, "level": None, "lead": None, "reading": None, "quality": None}
    f.tick(45)
    assert sent[-1]["reading"] is None and not f.packets.seen


def test_a_weather_station_brings_its_weather(tmp_path):
    db = tmp_path / "graywolf-history.db"
    conn = graywolf_db(db)
    conn.executescript("""
        CREATE TABLE weather (station_key TEXT PRIMARY KEY, temp REAL, has_temp INTEGER, wind_speed REAL, has_wind_speed INTEGER,
            wind_dir INTEGER, has_wind_dir INTEGER, wind_gust REAL, has_wind_gust INTEGER, humidity INTEGER, has_humidity INTEGER,
            pressure REAL, has_pressure INTEGER, rain_1h REAL, has_rain_1h INTEGER, rain_24h REAL, has_rain_24h INTEGER);
        INSERT INTO weather VALUES ('stn:N0CALL-9', 54.0, 1, 8.0, 1, 180, 1, 12.0, 1, 82, 1, 1016.2, 1, 0.0, 1, 0.15, 0);
    """)
    now = time.time()
    conn.execute("INSERT INTO positions (station_key, timestamp, lat, lon, via) VALUES ('stn:N0CALL-9', ?, 41.6, -72.7, 'rf')", (iso(now),))
    conn.execute("INSERT INTO positions (station_key, timestamp, lat, lon, via) VALUES ('obj:EOC', ?, 41.8, -72.7, 'rf')", (iso(now),))
    conn.commit()
    by = {r["call"]: r for r in traffic.Reader().read(conn)}
    assert by["N0CALL-9"]["wx"] == {"temp_f": 54.0, "wind_mph": 8.0, "wind_dir": 180, "gust_mph": 12.0, "humidity": 82,
                                    "pressure_hpa": 1016.2, "rain_1h_in": 0.0, "rain_24h_in": None}   # has_rain_24h 0
    assert by["EOC"]["wx"] is None
    conn.close()


def test_an_older_graywolf_without_weather_still_reads(tmp_path):
    conn = graywolf_db(tmp_path / "graywolf-history.db")
    conn.execute("INSERT INTO positions (station_key, timestamp, lat, lon, via) VALUES ('stn:N0CALL-9', ?, 41.6, -72.7, 'rf')", (iso(time.time()),))
    conn.commit()
    assert traffic.Reader().read(conn)[0]["wx"] is None
    conn.close()
