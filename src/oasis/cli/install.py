"""install: put oasis on this machine.

    bash install.sh              help
    bash install.sh --clean      a fresh install on this host
    bash install.sh --clean --dry-run
                                 print every action, change nothing
    bash install.sh --restore    install, then the station from a backup: the newest
                                 beside this release on its stick, or --from <folder>,
                                 or, with neither, the data/ already here
    bash install.sh --sync       the venv's packages, and the root-owned copy of
                                 ~/oasis-station's code (and the worker's unit), brought
                                 to this version: after a deploy

Run as the operator (not root); the root steps use sudo, which asks for the
password once. Uses the standard library only: it runs before the venv exists.

Steps:
  1 preflight   Linux with systemd, aarch64 or x86_64, Python >= 3.11, sudo
  2 manifest    the tree matches MANIFEST.json (nothing missing, nothing altered)
  3 location    oasis lives in ~/oasis-station: in place, or copied there
  4 python      a venv with the bundled wheels (the network only without a bundle)
  5 data        data/ and state.db; an existing data/ is moved aside on request
  6 code copy   the code the root installer worker runs, root-owned in /opt/oasis-station
                (never the operator's tree: common/codecopy.py), the operator recorded
  7 privileges  sudoers generated from privileges.json, the root installer worker
  8 services    oasis-web (the web server), oasis-state (state and events),
                oasis-detect (hardware) and the web terminal (ttyd);
                units retired by a rename are disabled and removed
  9 ledger      what this host now has, in state.db
 10 PIN         the station's master PIN, asked when none is set (never an argument);
                kept by every later install. --pin-stdin reads it from standard input
 11 hotspot     the offline hotspot (ap_fallback) on a machine with Wi-Fi: a station with
                no screen and no known network is reached through it; Setup can remove it

--restore takes the data step from a backup (every file checked against its
sha256 first; the installer's queue, a per-host fact, and the approved devices
(data/access/: a new box pairs its devices again) are not taken), then:
  11 features   every feature the station had selected, installed again by the
                same installers Setup runs (the root worker), in the order their
                needs give; each reported, never all or nothing
 12 hotspot     as above, when the station had not selected it
 13 plugins'    what plugins keep outside data/ (GrayWolf, Pat's mailbox) put back
                with its owner and modes, their units stopped meanwhile
"""
import argparse
import getpass
import json
import os
import platform
import pwd
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from datetime import datetime
from pathlib import Path

# install.py runs with the system python and no venv: make the package importable
# from the tree it sits in.
SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from oasis import __version__  # noqa: E402
from oasis.cli import backup, progress  # noqa: E402
from oasis.common import codecopy, db, manifest, paths, privileges, safety, station_pin, units, userfiles  # noqa: E402

SUPPORTED_ARCH = {"aarch64", "x86_64"}
MIN_PYTHON = (3, 11)
TARGET = Path.home() / "oasis-station"
# Not copied: the station's own folders at the top only (bundle/downloads and
# bundle/portable belong to the release), caches anywhere; as common/manifest.py.
COPY_SKIP_TOP = {"data", "downloads", "backup", "user", "portable", ".git", ".venv", "specs"}
COPY_SKIP_ANY = {"__pycache__", ".pytest_cache", ".DS_Store"}


def not_copied(rel):
    parts = rel.parts
    return parts[0] in COPY_SKIP_TOP or parts[0].startswith("data.old-") or any(p in COPY_SKIP_ANY for p in parts)


JOB_WAIT_S = 45 * 60          # one feature's install, at most (apt on a slow card)


class Failed(Exception):
    """A step that cannot continue; the message says why."""


