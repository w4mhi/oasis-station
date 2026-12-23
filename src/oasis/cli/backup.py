"""backup: copy the station to a USB drive, or to its own backup/.

    bash backup.sh                   stop the station, choose a drive, copy, verify
    bash backup.sh --to /media/op/STICK
    bash backup.sh --here            to ~/oasis-station/backup/ on the station itself
    bash backup.sh --dry-run         say what it would stop and copy, change nothing

Run as the operator. It first says what it will stop and copy and asks; only
on a yes does it ask for sudo (GrayWolf's files and the installer's logs are not
the operator's) and run itself again under it.

  1 stop       every oasis unit (systemd's own list) and every unit a plugin runs
               (GrayWolf, Pat...): nothing writes while it copies; the web
               terminal stays up (it may be where this runs)
  2 checkpoint every SQLite database's WAL folded in, as the file's owner (never
               root: it may leave -wal/-shm files the owner could not open)
  3 drive      a mounted USB drive, chosen from a list (or --to), or this
               station (0 in the list, or --here): lost with its disk
  4 copy       data/ whole, and what each plugin declares (manifest "backup":
               Pat's mailbox, GrayWolf's settings, history and tiles), to
               <drive>/oasis-station/backup/<date-time>/ (no ":" for FAT/exFAT),
               or <station>/backup/<date-time>/, the operator's, where
               install --restore looks
  5 verify     every file read back from the drive, past the page cache, against
               the sha256 taken as it was copied; backup.json lists them all
  6 start      what it stopped is started again, whether the backup worked or
               not (the maintainer, 2026-10-09)

data/ holds secrets (Winlink, GrayWolf, Wi-Fi): so does every backup.
"""
import argparse
import getpass
import hashlib
import json
import os
import platform
import pwd
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from oasis import __version__  # noqa: E402

FORMAT = 1
INDEX = "backup.json"
CHUNK = 1 << 20
FAT_BAD = set('<>:"\\|?*')
FAT32_MAX = (1 << 32) - 1
# Left running: the web terminal writes nothing to data/, and the operator may be
# running this backup in it.
RECONCILER = "oasis-state.service"
LOCK = "/run/lock/oasis-backup.lock"
KEEP = {"oasis-webssh.service"}


class Failed(Exception):
    """A step that cannot continue; the message says why."""


# -- what is copied ---------------------------------------------------------------------

def items(root, home, manifests=None):
    """[{id, source, path, owner}]: data/ first, then each plugin's declared paths
    (manifest "backup": {"id", "path", "owner"}; "~" is the operator's home and
    owner "operator" the operator)."""
    if manifests is None:
        from oasis.common import features
        manifests = features.manifests()
    out = [{"id": "data", "source": str(Path(root) / "data"), "path": "data", "owner": "operator"}]
    for fid, m in sorted(manifests.items()):
        for spec in m.get("backup", []):
            src = spec["path"]
            src = str(Path(home) / src[2:]) if src.startswith("~/") else src
            out.append({"id": f"{fid}.{spec['id']}", "source": src, "path": f"host/{fid}.{spec['id']}",
                        "owner": spec.get("owner", "operator")})
    return out


def walk(source):
    """(relative path, absolute path) of every regular file under source, sorted;
    a symlink is followed (FAT keeps none), a broken one skipped."""
    base = Path(source)
    if base.is_file():
        yield base.name, base
        return
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.is_file():
                yield str(p.relative_to(base)), p


def fat_problems(names, fstype, sizes=None):
    """The names (and sizes) a FAT/exFAT drive cannot hold: refused before copying."""
    if fstype not in ("vfat", "exfat", "msdos"):
        return []
    bad = [n for n in names if any(c in FAT_BAD for c in n)
           or any(part.endswith((".", " ")) for part in n.split("/"))]
    if fstype in ("vfat", "msdos") and sizes:
        bad += [f"{n} (over 4 GB)" for n, s in sizes.items() if s > FAT32_MAX]
    return bad


