"""state.db: the station's dynamic state. The only module that writes it.

Schema v1 is deliberately small (P1): station settings, the operator's feature
selection, and the per-host installed ledger. Later versions add their tables
through numbered migrations in MIGRATIONS.

Two kinds of row, kept in different tables on purpose:

- INTENT (station_setting, feature_selection) travels with data/ when a station
  moves to another machine.
- PER-HOST FACTS (installed) are keyed by machine id and mean nothing on another
  host. They are rebuilt by install, never trusted from a copied data/.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from oasis.common import maidenhead, paths, station

SCHEMA_VERSION = 14

MIGRATIONS = {
    1: """
        CREATE TABLE station_setting (
            key        TEXT PRIMARY KEY,
            value      TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE feature_selection (
            feature    TEXT PRIMARY KEY,
            selected   INTEGER NOT NULL CHECK (selected IN (0, 1)),
            updated_at TEXT NOT NULL
        );
        CREATE TABLE installed (
            host_id      TEXT NOT NULL,
            component    TEXT NOT NULL,
            version      TEXT NOT NULL,
            installed_at TEXT NOT NULL,
            PRIMARY KEY (host_id, component)
        );
    """,
    2: """
        CREATE TABLE net_log (
            id         INTEGER PRIMARY KEY CHECK (id = 1),
            document   TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """,
    # Devices and what they feed. A row exists only because detection saw the
    # device; presence is live and never stored. One route per port and one
    # feeder per service are the two primary keys (see common/devices.py).
    3: """
        CREATE TABLE device (
            id              TEXT PRIMARY KEY,
            kind            TEXT NOT NULL,
            identity        TEXT,
            model           TEXT,
            parent          TEXT REFERENCES device(id) ON DELETE CASCADE,
            label           TEXT,
            params          TEXT NOT NULL DEFAULT '{}',
            enabled         INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
            disabled_reason TEXT,
            first_seen_at   TEXT NOT NULL,
            last_seen_at    TEXT NOT NULL,
            UNIQUE (kind, identity),
            CHECK (enabled = 1 OR disabled_reason IS NOT NULL)
        );
        CREATE TABLE assignment (
            device_id   TEXT NOT NULL REFERENCES device(id) ON DELETE CASCADE,
            port        TEXT NOT NULL,
            route       TEXT NOT NULL,
            assigned_at TEXT NOT NULL,
            PRIMARY KEY (device_id, port)
        );
        CREATE TABLE assignment_service (
            service   TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            port      TEXT NOT NULL,
            FOREIGN KEY (device_id, port) REFERENCES assignment(device_id, port) ON DELETE CASCADE
        );
    """,
    # The station's history: what oasis-state logs as it happens (a device
    # plugged or unplugged, a route changed, later safety and service events).
    # Written by oasis-state only.
    4: """
        CREATE TABLE event (
            id     INTEGER PRIMARY KEY,
            at     TEXT NOT NULL,
            topic  TEXT NOT NULL,
            source TEXT NOT NULL,
            data   TEXT NOT NULL
        );
        CREATE INDEX event_at ON event (at);
    """,
    # How much an event matters: info, warning, error. Decided by consequence
    # (an unplugged device is a warning only when it feeds a service). Rows from
    # before carry no level and read as info.
    5: """
        ALTER TABLE event ADD COLUMN level TEXT NOT NULL DEFAULT 'info'
    """,
    # Whether the operator wants a service running: connecting a device sets it
    # on (connect = run), STOP sets it off, and it survives a reboot. No row
    # reads as on. Only the reconciler acts on it.
    6: """
        CREATE TABLE service_intent (
            service    TEXT PRIMARY KEY,
            running    INTEGER NOT NULL CHECK (running IN (0, 1)),
            changed_at TEXT NOT NULL
        );
    """,
    # The boot in which an operator last started the service (connect or
    # START): a transmitting service runs only when it is this boot's, so after
    # a reboot it waits, PAUSED, for a human (decision 15).
    7: """
        ALTER TABLE service_intent ADD COLUMN started_boot TEXT
    """,
    # The safety service's thresholds (decided 2026-09-30): the defaults live
    # in configuration/core/safety.json and are copied here, which is where
    # oasis-safety reads them. key: "soft.temp_c", "hard.temp_c", "countdown_s".
    8: """
        CREATE TABLE safety_threshold (
            key   TEXT PRIMARY KEY,
            value REAL NOT NULL
        );
    """,
    # Why a feature is selected (decided 2026-10-05): the operator chose it
    # (0), or it was pulled in because another needs it (1). Only a pulled one
    # is ever removed with what pulled it; a row from before counts as chosen.
    9: """
        ALTER TABLE feature_selection ADD COLUMN pulled INTEGER NOT NULL DEFAULT 0
    """,
    # APRS's FEED became an option (2.69): a station with APRS installed and
    # FEED connected keeps it, recorded before any reconciler reads the ledger
    # (one written by oasis-web at start could lose that race and stop it).
    # "adopted": the refresh that follows writes its files as this version does.
    10: """
        INSERT OR IGNORE INTO installed (host_id, component, version, installed_at)
            SELECT host_id, 'aprs.feed', 'adopted', installed_at FROM installed
            WHERE component = 'aprs' AND EXISTS (SELECT 1 FROM assignment_service WHERE service = 'feed');
        INSERT OR IGNORE INTO feature_selection (feature, selected, pulled, updated_at)
            SELECT 'aprs.feed', 1, 0, updated_at FROM feature_selection
            WHERE feature = 'aprs' AND EXISTS (SELECT 1 FROM installed WHERE component = 'aprs.feed');
    """,
    # An RTL-SDR renamed in BENCH (its EEPROM serial written, 2026-10-17): the
    # serial it will answer with after a replug. When that serial is first seen,
    # the device's connections, settings and label move to it (devices.seen).
    11: """
        ALTER TABLE device ADD COLUMN renamed_to TEXT
    """,
    # A service that runs once per device (CAT, the radios spec 2026-10-18) is
    # stored as cat@<device>, each in a slot 0..7 its ports and units are
    # numbered from. The one radio connected before keeps slot 0: today's numbers.
    12: """
        ALTER TABLE assignment_service ADD COLUMN slot INTEGER;
        UPDATE service_intent SET service = (SELECT 'cat@' || device_id FROM assignment_service WHERE service = 'cat')
            WHERE service = 'cat' AND EXISTS (SELECT 1 FROM assignment_service WHERE service = 'cat');
        DELETE FROM service_intent WHERE service = 'cat';
        UPDATE assignment_service SET service = 'cat@' || device_id, slot = 0 WHERE service = 'cat';
    """,
    # An RTL-SDR's tuner chip as librtlsdr reported it when BENCH held the dongle
    # (2026-10-26: a "Blog V4" that read R820T): a fact of the hardware, kept.
    13: """
        ALTER TABLE device ADD COLUMN tuner TEXT
    """,
    # What each feature's pinned downloads were when its install ran (JSON
    # {name: version}); NULL = installed before this was recorded.
    14: """
        ALTER TABLE installed ADD COLUMN downloads TEXT
    """,
}


class NewerSchema(RuntimeError):
    """state.db was written by a newer oasis than this one."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def host_id(_path="/etc/machine-id"):
    """This machine's identity: /etc/machine-id, as systemd defines it.

    Development machines without one (macOS) use a fixed id so the ledger still
    works; such a host is never a station.
    """
    try:
        value = Path(_path).read_text().strip()
    except OSError:
        return "dev-host"
    return value or "dev-host"


def connect(path=None):
    """Open state.db (creating it if absent) and bring its schema up to date."""
    path = Path(path) if path is not None else paths.state_db_path()
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _migrate(conn)
    return conn


def connect_readonly(path=None):
    """Open state.db read-only. For root processes (the installer worker): a
    read-only connection never creates the -wal/-shm files, so root can never
    leave files in data/ that the operator's server cannot open."""
    path = Path(path) if path is not None else paths.state_db_path()
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


@contextmanager
def transaction(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _migrate(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    current = row[0] if row else 0
    if current > SCHEMA_VERSION:
        raise NewerSchema(
            f"state.db has schema {current}; this oasis understands up to {SCHEMA_VERSION}")
    for version in range(current + 1, SCHEMA_VERSION + 1):
        with transaction(conn):
            for statement in MIGRATIONS[version].split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))


def schema_version(conn):
    return conn.execute("SELECT version FROM schema_version").fetchone()[0]


# -- station settings ---------------------------------------------------------

def seed_station_defaults(conn):
    """Fill every setting the template defines but the station has no value for."""
    with transaction(conn):
        for key, value in station.defaults().items():
            conn.execute(
                "INSERT OR IGNORE INTO station_setting (key, value, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), _now()))


def station_settings(conn):
    """Every setting the template defines, with the station's value or the default."""
    values = station.defaults()
    for key, raw in conn.execute("SELECT key, value FROM station_setting"):
        if key in values:          # a key the template dropped is ignored, not served
            values[key] = json.loads(raw)
    return values


def set_station_settings(conn, changes):
    """Validate every change first; write all of them or none.

    The position follows the grid: when the grid changes and the same save does
    not also set latitude and longitude, they are recomputed from the grid (the
    square's centre). Coordinates typed in the same save win. A station with a
    grid and no position also gets one derived.
    """
    checked = {key: station.validate(key, value) for key, value in changes.items()}
    current = station_settings(conn)
    grid = checked.get("grid", current.get("grid"))
    typed_position = "latitude" in checked or "longitude" in checked
    no_position = current.get("latitude") is None and current.get("longitude") is None
    if grid and not typed_position and ("grid" in checked or no_position):
        derived = maidenhead.grid_to_latlon(grid)
        if derived:
            checked["latitude"], checked["longitude"] = derived
    with transaction(conn):
        for key, value in checked.items():
            conn.execute(
                "INSERT INTO station_setting (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value), _now()))
    return station_settings(conn)


# -- the net log --------------------------------------------------------------

def net_log(conn):
    """The stored net log document (JSON text), or None when no net was ever logged."""
    row = conn.execute("SELECT document FROM net_log WHERE id = 1").fetchone()
    return json.loads(row[0]) if row else None


def set_net_log(conn, document):
    with transaction(conn):
        conn.execute(
            "INSERT INTO net_log (id, document, updated_at) VALUES (1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET document = excluded.document, updated_at = excluded.updated_at",
            (json.dumps(document), _now()))


# -- feature selection (intent) -------------------------------------------------

def select_feature(conn, feature, selected, pulled=False):
    """pulled: selected only because another feature needs it. A feature the
    operator chose stays chosen when something else pulls it too."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO feature_selection (feature, selected, pulled, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(feature) DO UPDATE SET selected = excluded.selected, updated_at = excluded.updated_at, "
            "pulled = CASE WHEN excluded.pulled = 1 AND feature_selection.selected = 1 "
            "THEN feature_selection.pulled ELSE excluded.pulled END",
            (feature, 1 if selected else 0, 1 if pulled and selected else 0, _now()))


def selected_features(conn):
    return sorted(row[0] for row in
                  conn.execute("SELECT feature FROM feature_selection WHERE selected = 1"))


def pulled_features(conn):
    """Selected only because another feature needs them."""
    return {row[0] for row in conn.execute("SELECT feature FROM feature_selection WHERE selected = 1 AND pulled = 1")}


# -- installed ledger (per host) ------------------------------------------------

def record_installed(conn, component, version, host=None, downloads=None):
    """downloads: {name: version} as installed; None keeps what is recorded (a refresh)."""
    with transaction(conn):
        conn.execute(
            "INSERT INTO installed (host_id, component, version, installed_at, downloads) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(host_id, component) DO UPDATE SET version = excluded.version, "
            "installed_at = excluded.installed_at, downloads = COALESCE(excluded.downloads, installed.downloads)",
            (host or host_id(), component, version, _now(),
             None if downloads is None else json.dumps(downloads, sort_keys=True)))


def record_removed(conn, component, host=None):
    with transaction(conn):
        conn.execute("DELETE FROM installed WHERE host_id = ? AND component = ?",
                     (host or host_id(), component))


def installed_components(conn, host=None):
    """{component: version} for THIS host only. Rows from other hosts are ignored."""
    rows = conn.execute("SELECT component, version FROM installed WHERE host_id = ?",
                        (host or host_id(),))
    return dict(rows.fetchall())


def installed_downloads(conn, host=None):
    """{component: {name: version}, or None when not recorded} for THIS host."""
    rows = conn.execute("SELECT component, downloads FROM installed WHERE host_id = ?", (host or host_id(),))
    return {component: (json.loads(raw) if raw else None) for component, raw in rows}