class Installer:
    def __init__(self, source, target, dry_run=False, answer=None, out=print, backup_from=None, pin_stdin=False):
        self.source = Path(source).resolve()
        self.target = Path(target).resolve()
        self.dry_run = dry_run
        self.answer = answer          # tests and scripted runs; None = ask on the terminal
        self.out = out
        self.report = []
        self.user = getpass.getuser()
        self.arch = platform.machine()
        self.backup_from = Path(backup_from) if backup_from else None
        self.folder = self.index = None
        self.pin_stdin = pin_stdin    # --pin-stdin: the PIN on standard input (scripted installs)

    # -- plumbing ------------------------------------------------------------

    @property
    def tree(self):
        """Where to READ shipped files: the target once copied, but the source in
        a dry run, which copies nothing."""
        return self.source if self.dry_run else self.target

    def say(self, line):
        self.out(line)

    def stream(self):
        """Where progress is drawn: the terminal when saying is printing, else
        a writer that hands each finished line to out (tests, scripted runs)."""
        if self.out is print:
            return sys.stdout
        say = self.out

        class Lines:
            def isatty(self):
                return False

            def write(self, text):
                for line in text.splitlines():
                    if line.strip():
                        say(line)

            def flush(self):
                pass
        return Lines()

    def counting(self, label, total, size=0):
        return progress.Count(label, total, size, out=self.stream())

    def run(self, *argv, root=False, check=True, input=None):
        cmd = (["sudo", *argv] if root and os.geteuid() != 0 else list(argv))
        self.say(("would run: " if self.dry_run else "$ ") + " ".join(cmd))
        if self.dry_run:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with progress.Waiting(Path(argv[0]).name, out=self.stream()):
            r = subprocess.run(cmd, input=input, capture_output=True, text=True)
        if check and r.returncode != 0:
            raise Failed(f"{argv[0]} exited {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}")
        return r

    def write_root(self, dest, content, mode="0644"):
        """Write a root-owned file through sudo install (atomic replace)."""
        self.say(f"{'would write' if self.dry_run else 'write'} {dest} ({mode})")
        if self.dry_run:
            return
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write(content)
            tmp = f.name
        try:
            self.run("install", "-D", "-m", mode, "-o", "root", "-g", "root", tmp, str(dest), root=True)
        finally:
            os.unlink(tmp)

    def ask(self, question):
        if self.answer is not None:
            return self.answer
        try:
            return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False

    # -- steps ---------------------------------------------------------------

    def preflight(self):
        problems = []
        if os.geteuid() == 0:
            problems.append("run install as the operator, not as root (it uses sudo where needed)")
        if sys.platform != "linux":
            problems.append(f"oasis installs on Linux; this is {sys.platform} (use run-portable)")
        elif not Path("/run/systemd/system").is_dir():
            problems.append("systemd is not running")
        if self.arch not in SUPPORTED_ARCH:
            problems.append(f"architecture {self.arch} is not supported (aarch64 or x86_64 only)")
        if sys.version_info < MIN_PYTHON:
            problems.append(f"Python {'.'.join(map(str, MIN_PYTHON))} or newer is required")
        if not shutil.which("sudo") and os.geteuid() != 0:
            problems.append("sudo is not installed")
        if problems:
            raise Failed("; ".join(problems))
        return f"{self.arch}, Python {platform.python_version()}"

    def verify_manifest(self):
        if not (self.source / manifest.NAME).exists():
            if (self.source / ".git").exists():
                return "skipped: a development checkout has no MANIFEST.json"
            raise Failed("MANIFEST.json is missing: this is not a complete oasis release")
        files = json.loads((self.source / manifest.NAME).read_text())["files"]
        shown = self.counting("checking", len(files))
        missing, altered, extra = manifest.verify(self.source, each=lambda _n: shown.add())
        shown.finish()
        if missing or altered:
            names = ", ".join((missing + altered)[:10])
            raise Failed(f"the copy is incomplete or damaged ({len(missing)} missing, "
                         f"{len(altered)} altered): {names}")
        if extra:
            self.say(f"{len(extra)} file(s) here are not part of this release:")
            for rel in extra[:20]:
                self.say(f"  {rel}")
            if self.ask("Remove them? They are left over from an older version."):
                for rel in extra:
                    self.say(f"remove {rel}")
                    if not self.dry_run:
                        (self.source / rel).unlink()
                return f"verified; removed {len(extra)} stale file(s)"
            return f"verified; {len(extra)} stale file(s) kept"
        return "verified"

    def place(self):
        if self.source == self.target:
            return f"in place at {self.target}"
        self.say(f"copying oasis to {self.target}")
        if self.dry_run:
            return f"copied to {self.target}"
        files = [p for p in self.source.rglob("*") if p.is_file() and not not_copied(p.relative_to(self.source))]
        shown = self.counting("copying", len(files), sum(p.stat().st_size for p in files))
        for src in files:
            dst = self.target / src.relative_to(self.source)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            shown.add(src.stat().st_size)
        shown.finish()
        return f"copied to {self.target} ({len(files)} files)"

    def fix_permissions(self):
        """FAT and exFAT sticks carry no Unix permissions: set them, never inherit."""
        if self.dry_run:
            return
        for path in self.target.rglob("*"):
            if not_copied(path.relative_to(self.target)):
                continue
            if path.is_dir():
                path.chmod(0o755)
            elif path.is_file():
                executable = (path.parent.name == "scripts" or path.suffix == ".sh"
                              or path.name.startswith("oasis-"))
                path.chmod(0o755 if executable else 0o644)

    def python_env(self):
        venv = self.target / ".venv"
        py = venv / "bin" / "python"
        self.run(sys.executable, "-m", "venv", str(venv))
        bundle = json.loads((self.tree / "src/oasis/configuration/core/bundle.json").read_text())
        pyver = f"{sys.version_info.major}.{sys.version_info.minor}"
        wheels = self.tree / "bundle" / "wheels" / f"{self.arch}-py{pyver}"
        deps = packages(self.tree)
        if wheels.is_dir():
            self.run(str(py), "-m", "pip", "install", "--no-index", "--find-links", str(wheels), *deps)
            how = "from the bundle"
        else:
            known = [t for t in bundle["targets"] if t["arch"] == self.arch and t["python"] == pyver]
            if not known:
                self.say(f"note: the bundle has no wheels for {self.arch} / Python {pyver}")
            self.run(str(py), "-m", "pip", "install", *deps)
            how = "from the network (no bundle)"
        # The package itself is imported from the tree: a .pth file, no build step.
        site = self.run(str(py), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])").stdout.strip()
        if not self.dry_run:
            Path(site, "oasis-station.pth").write_text(str(self.target / "src") + "\n")
        return f"venv {how}"

    def data(self):
        data_dir = self.target / "data"
        moved = ""
        if data_dir.exists():
            if not self.ask("Existing station data found (callsign, settings, logs). "
                            "A clean install starts over without it. Continue?"):
                raise Failed("stopped: existing data kept, nothing changed")
            aside = self.target / f"data.old-{datetime.now().strftime('%Y-%m-%dT%H%M%S')}"
            self.say(f"moving the old data to {aside.name}")
            if not self.dry_run:
                data_dir.rename(aside)
            moved = f"; old data moved to {aside.name}"
        seeded = 0
        if not self.dry_run:
            (data_dir / "user").mkdir(parents=True)
            for root in userfiles.ROOTS:
                (data_dir / "user" / root).mkdir(exist_ok=True)
            seeded = self.seed_user_files(data_dir / "user")
            conn = db.connect(data_dir / "state.db")
            db.seed_station_defaults(conn)
            safety.seed(conn)                        # the thresholds oasis-safety reads (decided 2026-09-30)
            conn.close()
        return "data/ and state.db created" + (f"; {seeded} of your files copied in" if seeded else "") + moved

    def restore_data(self):
        """data/ from a backup (checked first), or the one already here."""
        data_dir = self.target / "data"
        folder = self.backup_from
        if folder is None:
            here = backup.found(self.source)
            for p in here[:5]:
                self.say(f"  backup {p.name}")
            if here and self.ask(f"Restore the newest backup on this drive, {here[0].name}?"):
                folder = here[0]
        if folder is None:
            if not data_dir.exists():
                raise Failed("nothing to restore: no backup chosen and no data/ here (give --from <backup folder>)")
            detail = "the data/ already here adopted"
        else:
            try:
                index = backup.load_index(folder)
            except backup.Failed as exc:
                raise Failed(str(exc)) from None
            self.say(f"checking the backup's {len(index['files'])} files")
            shown = self.counting("checking", len(index["files"]), sum(f["size"] for f in index["files"].values()))
            bad = [] if self.dry_run else backup.check_folder(folder, index, each=shown.add)
            shown.finish()
            if bad:
                raise Failed(f"the backup is damaged: {len(bad)} file(s) missing or altered: {', '.join(bad[:10])}")
            if data_dir.exists():
                if not self.ask("This machine has station data already. The backup replaces it "
                                "(the old one is moved aside). Continue?"):
                    raise Failed("stopped: the data here kept, nothing changed")
                aside = self.target / f"data.old-{datetime.now().strftime('%Y-%m-%dT%H%M%S')}"
                self.say(f"moving the data here to {aside.name}")
                if not self.dry_run:
                    data_dir.rename(aside)
            if not self.dry_run:
                mine = {k: f for k, f in index["files"].items() if k.startswith("data/")}
                shown = self.counting("restoring", len(mine), sum(f["size"] for f in mine.values()))
                n = backup.put_back(folder, index, "data", data_dir, skip=("installer-queue", "access"), each=shown.add)
                shown.finish()
                self.say(f"{n} files into data/")
            self.folder, self.index = Path(folder), index
            detail = (f"data/ from backup {Path(folder).name} (made {index['created']} on {index['host']}, "
                      f"oasis {index['version']})")
        if not self.dry_run and (data_dir / "user").is_dir():
            seeded = self.seed_user_files(data_dir / "user")      # the stick's files fill only what is missing
            detail += f"; {seeded} of your files from the stick" if seeded else ""
        if not self.dry_run:
            try:
                db.connect(data_dir / "state.db").close()          # an older schema migrates; a newer is refused
            except Exception as exc:                               # noqa: BLE001: whatever stops it, said
                raise Failed(f"state.db: {exc}") from None
            (data_dir / "installer-queue").mkdir(exist_ok=True)
        return detail

    def features(self):
        """Every selected feature installed again by the worker, in need order."""
        if self.dry_run:
            return "would install the selected features again"
        os.environ[paths.DATA_DIR_ENV] = str(self.target / "data")
        from oasis.common import jobs
        conn = db.connect(self.target / "data" / "state.db")
        selected = db.selected_features(conn)
        conn.close()
        order = replay_order(selected)
        if not order:
            return "no feature was selected"
        queued = [(f, jobs.submit("install_feature", {"feature": f, "user": self.user})) for f in order]
        ok, failed, reboot = [], [], False
        for i, (feature, job_id) in enumerate(queued, 1):
            self.say(f"[{i}/{len(queued)}] installing {feature}...")
            with progress.Waiting(feature, out=self.stream()) as waited:
                result = self._wait(jobs, job_id)
            if result and result.get("ok"):
                ok.append(feature)
                reboot = reboot or any(s.get("reboot") for s in result.get("steps", []))
                self.say(f"  OK   {feature} ({waited.seconds()} s)")
            else:
                failed.append(feature)
                self.say(f"  FAIL {feature}: {(result or {}).get('error') or 'no result in time'}")
        self.feature_report = (ok, failed, reboot)
        detail = f"{len(ok)} of {len(order)} installed" + (f"; failed: {', '.join(failed)}" if failed else "")
        return detail + ("; a reboot is needed (a board's overlay)" if reboot else "")

    HOTSPOT = "ap_fallback"

    def hotspot(self):
        """The offline hotspot, installed with every station that has Wi-Fi (the maintainer,
        2026-10-24): a box with no screen, no known network and no internet is reached only
        through it. Selected and installed as Setup does it; Setup can remove it."""
        if not has_wifi():
            return "skipped: no Wi-Fi interface on this machine"
        if self.dry_run:
            return "would install the offline hotspot"
        os.environ[paths.DATA_DIR_ENV] = str(self.target / "data")
        from oasis.common import jobs
        conn = db.connect(self.target / "data" / "state.db")
        try:
            if self.HOTSPOT in db.selected_features(conn):
                return "already installed"
            db.select_feature(conn, self.HOTSPOT, True)
        finally:
            conn.close()
        job_id = jobs.submit("install_feature", {"feature": self.HOTSPOT, "user": self.user})
        self.say("installing the offline hotspot...")
        with progress.Waiting(self.HOTSPOT, out=self.stream()):
            result = self._wait(jobs, job_id)
        if result and result.get("ok"):
            return "installed: with no known network in range the station raises the OASIS hotspot"
        # Not a failed install: the base works; Setup offers it again.
        return f"not installed ({(result or {}).get('error') or 'no result in time'}): install it from Setup"

    def _wait(self, jobs, job_id):
        deadline = time.monotonic() + JOB_WAIT_S
        while time.monotonic() < deadline:
            st = jobs.status(job_id)
            if st and st["state"] == "done":
                return st["result"]
            time.sleep(2)
        return None

    def plugins_files(self):
        """What plugins keep outside data/, back where it was, with its owner."""
        if self.index is None:
            return "nothing outside data/ to put back (no backup taken)"
        done = []
        for item in self.index["items"]:
            if item["id"] == "data":
                continue
            dest = item["source"]
            old_home = str(Path(self.index["items"][0]["source"]).parent.parent)   # <home>/oasis-station/data
            if dest.startswith(old_home + "/"):
                dest = str(Path.home()) + dest[len(old_home):]
            owner = self.user if item["owner"] == "operator" else item["owner"]
            try:
                pwd.getpwnam(owner)
            except KeyError:
                self.say(f"  {item['id']}: skipped, no user {owner} here (its feature is not installed)")
                continue
            plugin = item["id"].split(".", 1)[0]
            stop = [u for u in self._units_of(plugin)
                    if self.run("systemctl", "is-active", "--quiet", u, check=False).returncode == 0]
            for u in stop:
                self.run("systemctl", "stop", u, root=True)
            self.run(sys.executable, str(Path(backup.__file__)), "--put-back", str(self.folder), item["id"], dest, owner,
                     root=True)
            for u in stop:
                self.run("systemctl", "start", u, root=True)
            done.append(item["id"])
        return ", ".join(done) + " put back" if done else "nothing to put back"

    def _units_of(self, plugin):
        from oasis.common import features, hardware
        m = features.manifests().get(plugin, {})
        units_ = {u for spec in m.get("services", {}).values() for u in hardware.every_slot(spec.get("units", []))}
        return sorted(u if "." in u else f"{u}.service" for u in units_)

    def seed_user_files(self, user_dir):
        """The operator's own files from the stick's user/ (beside this release;
        create-oasis-offline fills it from the repo's data/user/, the operator may
        add to it by hand): every file, subfolders too, copied in, never over a
        file already there. The folders' READMEs and hidden files stay behind."""
        source = self.source / "user"
        copied = 0
        for path in sorted(source.rglob("*")) if source.is_dir() else []:
            rel = path.relative_to(source)
            if (not path.is_file() or len(rel.parts) < 2 or any(p.startswith(".") for p in rel.parts)
                    or (len(rel.parts) == 2 and rel.name == "README.txt")):
                continue
            dst = user_dir / rel
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dst)
                copied += 1
        return copied

    def root_copy(self):
        """src/ copied root-owned to /opt/oasis-station/<version>, `current` moved to it,
        the bundle's apt indexes pinned, the operator recorded; versions beyond KEEP go."""
        version = codecopy.version_of(self.tree / "src")
        if not version:
            raise Failed("no version.json in this tree")
        base, dest = codecopy.BASE, codecopy.BASE / version
        new = codecopy.BASE / f".{version}.new"
        self.run("rm", "-rf", str(new), root=True)
        self.run("install", "-d", "-m", "0755", "-o", "root", "-g", "root", str(base), str(new), root=True)
        self.run("cp", "-R", str(self.tree / "src"), str(new), root=True)
        self.run("find", str(new), "-name", "__pycache__", "-prune", "-exec", "rm", "-rf", "{}", "+", root=True)
        self.run("chown", "-R", "root:root", str(new), root=True)
        self.run("chmod", "-R", "u+rwX,go+rX,go-w", str(new), root=True)
        pins = codecopy.bundle_pins(self.tree / "bundle" / "apt") if not self.dry_run else {}
        self.write_root(new / codecopy.BUNDLE_PINS, json.dumps(pins, indent=2) + "\n")
        self.run("rm", "-rf", str(dest), root=True)
        self.run("mv", str(new), str(dest), root=True)
        self.run("ln", "-sfn", version, str(base / ".current.new"), root=True)
        self.run("mv", "-T", str(base / ".current.new"), str(codecopy.CURRENT), root=True)
        for old in ([] if self.dry_run else codecopy.stale()):
            self.run("rm", "-rf", str(old), root=True)
        self.write_root(codecopy.OPERATOR_FILE, f"{self.user}\n")
        return f"{dest} (root-owned), the worker's code; operator {self.user}"

    def privilege_layer(self):
        text = privileges.sudoers_text(self.user, shutil.which("systemctl") or "/usr/bin/systemctl")
        if not self.dry_run and not privileges.validate(text, visudo=self._visudo()):
            raise Failed("the generated sudoers file did not pass visudo; nothing installed")
        self.write_root(privileges.declared()["sudoers_path"], text, "0440")
        # Core's own root helpers (privileges.json "helpers": Wi-Fi's netctl),
        # a root-owned copy each: a sudo rule never points at the operator's tree.
        for name, spec in sorted(privileges.declared()["helpers"].items()):
            source = Path(str(paths.package_files())) / spec["source"]
            self.write_root(privileges.helper_path(name), source.read_text(), "0755")
        self.run("ln", "-sfn", str(privileges.helper_path("pin")), str(station_pin.LINK), root=True)   # sudo oasis-pin --reset
        data_dir = self.target / "data"
        queue = data_dir / "installer-queue"
        if not self.dry_run:
            queue.mkdir(parents=True, exist_ok=True)
        self.write_root(f"/etc/systemd/system/{units.INSTALLER_PATH}", units.installer_path(queue))
        self.write_root(f"/etc/systemd/system/{units.INSTALLER_SERVICE}",
                        units.installer_service(codecopy.CURRENT / "src", self.target, data_dir))
        self.run("systemctl", "daemon-reload", root=True)
        return "sudoers generated and validated; installer worker armed (the root-owned copy)"

    def wifi(self):
        """Wi-Fi power save off (units.WIFI_CONF). NetworkManager applies its file when a
        network is joined; iw sets the interfaces now, so the link install may be running
        over is never dropped."""
        if not Path(units.WIFI_CONF).parents[1].is_dir():
            return "skipped: no NetworkManager on this machine"
        self.write_root(units.WIFI_CONF, units.WIFI_CONF_TEXT)
        if shutil.which("nmcli"):
            self.run("nmcli", "general", "reload", "conf", root=True, check=False)
        iw = shutil.which("iw") or "/usr/sbin/iw"
        devices = wifi_devices() if Path(iw).exists() else []
        for dev in devices:
            self.run(iw, "dev", dev, "set", "power_save", "off", root=True, check=False)
        return "power save off" + (f" ({', '.join(devices)} now)" if devices else " from the next join")

    def station_pin(self):
        """The master PIN: asked once, when none is set, and handed to oasis-pin on
        its standard input. Never an argument (history, ps, sudo's log)."""
        if station_pin.is_set():
            return "set (kept)"
        helper = str(privileges.helper_path("pin"))
        unset = "not set: Setup opens only on this station's own screen until  sudo oasis-pin --set"
        if self.dry_run:
            return f"would ask for the station PIN and run sudo {helper} --set --stdin"
        pin = self._pin()
        if pin is None:
            self.say(unset)
            return unset
        self.run(helper, "--set", "--stdin", root=True, input=pin + "\n")
        return "set (only its hash is kept, root's)"

    def _pin(self):
        """The PIN from --pin-stdin or the terminal (three tries), or None."""
        if self.pin_stdin:
            pin = sys.stdin.readline().strip()
            if not station_pin.valid(pin):
                raise Failed(f"--pin-stdin: {station_pin.MIN_LEN} to {station_pin.MAX_LEN} digits")
            return pin
        if not sys.stdin.isatty():
            return None
        self.say("The station PIN opens Setup from any screen. Only its hash is kept; "
                 "forgotten, it is reset here with  sudo oasis-pin --reset")
        for _ in range(3):
            try:
                pin = getpass.getpass(f"Station PIN ({station_pin.MIN_LEN} to {station_pin.MAX_LEN} digits): ")
                again = getpass.getpass("Again: ")
            except (EOFError, KeyboardInterrupt):
                return None
            if pin != again:
                self.say("they did not match")
            elif not station_pin.valid(pin):
                self.say(f"{station_pin.MIN_LEN} to {station_pin.MAX_LEN} digits")
            else:
                return pin
        return None

    def _visudo(self):
        return shutil.which("visudo") or "/usr/sbin/visudo"

    def services(self):
        for old in units.RETIRED:
            if Path(units.SYSTEMD_DIR, old).exists():
                self.say(f"retiring {old}: renamed")
                self.run("systemctl", "disable", "--now", old, root=True)
                self.run("rm", "-f", f"/etc/systemd/system/{old}", root=True)
        py = self.target / ".venv/bin/python"
        self.write_root(f"/etc/systemd/system/{units.SERVER}",
                        units.server(self.user, self.target, py, self.target / "data"))
        self.write_root(f"/etc/systemd/system/{units.STATE}",
                        units.state(self.user, self.target, py, self.target / "data"))
        self.write_root(f"/etc/systemd/system/{units.DETECT}",
                        units.detect(self.user, self.target, py, self.target / "data"))
        self.write_root(f"/etc/systemd/system/{units.SAFETY}",
                        units.safety(self.user, self.target, py, self.target / "data"))
        self.write_root(f"/etc/systemd/system/{units.REFRESH_SERVICE}",
                        units.refresh_service(self.user, self.target, py, self.target / "data"))
        self.write_root(f"/etc/systemd/system/{units.REFRESH_TIMER}", units.refresh_timer())
        ttyd = self.tree / "bundle" / "bin" / self.arch / "ttyd"
        helper_dir = Path(privileges.declared()["helper_dir"])
        webssh = "web terminal skipped: no ttyd in the bundle"
        if ttyd.exists():
            self.run("install", "-D", "-m", "0755", "-o", "root", "-g", "root",
                     str(ttyd), str(helper_dir / "ttyd"), root=True)
            self.write_root(helper_dir / "oasis-webssh-login", units.WEBSSH_LOGIN, "0755")
            self.write_root(f"/etc/systemd/system/{units.WEBSSH}",
                            units.webssh(helper_dir / "ttyd", helper_dir / "oasis-webssh-login"))
            webssh = f"web terminal on :{units.WEBSSH_PORT}"
        self.run("systemctl", "daemon-reload", root=True)
        enable = [units.STATE, units.DETECT, units.SAFETY, units.SERVER, units.INSTALLER_PATH, units.REFRESH_TIMER] + (
            [units.WEBSSH] if "skipped" not in webssh else [])
        self.run("systemctl", "enable", "--now", *enable, root=True)
        return f"web server on :8083; state and events on :{units.STATE_PORT}; {webssh}"

    def ledger(self):
        if self.dry_run:
            return "would record base and webssh"
        conn = db.connect(self.target / "data" / "state.db")
        db.record_installed(conn, "base", __version__)
        if (self.target / "bundle" / "bin" / self.arch / "ttyd").exists():
            db.record_installed(conn, "webssh", __version__)
        conn.close()
        return "recorded"

    # -- the run ---------------------------------------------------------------

    STEPS = [("preflight", "preflight"), ("manifest", "verify_manifest"), ("location", "place"),
             ("python", "python_env"), ("data", "data"), ("code copy", "root_copy"), ("privileges", "privilege_layer"),
             ("Wi-Fi", "wifi"), ("services", "services"), ("ledger", "ledger"), ("PIN", "station_pin"),
             ("hotspot", "hotspot")]

    RESTORE = [("preflight", "preflight"), ("manifest", "verify_manifest"), ("location", "place"),
               ("python", "python_env"), ("data", "restore_data"), ("code copy", "root_copy"),
               ("privileges", "privilege_layer"), ("Wi-Fi", "wifi"),
               ("services", "services"), ("ledger", "ledger"), ("PIN", "station_pin"), ("features", "features"),
               ("hotspot", "hotspot"), ("plugins' files", "plugins_files")]

    SYNC = [("python", "python_env"), ("code copy", "root_copy"), ("privileges", "privilege_layer"),
            ("Wi-Fi", "wifi"), ("PIN", "station_pin")]

    def restore(self):
        return self.clean(self.RESTORE)

    def sync(self):
        return self.clean(self.SYNC)

    def clean(self, steps=None):
        steps = steps or self.STEPS
        for i, (name, method) in enumerate(steps, 1):
            # Each step named as it starts and as it ends, with its time (the maintainer, 2026-10-09).
            self.say(f"\n== [{i}/{len(steps)}] {name}")
            began = time.monotonic()
            try:
                detail = getattr(self, method)()
                if method == "place":
                    self.fix_permissions()
            except Failed as exc:
                self.say(f"   [{i}/{len(steps)}] {name}: FAILED after {int(time.monotonic() - began)} s")
                self.report.append((name, False, str(exc)))
                self._summary()
                return 1
            self.say(f"   [{i}/{len(steps)}] {name}: done in {int(time.monotonic() - began)} s")
            self.report.append((name, True, f"would: {detail}" if self.dry_run else detail))
        self._summary()
        host = platform.node().split(".")[0]
        if getattr(self, "feature_report", (None, None, False))[2]:
            # Said last, where it is read: the summary's line was missed on .46 (2026-10-09).
            self.say("\nReboot first: a board's overlay takes effect then (sudo reboot).")
        self.say(f"\nOpen http://{host}.local:8083 (or this machine's address) and finish in Setup.")
        return 0

    def _summary(self):
        self.say("\n== summary")
        for name, ok, detail in self.report:
            self.say(f"  {'OK  ' if ok else 'FAIL'} {name:<11} {detail}")