def stamp(now=None):
    """The backup's folder name: a date and time with no ":" (FAT/exFAT)."""
    return (now or datetime.now()).strftime("%Y-%m-%dT%H%M%S")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def copy_file(src, dst):
    """Copy src to dst, hashing as it goes; the copy is flushed to the drive."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        for block in iter(lambda: fi.read(CHUNK), b""):
            h.update(block)
            fo.write(block)
        fo.flush()
        os.fsync(fo.fileno())
    return h.hexdigest()


def read_back(path):
    """The file's sha256 as the drive holds it: its cached pages dropped first."""
    with open(path, "rb") as f:
        if hasattr(os, "posix_fadvise"):
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        h = hashlib.sha256()
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def checkpoint(path):
    """Fold a SQLite database's WAL into it (the writers are stopped). False when
    it is not a database or cannot be opened."""
    try:
        conn = sqlite3.connect(f"file:{path}?mode=rw", uri=True, timeout=5)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
        return True
    except sqlite3.Error:
        return False


# What the owner runs: inline, on the system Python, from / . Nothing of it may
# live under the operator's home: another owner (graywolf, for its own
# database) cannot reach a 0700 home (.46, 2026-10-09: the reset stopped on
# Permission denied, and backup.sh had silently skipped GrayWolf's checkpoint).
CHECKPOINT_PY = (
    "import sqlite3, sys\n"
    "c = sqlite3.connect('file:' + sys.argv[1] + '?mode=rw', uri=True, timeout=5)\n"
    "c.execute('PRAGMA wal_checkpoint(TRUNCATE)')\n"
    "c.close()\n"
)
SYSTEM_PYTHON = "/usr/bin/python3"


def checkpoint_as_owner(path, run=subprocess.run, euid=None):
    """checkpoint(path) as the user who owns the file, never as root: SQLite may
    leave its -wal and -shm files behind, and root-owned ones would lock the
    owner out of their own database (the rule: root never writes state.db).
    False when the owner's run fails: the backup then says so, never skips it quietly."""
    euid = os.geteuid() if euid is None else euid
    st = Path(path).stat()
    if euid != 0 or st.st_uid == 0:
        return checkpoint(path)
    python = SYSTEM_PYTHON if os.path.exists(SYSTEM_PYTHON) else sys.executable
    try:
        r = run([python, "-c", CHECKPOINT_PY, str(path)], user=st.st_uid, group=st.st_gid, cwd="/",
                capture_output=True, text=True)
    except OSError:
        return False
    return r.returncode == 0


def databases(sources):
    """Every *.db under the sources."""
    out = []
    for src in sources:
        out += [p for _, p in walk(src) if p.suffix == ".db"]
    return out


# -- restore: read a backup back --------------------------------------------------------

def load_index(folder):
    """A backup folder's backup.json, or Failed."""
    try:
        index = json.loads((Path(folder) / INDEX).read_text())
    except (OSError, ValueError) as exc:
        raise Failed(f"{folder} is not a backup ({INDEX}: {exc})") from None
    if index.get("format") != FORMAT:
        raise Failed(f"{folder}: backup format {index.get('format')}, this oasis reads {FORMAT}")
    return index


def check_folder(folder, index, each=None):
    """The files of a backup that are missing or differ from their sha256: [].
    each(nbytes): told of every file checked."""
    bad = []
    for name, f in index["files"].items():
        p = Path(folder) / name
        if not p.is_file() or p.stat().st_size != f["size"] or sha256(p) != f["sha256"]:
            bad.append(name)
        if each:
            each(f["size"])
    return bad


def found(release):
    """The backups beside a release on its stick (<release>/backup/*), newest first."""
    base = Path(release) / "backup"
    return sorted((p for p in base.iterdir() if (p / INDEX).is_file()), reverse=True) if base.is_dir() else []


def put_back(folder, index, item_id, dest, owner=None, skip=(), each=None):
    """One part of a backup copied to dest, each file with its mode; owned by
    owner (a user name) when given. A file whose first folder is in skip is left
    out. Returns the count. each(nbytes): told of every file copied."""
    item = next(i for i in index["items"] if i["id"] == item_id)
    prefix = item["path"] + "/"
    ids = pwd.getpwnam(owner) if owner else None
    n = 0
    for name, f in sorted(index["files"].items()):
        if not name.startswith(prefix):
            continue
        rel = name[len(prefix):]
        if rel.split("/", 1)[0] in skip:
            continue
        dst = Path(dest) / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(folder) / name, dst)
        os.chmod(dst, f["mode"])
        if ids:
            for d in [dst, *[p for p in dst.parents if Path(dest) in p.parents or p == Path(dest)]]:
                os.chown(d, ids.pw_uid, ids.pw_gid)
        n += 1
        if each:
            each(f["size"])
    return n


