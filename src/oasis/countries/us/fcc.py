"""The FCC amateur licence database, for callsign lookup (the US pack).

Built from the FCC's ULS full download (l_amat.zip, ~160 MB) and GeoNames' US
postal codes (US.zip, ~1 MB; CC BY 4.0) into one SQLite file, then only read.

Old oasis kept flat sorted index files and sorted every record in memory to
build them, which a Pi could not afford, so it built them off the box. SQLite
(standard library) builds its indexes on disk, and the download here is
streamed to disk instead of held in memory. A build writes a temporary file
and renames it into place: a lookup never sees half a database.

What is kept, as old oasis did: active licences only (HD.dat status "A"), the
name, city, state and ZIP, and a grid square from the ZIP's centre (not the
licensee's address, which the FCC does not give as a position).

ULS files are pipe-separated, latin-1. EN.dat fields used: 1 USI, 4 callsign,
7 entity name, 8 first, 10 last, 16 city, 17 state, 18 ZIP. HD.dat: 1 USI,
5 licence status.
"""
import io
import os
import sqlite3
import subprocess
import time
import zipfile
from datetime import datetime, timezone

from oasis.common import maidenhead, paths, portable

FCC_URL = "https://data.fcc.gov/download/pub/uls/complete/l_amat.zip"
ZIP_URL = "https://download.geonames.org/export/zip/US.zip"
DB_NAME = "fcc.sqlite"
NEEDS_BYTES = 600 * 1024 * 1024     # the download, the extracted members it reads, the database
PREFIX_MIN, PREFIX_MAX = 2, 50
NAME_MIN, NAME_MAX = 2, 50
GRID_MIN, GRID_MAX = 4, 100


def data_dir():
    return paths.data_dir() / "downloads" / "us"


def db_path():
    """The station's copy. run-portable reads the stick's prebuilt one in place
    (nothing to build on a laptop); a station always has its own."""
    own = data_dir() / DB_NAME
    if portable.on() and not own.exists():
        bundled = paths.install_root() / "bundle" / "countries" / "us" / DB_NAME
        if bundled.exists():
            return bundled
    return own


# -- building -----------------------------------------------------------------------

def download(url, dest, log, timeout=1800):
    """Fetch url to dest (via dest.part) with curl, which streams to disk and
    retries. Not urllib: the FCC's Akamai front end answers 403 to Python's
    client whatever it is called, and 200 to curl (measured 2026-10-01; old
    oasis downloaded with urllib)."""
    part = dest.with_name(dest.name + ".part")
    log(f"  {url.rsplit('/', 1)[-1]}: downloading")
    try:
        r = subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
                            "--connect-timeout", "30", "--output", str(part), url],
                           capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise RuntimeError("curl is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{url}: no answer within {timeout} s") from exc
    if r.returncode != 0:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{url}: {r.stderr.strip() or f'curl exited {r.returncode}'}")
    os.replace(part, dest)
    log(f"  {url.rsplit('/', 1)[-1]}: {dest.stat().st_size // (1 << 20)} MB")


def _lines(zf, name):
    with zf.open(name) as raw:
        for line in io.TextIOWrapper(raw, encoding="latin-1", newline=""):
            yield line.rstrip("\r\n")


def zip_centres(path):
    """{ZIP5: (lat, lon)} from GeoNames' US.zip (US.txt, tab-separated:
    postal code 1, latitude 9, longitude 10)."""
    out = {}
    with zipfile.ZipFile(path) as zf:
        for line in _lines(zf, "US.txt"):
            f = line.split("\t")
            if len(f) > 10:
                try:
                    out[f[1][:5]] = (float(f[9]), float(f[10]))
                except ValueError:
                    pass
    return out


def active_usis(zf):
    """USIs of active licences, or None when HD.dat is missing (keep all)."""
    if "HD.dat" not in zf.namelist():
        return None
    return {f[1] for f in (line.split("|") for line in _lines(zf, "HD.dat")) if len(f) > 5 and f[5] == "A"}


def _title(text):
    return " ".join(text.split())


