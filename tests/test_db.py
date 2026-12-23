import sqlite3

import pytest

from oasis.common import db, station


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    yield c
    c.close()


def test_fresh_db_has_current_schema(conn):
    assert db.schema_version(conn) == db.SCHEMA_VERSION
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_reopen_does_not_remigrate(tmp_path):
    p = tmp_path / "state.db"
    db.connect(p).close()
    c = db.connect(p)
    assert db.schema_version(c) == db.SCHEMA_VERSION
    assert c.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 1


def test_newer_schema_is_refused(tmp_path):
    p = tmp_path / "state.db"
    db.connect(p).close()
    raw = sqlite3.connect(p)
    raw.execute("UPDATE schema_version SET version = 99")
    raw.commit()
    raw.close()
    with pytest.raises(db.NewerSchema):
        db.connect(p)


def test_seeding_fills_template_defaults(conn):
    db.seed_station_defaults(conn)
    assert db.station_settings(conn) == station.defaults()


def test_seeding_never_overwrites_a_value(conn):
    db.set_station_settings(conn, {"callsign": "N0CALL"})
    db.seed_station_defaults(conn)
    assert db.station_settings(conn)["callsign"] == "N0CALL"


def test_settings_round_trip(conn):
    out = db.set_station_settings(conn, {"callsign": "N0CALL", "latitude": 33.9})
    assert out["callsign"] == "N0CALL" and out["latitude"] == 33.9


def test_invalid_change_writes_nothing(conn):
    db.set_station_settings(conn, {"callsign": "N0CALL"})
    with pytest.raises(station.InvalidSetting):
        db.set_station_settings(conn, {"callsign": "K4XYZ", "units": "furlongs"})
    assert db.station_settings(conn)["callsign"] == "N0CALL"


def test_feature_selection(conn):
    db.select_feature(conn, "ap_fallback", True)
    db.select_feature(conn, "other", True)
    db.select_feature(conn, "other", False)
    assert db.selected_features(conn) == ["ap_fallback"]


def test_installed_ledger_is_per_host(conn):
    db.record_installed(conn, "base", "2.1.0", host="this")
    db.record_installed(conn, "webssh", "2.1.0", host="another-machine")
    assert db.installed_components(conn, host="this") == {"base": "2.1.0"}
    db.record_removed(conn, "base", host="this")
    assert db.installed_components(conn, host="this") == {}


def test_host_id_reads_machine_id(tmp_path):
    f = tmp_path / "machine-id"
    f.write_text("abc123\n")
    assert db.host_id(f) == "abc123"
    assert db.host_id(tmp_path / "missing") == "dev-host"


def test_migration_from_v1_adds_the_net_log(tmp_path):
    import sqlite3
    p = tmp_path / "state.db"
    raw = sqlite3.connect(p)
    raw.executescript("CREATE TABLE schema_version (version INTEGER NOT NULL);"
                      "INSERT INTO schema_version VALUES (1);" + db.MIGRATIONS[1])
    raw.close()
    c = db.connect(p)
    assert db.schema_version(c) == db.SCHEMA_VERSION
    assert db.net_log(c) is None
    db.set_net_log(c, {"rows": []})
    assert db.net_log(c) == {"rows": []}


def test_migration_10_keeps_a_connected_feed_as_an_option(tmp_path):
    from oasis.common import devices
    conn = db.connect(tmp_path / "state.db")
    run = lambda: [conn.execute(s) for s in db.MIGRATIONS[10].split(";") if s.strip()]   # noqa: E731
    db.record_installed(conn, "aprs", "2.68.0")
    db.select_feature(conn, "aprs", True)
    run()
    assert "aprs.feed" not in db.installed_components(conn)              # FEED not connected: not adopted
    did = devices.seen(conn, "rtl-sdr", "00000042")
    conn.execute("INSERT INTO assignment VALUES (?, 'rx', 'feed', 'x')", (did,))
    conn.execute("INSERT INTO assignment_service (service, device_id, port) VALUES ('feed', ?, 'rx')", (did,))
    run()
    assert db.installed_components(conn)["aprs.feed"] == "adopted"
    assert "aprs.feed" in db.selected_features(conn) and "aprs.feed" not in db.pulled_features(conn)
    conn.close()