# -- the drive -------------------------------------------------------------------------

def drives(lsblk_json):
    """Mounted partitions on a removable or USB disk: [{mount, label, fstype, size}]."""
    out = []

    def visit(dev, removable):
        removable = removable or bool(dev.get("rm")) or dev.get("tran") == "usb"
        for m in dev.get("mountpoints") or [dev.get("mountpoint")]:
            if m and removable and m not in ("/", "/boot", "/boot/firmware") and not m.startswith("[SWAP"):
                out.append({"mount": m, "label": dev.get("label") or dev.get("name"),
                            "fstype": dev.get("fstype") or "", "size": dev.get("size") or ""})
        for child in dev.get("children") or []:
            visit(child, removable)

    for dev in lsblk_json.get("blockdevices", []):
        visit(dev, False)
    return out


def fstype_of(path):
    """The file system a path is on, from /proc/mounts (the longest mount above it)."""
    best, kind = "", ""
    try:
        for line in Path("/proc/mounts").read_text().splitlines():
            parts = line.split()
            if len(parts) > 2:
                mnt = parts[1].replace("\\040", " ")
                if (str(path) == mnt or str(path).startswith(mnt.rstrip("/") + "/")) and len(mnt) > len(best):
                    best, kind = mnt, parts[2]
    except OSError:
        pass
    return kind


# -- the run ---------------------------------------------------------------------------

