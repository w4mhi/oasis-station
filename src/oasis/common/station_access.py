"""Approved devices (station access, step 4): the operator's list of the phones
and laptops that may transmit and send ICS forms, in data/access/devices.db.
oasis-web owns it (it writes); Pat's gate reads it.

A device asks: it names itself, gets a 4-digit code to show and a secret (its
cookie); the station keeps only the secret's SHA-256. The master approves the
request in Setup, checking the code on both screens: the same secret then
opens the approved level. Approvals never expire (decided 2026-10-22); Setup
deletes them, one or all (after a drill). A restore never brings them back:
data/access/ is skipped (decided 2026-10-22).
"""
import hashlib
import secrets
import sqlite3
import time

from oasis.common import paths

FOLDER = "access"
NAME = "devices.db"
REQUEST_S = 600                 # a request waits 10 minutes for the master
MAX_PENDING = 20                # more is someone flooding Setup
NAME_MAX = 40
TOUCH_S = 60                    # last used and address written at most once a minute

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL, secret TEXT NOT NULL UNIQUE,
    approved_at REAL NOT NULL, last_used REAL, last_addr TEXT);
CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY, name TEXT NOT NULL, code TEXT NOT NULL,
    secret TEXT NOT NULL UNIQUE, addr TEXT, browser TEXT, at REAL NOT NULL, state TEXT NOT NULL DEFAULT 'pending');
"""


def path(data_dir=None):
    return (paths.data_dir() if data_dir is None else data_dir) / FOLDER / NAME


def connect(db_path=None, readonly=False):
    db_path = path() if db_path is None else db_path
    if readonly:
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5)
    conn.executescript(SCHEMA)
    return conn


def digest(secret):
    return hashlib.sha256(str(secret or "").encode()).hexdigest()


def clean_name(name):
    return " ".join(str(name or "").split())[:NAME_MAX]


def ask(conn, name, addr, browser, secret=None, now=None):
    """A request: (secret, code). Asked again with the same secret, the old one
    is replaced (a new code). None when too many are already waiting."""
    now = time.time() if now is None else now
    conn.execute("DELETE FROM requests WHERE at < ?", (now - REQUEST_S,))
    if secret:
        conn.execute("DELETE FROM requests WHERE secret = ?", (digest(secret),))
    if conn.execute("SELECT count(*) FROM requests WHERE state = 'pending'").fetchone()[0] >= MAX_PENDING:
        conn.commit()
        return None
    secret = secret or secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(10000):04d}"
    conn.execute("INSERT INTO requests (name, code, secret, addr, browser, at) VALUES (?, ?, ?, ?, ?, ?)",
                 (clean_name(name), code, digest(secret), str(addr or "")[:64], str(browser or "")[:120], now))
    conn.commit()
    return secret, code


def pending(conn, now=None):
    now = time.time() if now is None else now
    rows = conn.execute("SELECT id, name, code, addr, browser, at FROM requests WHERE state = 'pending' AND at >= ?"
                        " ORDER BY at", (now - REQUEST_S,)).fetchall()
    return [{"id": r[0], "name": r[1], "code": r[2], "address": r[3], "browser": r[4], "at": r[5]} for r in rows]


def decide(conn, rid, approve, now=None):
    """The master's answer: the device ({id, name}) approved, the request refused
    ({name}), or None when no such request is waiting."""
    now = time.time() if now is None else now
    row = conn.execute("SELECT name, secret, addr FROM requests WHERE id = ? AND state = 'pending' AND at >= ?",
                       (rid, now - REQUEST_S)).fetchone()
    if row is None:
        return None
    name, secret, addr = row
    if not approve:
        conn.execute("UPDATE requests SET state = 'refused' WHERE id = ?", (rid,))
        conn.commit()
        return {"name": name}
    conn.execute("DELETE FROM requests WHERE id = ?", (rid,))
    cur = conn.execute("INSERT OR REPLACE INTO devices (name, secret, approved_at, last_addr) VALUES (?, ?, ?, ?)",
                       (name, secret, now, addr))
    conn.commit()
    return {"id": cur.lastrowid, "name": name}


def device(conn, secret):
    """The approved device holding this secret ({id, name, last_used}), or None."""
    if not secret:
        return None
    row = conn.execute("SELECT id, name, last_used FROM devices WHERE secret = ?", (digest(secret),)).fetchone()
    return {"id": row[0], "name": row[1], "last_used": row[2]} if row else None


def request_of(conn, secret, now=None):
    """This browser's own request ({code, state}), or None."""
    if not secret:
        return None
    now = time.time() if now is None else now
    row = conn.execute("SELECT code, state FROM requests WHERE secret = ? AND at >= ?",
                       (digest(secret), now - REQUEST_S)).fetchone()
    return {"code": row[0], "state": row[1]} if row else None


def touch(conn, dev, addr, now=None):
    now = time.time() if now is None else now
    if dev.get("last_used") and now - dev["last_used"] < TOUCH_S:
        return
    conn.execute("UPDATE devices SET last_used = ?, last_addr = ? WHERE id = ?", (now, str(addr or "")[:64], dev["id"]))
    conn.commit()


def devices(conn):
    rows = conn.execute("SELECT id, name, approved_at, last_used, last_addr FROM devices ORDER BY approved_at").fetchall()
    return [{"id": r[0], "name": r[1], "approved_at": r[2], "last_used": r[3], "address": r[4]} for r in rows]


def delete(conn, did=None):
    """One device (its name), or every one (None): Setup's DELETE and DELETE ALL."""
    if did is None:
        n = conn.execute("DELETE FROM devices").rowcount
        conn.execute("DELETE FROM requests")
        conn.commit()
        return n
    row = conn.execute("SELECT name FROM devices WHERE id = ?", (did,)).fetchone()
    conn.execute("DELETE FROM devices WHERE id = ?", (did,))
    conn.commit()
    return row[0] if row else None


def approved(secret, db_path=None):
    """For a reader (Pat's gate): the approved device's name, or None. Never writes."""
    try:
        conn = connect(db_path, readonly=True)
    except sqlite3.Error:
        return None
    try:
        dev = device(conn, secret)
        return dev["name"] if dev else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()