def build(fcc_zip, zip_zip, dest, log, batch=5000):
    """Write the database to dest from the two downloads. Returns the count."""
    centres = zip_centres(zip_zip) if zip_zip and os.path.exists(zip_zip) else {}
    log(f"  ZIP centres: {len(centres)}")
    tmp = dest.with_name(dest.name + ".building")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(tmp)
    conn.execute("CREATE TABLE licence (callsign TEXT PRIMARY KEY, name TEXT, first TEXT, last TEXT, "
                 "city TEXT, state TEXT, zip TEXT, lat REAL, lon REAL, grid TEXT)")
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    count = 0
    with zipfile.ZipFile(fcc_zip) as zf:
        active = active_usis(zf)
        log(f"  active licences: {'all (no HD.dat)' if active is None else len(active)}")
        rows = []
        for line in _lines(zf, "EN.dat"):
            f = line.split("|")
            if len(f) < 19 or not f[4]:
                continue
            if active is not None and f[1] not in active:
                continue
            first, last = _title(f[8]).upper(), _title(f[10]).upper()
            name = f"{first} {last}".strip() or _title(f[7]).upper()
            zip5 = f[18][:5]
            lat, lon = centres.get(zip5, (None, None))
            grid = maidenhead.latlon_to_grid(lat, lon, 6) if lat is not None else None
            rows.append((f[4].upper(), name, first, last, _title(f[16]).upper(), f[17].upper(),
                         zip5, lat, lon, grid))
            if len(rows) >= batch:
                conn.executemany("INSERT OR REPLACE INTO licence VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
                count += len(rows)
                rows = []
        conn.executemany("INSERT OR REPLACE INTO licence VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        count += len(rows)
    conn.execute("CREATE INDEX licence_name ON licence (last, first)")
    conn.execute("CREATE INDEX licence_grid ON licence (grid)")
    built = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records = conn.execute("SELECT COUNT(*) FROM licence").fetchone()[0]
    conn.executemany("INSERT INTO meta VALUES (?, ?)", [("built_at", built), ("records", str(records)),
                                                       ("source", FCC_URL)])
    conn.commit()
    conn.close()
    os.replace(tmp, dest)
    return records


# -- reading ------------------------------------------------------------------------

def connect(path=None):
    """Read-only, or None when the database has not been built."""
    path = path or db_path()
    if not os.path.exists(path):
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


FIELDS = ("callsign", "name", "city", "state", "zip", "grid", "lat", "lon")


def _record(row):
    return dict(zip(FIELDS, row))


def _upper_bound(prefix):
    """The first string after every string starting with prefix."""
    return prefix[:-1] + chr(ord(prefix[-1]) + 1)


def by_callsign(conn, call):
    row = conn.execute(f"SELECT {', '.join(FIELDS)} FROM licence WHERE callsign = ?", (call.upper(),)).fetchone()
    return _record(row) if row else None


def by_prefix(conn, prefix, limit=PREFIX_MAX):
    prefix = prefix.upper()
    rows = conn.execute(f"SELECT {', '.join(FIELDS)} FROM licence WHERE callsign >= ? AND callsign < ? "
                        "ORDER BY callsign LIMIT ?", (prefix, _upper_bound(prefix), limit))
    return [_record(r) for r in rows]


def by_name(conn, last, first=None, limit=NAME_MAX):
    last = last.upper()
    sql = f"SELECT {', '.join(FIELDS)} FROM licence WHERE last >= ? AND last < ?"
    args = [last, _upper_bound(last)]
    if first:
        first = first.upper()
        sql += " AND first >= ? AND first < ?"
        args += [first, _upper_bound(first)]
    rows = conn.execute(sql + " ORDER BY last, first LIMIT ?", (*args, limit))
    return [_record(r) for r in rows]


def grid_case(grid):
    """A locator as it is written and stored: FN31pr."""
    return grid[:4].upper() + grid[4:6].lower()


def by_grid(conn, grid, limit=GRID_MAX):
    grid = grid_case(grid[:6])
    rows = conn.execute(f"SELECT {', '.join(FIELDS)} FROM licence WHERE grid >= ? AND grid < ? "
                        "ORDER BY grid, callsign LIMIT ?", (grid, _upper_bound(grid), limit))
    return [_record(r) for r in rows]


def status(path=None):
    """{"present", "records", "built_at", "age_days"}."""
    conn = connect(path)
    if conn is None:
        return {"present": False, "records": 0, "built_at": None, "age_days": None}
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    finally:
        conn.close()
    built = meta.get("built_at")
    age = None
    if built:
        age = int((time.time() - datetime.fromisoformat(built).timestamp()) // 86400)
    return {"present": True, "records": int(meta.get("records", 0)), "built_at": built, "age_days": age}