class Backup:
    def __init__(self, root, operator, to=None, dry_run=False, answer=None, out=print, run=subprocess.run, home=None,
                 here=False):
        self.root = Path(root)
        self.here = here
        self.operator = operator
        self.home = Path(home) if home else Path(pwd.getpwnam(operator).pw_dir) if operator else Path.home()
        self.to = Path(to) if to else None
        self.dry_run = dry_run
        self.answer = answer
        self.out = out
        self.runner = run
        self.report = []
        self.stopped = []
        self.items = []

    def say(self, line):
        self.out(line)

    def sh(self, *argv, check=False):
        return self.runner(list(argv), capture_output=True, text=True, check=check)

    def running(self):
        """The units to stop: oasis's (systemd's own list) and every unit a plugin
        runs, those active now; timers and the installer's path first, then
        oasis-state, whose reconciler would otherwise start what backup just
        stopped (.46, 2026-10-09: GrayWolf, BENCH and netwatch back within a
        second, mid-backup), then the rest."""
        from oasis.common import features
        listed = self.sh("systemctl", "list-units", "--all", "--plain", "--no-legend", "oasis-*").stdout
        names = {line.split()[0] for line in listed.splitlines() if line.strip()}
        names |= set(features.granted_units())
        names -= KEEP
        active = [u for u in sorted(names) if self.sh("systemctl", "is-active", "--quiet", u).returncode == 0]
        active.sort(key=lambda u: (0 if u.endswith((".timer", ".path")) else 1 if u == RECONCILER else 2, u))
        return active

    def plan(self):
        """What a backup will do, said before anything is stopped or sudo asked for."""
        units_ = self.running()
        self.gather()
        files = [p for i in self.items for _, p in walk(i["source"])]
        size = sum(p.stat().st_size for p in files)
        lines = [f"backup stops {len(units_)} unit(s) while it copies, and starts them again after:"]
        lines += [f"  {u}" for u in units_]
        lines += [f"It copies {len(files)} files, {size // (1 << 20)} MB: {', '.join(i['id'] for i in self.items)}.",
                  "It needs sudo: GrayWolf's files and the installer's logs belong to root."]
        return lines

    def start_again(self):
        """What it stopped, started again: services first, then the timers and the path."""
        if self.dry_run or not self.stopped:
            return
        self.say("\n== start")
        for unit in sorted(self.stopped, key=lambda u: (u.endswith((".timer", ".path")), u)):
            r = self.sh("systemctl", "start", unit)
            self.say(f"{'start' if r.returncode == 0 else 'FAILED to start'} {unit}")

    def stop(self):
        """Each unit recorded as it stops, so whatever ends the run (a unit that
        would not stop, an interrupted run) starts again everything stopped so
        far: a run that recorded them only at the end left the installer's path
        and the clock-floor timer dead on .46 (2026-10-09)."""
        active = self.running()
        self.stopped = []
        for unit in active:
            self.say(("would stop " if self.dry_run else "stop ") + unit)
            if not self.dry_run:
                r = self.sh("systemctl", "stop", unit)
                if r.returncode != 0:
                    raise Failed(f"{unit} would not stop: {(r.stderr or r.stdout).strip()[:200]}")
            self.stopped.append(unit)
        if not active:
            return "nothing was running"
        return f"{'would stop' if self.dry_run else 'stopped'} {len(active)} unit(s)"

    def gather(self):
        self.items = [i for i in items(self.root, self.home) if Path(i["source"]).exists()]
        if not self.items or self.items[0]["id"] != "data":
            raise Failed(f"no station data at {self.root / 'data'}")
        return ", ".join(i["id"] for i in self.items)

    def checkpoint(self):
        dbs = databases([i["source"] for i in self.items])
        if self.dry_run:
            return f"would checkpoint {len(dbs)}"
        missed = [p for p in dbs if not checkpoint_as_owner(p)]
        note = f" (not {', '.join(Path(p).name for p in missed)}: copied with its -wal as it is)" if missed else ""
        return f"{len(dbs) - len(missed)} of {len(dbs)} database(s) checkpointed{note}"

    def choose(self):
        if self.here:
            self.to = self.root
            return f"this station: {self.root / 'backup'} (lost with its disk)"
        if self.to:
            if not self.to.is_dir():
                raise Failed(f"{self.to} is not a folder")
            return str(self.to)
        r = self.sh("lsblk", "-J", "-o", "NAME,MOUNTPOINTS,RM,TRAN,SIZE,LABEL,FSTYPE")
        try:
            found = drives(json.loads(r.stdout or "{}"))
        except ValueError:
            found = []
        if not found:
            self.say("no USB drive is mounted: plug one in (the desktop mounts it), or keep it on this station")
        for n, d in enumerate(found, 1):
            free = shutil.disk_usage(d["mount"]).free // (1 << 20)
            self.say(f"  {n}  {d['label']}  {d['mount']}  {d['fstype']}  {d['size']}, {free} MB free")
        free = shutil.disk_usage(self.root).free // (1 << 20)
        self.say(f"  0  this station  {self.root / 'backup'}, {free} MB free (lost with its disk)")
        pick = self.answer if self.answer is not None else input("Where? (number) ").strip()
        if pick == "0":
            self.here = True
            return self.choose()
        try:
            n = int(pick)
            if n < 1:
                raise IndexError
            self.to = Path(found[n - 1]["mount"])
        except (ValueError, IndexError):
            raise Failed("nothing chosen; nothing copied") from None
        return str(self.to)

    def copy(self):
        files = []
        for item in self.items:
            files += [(item, rel, p) for rel, p in walk(item["source"])]
        sizes = {f"{i['path']}/{rel}": p.stat().st_size for i, rel, p in files}
        need = sum(sizes.values())
        free = shutil.disk_usage(self.to).free
        if need > free:
            raise Failed(f"{need // (1 << 20)} MB to copy, {free // (1 << 20)} MB free on {self.to}")
        bad = fat_problems(sizes, fstype_of(self.to), sizes)
        if bad:
            raise Failed(f"names the drive's file system cannot hold: {', '.join(bad[:10])}")
        dest = (self.root if self.here else self.to / "oasis-station") / "backup" / stamp()
        self.dest = dest
        if self.dry_run:
            return f"would copy {len(files)} files, {need // (1 << 20)} MB, to {dest}"
        index = {"format": FORMAT, "version": __version__, "host": platform.node(), "operator": self.operator,
                 "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "items": [{k: i[k] for k in ("id", "source", "path", "owner")} for i in self.items], "files": {}}
        for n, (item, rel, p) in enumerate(files, 1):
            name = f"{item['path']}/{rel}"
            st = p.stat()
            index["files"][name] = {"sha256": copy_file(p, dest / name), "size": st.st_size,
                                    "mode": st.st_mode & 0o7777, "uid": st.st_uid, "gid": st.st_gid}
            if n % 200 == 0:
                self.say(f"  {n} of {len(files)} files")
        (dest / INDEX).write_text(json.dumps(index, indent=1, sort_keys=True) + "\n")
        self.index = index
        return f"{len(files)} files, {need // (1 << 20)} MB, to {dest}"

    def verify(self):
        if self.dry_run:
            return "would read every file back"
        os.sync()
        wrong = [n for n, f in self.index["files"].items() if read_back(self.dest / n) != f["sha256"]]
        if wrong:
            raise Failed(f"{len(wrong)} file(s) differ on the drive: {', '.join(wrong[:10])}")
        if self.here and self.operator and os.geteuid() == 0:     # the operator's to restore from, not root's
            self.sh("chown", "-R", f"{self.operator}:", str(self.dest))
        return f"all {len(self.index['files'])} files read back and match"

    STEPS = [("stop", "stop"), ("gather", "gather"), ("checkpoint", "checkpoint"), ("drive", "choose"),
             ("copy", "copy"), ("verify", "verify")]

    def run(self, lock=LOCK):
        """The steps, and whatever was stopped started again however they end.
        One backup at a time: a second run would find the first's units already
        stopped and so never start them again (.46, 2026-10-09: two runs 14 s apart)."""
        held = None
        if not self.dry_run and lock and os.path.isdir(os.path.dirname(str(lock))):
            import fcntl
            held = open(lock, "w")
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                held.close()
                self.say("another backup is running: wait for it, then try again")
                return 1
        try:
            for name, method in self.STEPS:
                self.say(f"\n== {name}")
                try:
                    detail = getattr(self, method)()
                except (Failed, OSError) as exc:
                    self.report.append((name, False, str(exc)))
                    return 1
                self.report.append((name, True, detail))
            return 0
        finally:
            self.start_again()
            self._summary()
            if held:
                held.close()

    def _summary(self):
        self.say("\n== summary")
        for name, ok, detail in self.report:
            self.say(f"  {'OK  ' if ok else 'FAIL'} {name:<11} {detail}")
        if self.stopped and not self.dry_run:
            self.say(f"\nThe {len(self.stopped)} unit(s) stopped for the copy were started again.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="backup.sh", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--to", help="the folder (a mounted drive) to write the backup on")
    where.add_argument("--here", action="store_true", help="keep it on this station, in its backup/ folder")
    parser.add_argument("--dry-run", action="store_true", help="say what it would do, change nothing")
    parser.add_argument("--operator", help=argparse.SUPPRESS)
    parser.add_argument("--yes", action="store_true", help="do not ask before stopping the station")
    # install --restore, as root through sudo: one part of a backup back in place.
    parser.add_argument("--put-back", nargs=4, metavar=("FOLDER", "ITEM", "DEST", "OWNER"), help=argparse.SUPPRESS)
    # backup itself, as a database's owner: one checkpoint.
    parser.add_argument("--checkpoint", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.checkpoint:
        return 0 if checkpoint(args.checkpoint) else 1
    if args.put_back:
        folder, item, dest, owner = args.put_back
        print(put_back(folder, load_index(folder), item, dest, owner))
        return 0
    if sys.platform != "linux" or not Path("/run/systemd/system").is_dir():
        print("backup runs on the station (Linux with systemd).")
        return 2
    operator = args.operator or os.environ.get("SUDO_USER") or (getpass.getuser() if os.geteuid() != 0 else None)
    if not operator or operator == "root":
        print("run backup as the operator (bash backup.sh), not as root.")
        return 2
    b = Backup(SRC.parent, operator, to=args.to, dry_run=args.dry_run, here=args.here)
    if args.dry_run:
        return b.run()                     # it stops nothing and reads only what the operator may
    if not args.yes:
        for line in b.plan():
            print(line)
        if input("Stop the station and back it up now? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing stopped, nothing copied.")
            return 0
    if os.geteuid() != 0:
        # Again under sudo, already agreed to: the password is asked for here.
        os.execvp("sudo", ["sudo", sys.executable, str(Path(__file__).resolve()),
                           "--operator", operator, "--yes", *(argv if argv is not None else sys.argv[1:])])
    return b.run()


if __name__ == "__main__":
    sys.exit(main())