def packages(tree):
    """The venv's packages: pyproject.toml's dependencies, the one list."""
    try:
        return tomllib.loads((Path(tree) / "pyproject.toml").read_text())["project"]["dependencies"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        raise Failed(f"pyproject.toml has no package list: {exc}") from exc


def wifi_devices(net="/sys/class/net"):
    """This machine's Wi-Fi interfaces (a wireless/ folder under the device)."""
    try:
        return sorted(dev for dev in os.listdir(net) if os.path.isdir(os.path.join(net, dev, "wireless")))
    except OSError:
        return []


def has_wifi(net="/sys/class/net"):
    return bool(wifi_devices(net))


def replay_order(selected, ms=None):
    """The selected features in an order their needs allow: each after what it
    needs, the provider the station had chosen kept (a need met by one selected
    feature names it)."""
    from oasis.common import graph
    chosen, done, choices = set(selected), [], {}
    for f in sorted(chosen):
        for need in graph.needs(f, ms):
            provs = [p for p in graph.providers(need, ms) if p in chosen]
            if len(provs) == 1:
                choices[need] = provs[0]
    for f in sorted(chosen):
        try:
            plan = graph.plan_install(f, have=done, choices=choices, ms=ms)
        except ValueError:
            continue
        done += [x for x in plan["order"] if x not in done]
    return done


def _keep_sudo_alive(stop):
    while not stop.wait(50):
        subprocess.run(["sudo", "-n", "-v"], capture_output=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="install.sh", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clean", action="store_true", help="a fresh install on this host")
    parser.add_argument("--restore", action="store_true", help="install, then the station from a backup")
    parser.add_argument("--from", dest="backup_from", help="with --restore: the backup folder")
    parser.add_argument("--sync", action="store_true",
                        help="bring the root-owned copy the installer worker runs to this tree's version")
    parser.add_argument("--dry-run", action="store_true", help="print every action, change nothing")
    parser.add_argument("--pin-stdin", action="store_true",
                        help="the station PIN from standard input (asked on the terminal otherwise)")
    argv = sys.argv[1:] if argv is None else argv
    if any(a.startswith("--pin") and a != "--pin-stdin" for a in argv):
        print("The station PIN is never typed on the command line: install asks for it (or --pin-stdin).")
        return 2
    args = parser.parse_args(argv)
    if sum((args.clean, args.restore, args.sync)) > 1:
        parser.error("one of --clean, --restore, --sync")
    if not args.clean and not args.restore and not args.sync:
        parser.print_help()
        print("\nOn a USB stick the scripts are not executable: run  bash install.sh --clean")
        return 0
    if os.geteuid() == 0 and os.environ.get("SUDO_USER") and sys.platform == "linux":
        # Under sudo, ~ is root's: the station would be looked for in /root/oasis-station
        # (.28, .31 2026-10-24: "no version.json in this tree"). install asks for sudo itself.
        print(f"Run install as {os.environ['SUDO_USER']}, not with sudo: it asks for the password itself.\n"
              f"  bash install.sh {' '.join(argv)}".rstrip())
        return 2
    source = TARGET if args.sync else SRC.parent            # --sync: the tree in place, as it is now
    inst = Installer(source, TARGET, dry_run=args.dry_run, backup_from=args.backup_from, pin_stdin=args.pin_stdin)
    stop = threading.Event()
    if not args.dry_run and os.geteuid() != 0 and sys.platform == "linux":
        if subprocess.run(["sudo", "-v"]).returncode != 0:
            print("sudo is required for the root steps.")
            return 1
        threading.Thread(target=_keep_sudo_alive, args=(stop,), daemon=True).start()
    try:
        return inst.restore() if args.restore else inst.sync() if args.sync else inst.clean()
    finally:
        stop.set()


if __name__ == "__main__":
    sys.exit(main())
