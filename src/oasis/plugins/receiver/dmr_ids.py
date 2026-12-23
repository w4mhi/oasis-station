"""Who a DMR radio ID is, from the operator's own files in data/user/dmr/ (decided
2026-10-22: no file, no names, and no cost). Any CSV or ZIP there is read:

  radioid.net's contacts (the AnyTone layout): Radio ID, Callsign, Name, Country, and
  Call Type ("Group Call" rows are talkgroups, named by Name);
  a plain list of talkgroups: TG, name.

They become data/receiver/dmr-ids.db, built again when the files change; oasis-dmr
asks it once per call. Talkgroups are never shipped: a number means different things
on different networks.
"""
import csv
import io
import os
import sqlite3
import zipfile

from oasis.common import paths, userfiles

ROOT = "dmr"
DB = "dmr-ids.db"


def folder():
    return userfiles.user_dir() / ROOT


def db_path():
    return paths.data_dir() / "receiver" / DB


def files(where=None):
    """The ID files, oldest first: [(path, mtime, size)]."""
    where = folder() if where is None else where
    try:
        found = [p for p in where.iterdir() if p.is_file() and p.suffix.lower() in (".csv", ".zip")]
    except OSError:
        return []
    return sorted(((p, p.stat().st_mtime, p.stat().st_size) for p in found), key=lambda f: f[1])


def signature(found):
    return "|".join(f"{p.name}:{int(m)}:{s}" for p, m, s in found)


def status():
    """The dataset (kind "user"): present while a file is there, its age the newest's."""
    found = files()
    return {"present": True, "updated_at": found[-1][1]} if found else {"present": False}


def _texts(path):
    """The CSV text(s) in a file: itself, or every .csv inside a ZIP."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.lower().endswith(".csv"):
                    yield z.read(name).decode("utf-8", errors="replace")
    else:
        yield path.read_text(encoding="utf-8", errors="replace")


def rows(text):
    """(kind, id, call, name, country) per row: kind "id" or "tg"; unreadable rows skipped."""
    reader = csv.reader(io.StringIO(text))
    head = [h.strip().lower() for h in next(reader, [])]
    col = {h: i for i, h in enumerate(head)}
    rid = next((col[k] for k in ("radio id", "radio_id", "dmr id", "id") if k in col), None)
    tg = next((col[k] for k in ("tg", "talkgroup", "talk group") if k in col), None)
    name = col.get("name")
    call, country, kind = col.get("callsign"), col.get("country"), col.get("call type")

    def cell(r, i):
        return r[i].strip() if i is not None and i < len(r) else ""

    for r in reader:
        if tg is not None:
            n = cell(r, tg)
            if n.isdigit():
                yield "tg", int(n), "", cell(r, name), ""
        elif rid is not None:
            n = cell(r, rid)
            if not n.isdigit():
                continue
            if "group" in cell(r, kind).lower():
                yield "tg", int(n), "", cell(r, name), ""
            else:
                first = (cell(r, name).split() or [""])[0]
                yield "id", int(n), cell(r, call), first, cell(r, country)


def build(found=None, dest=None):
    """data/receiver/dmr-ids.db from the files: a new database moved into place whole.
    Returns its row counts {"ids", "tgs"}."""
    found = files() if found is None else found
    dest = db_path() if dest is None else dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".new")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.executescript("CREATE TABLE meta (sig TEXT);"
                          "CREATE TABLE ids (id INTEGER PRIMARY KEY, call TEXT, name TEXT, country TEXT);"
                          "CREATE TABLE tgs (id INTEGER PRIMARY KEY, name TEXT);")
        for path, _m, _s in found:                    # oldest first: a newer file's row wins
            for text in _texts(path):
                for kind, n, call, name, country in rows(text):
                    if kind == "id":
                        con.execute("INSERT OR REPLACE INTO ids VALUES (?, ?, ?, ?)", (n, call, name, country))
                    elif name:
                        con.execute("INSERT OR REPLACE INTO tgs VALUES (?, ?)", (n, name))
        con.execute("INSERT INTO meta VALUES (?)", (signature(found),))
        con.commit()
        counts = {"ids": con.execute("SELECT count(*) FROM ids").fetchone()[0],
                  "tgs": con.execute("SELECT count(*) FROM tgs").fetchone()[0]}
    finally:
        con.close()
    os.replace(tmp, dest)
    return counts


class Names:
    """The lookups, kept current: refresh() rebuilds when the files changed, and
    goes empty when they are gone."""

    def __init__(self, where=None, dest=None):
        self.where, self.dest = where, dest
        self._sig = None
        self.counts = {"ids": 0, "tgs": 0}

    def _db(self):
        return db_path() if self.dest is None else self.dest

    def refresh(self):
        found = files(self.where)
        sig = signature(found)
        if sig == self._sig:
            return False
        if not found:
            self._db().unlink(missing_ok=True)
            self.counts = {"ids": 0, "tgs": 0}
        elif self._stored() != sig:
            self.counts = build(found, self._db())
        else:
            self.counts = self._count()
        self._sig = sig
        return True

    def _stored(self):
        try:
            con = sqlite3.connect(f"file:{self._db()}?mode=ro", uri=True)
            try:
                return con.execute("SELECT sig FROM meta").fetchone()[0]
            finally:
                con.close()
        except (sqlite3.Error, TypeError):
            return None

    def _count(self):
        con = sqlite3.connect(f"file:{self._db()}?mode=ro", uri=True)
        try:
            return {"ids": con.execute("SELECT count(*) FROM ids").fetchone()[0],
                    "tgs": con.execute("SELECT count(*) FROM tgs").fetchone()[0]}
        finally:
            con.close()

    def _one(self, sql, n):
        if not self._sig:
            return None
        try:
            con = sqlite3.connect(f"file:{self._db()}?mode=ro", uri=True)
            try:
                return con.execute(sql, (int(n),)).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            return None

    def who(self, src):
        """{"call", "name", "country"} for a radio ID, or None."""
        r = self._one("SELECT call, name, country FROM ids WHERE id = ?", src)
        return {"call": r[0], "name": r[1], "country": r[2]} if r else None

    def talkgroup(self, tg):
        """A talkgroup's name from the operator's file, or None."""
        r = self._one("SELECT name FROM tgs WHERE id = ?", tg)
        return r[0] if r else None
