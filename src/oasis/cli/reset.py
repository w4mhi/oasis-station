"""Factory reset: the station without OASIS, then a reboot. A root job
(factory_reset), queued from Setup's DANGER card, run by the installer worker.

Root needs no sudoers to reboot, and the reboot is SCHEDULED FIRST, as a
systemd timer: old oasis's reset removed its own sudoers grant and then could
not reboot (.31, 2026-10-09). Whatever the later steps do, the timer fires.

In order:
  1. the reboot scheduled (REBOOT_SAFETY_S), as a transient timer in PID 1
  2. every oasis unit and every unit a plugin runs stopped (the reconciler's
     oasis-state first, so nothing is started again), oasis-web last of all
  3. a backup, when the operator asked for one: data/ and what plugins keep
     outside it, to ~/oasis-station/backup/<date-time>/ (backup.sh's format,
     so install --restore finds it), read back; a failed backup stops the reset
     with nothing removed and the reboot cancelled
  4. every installed feature removed, what needs another first
  5. core removed: its units, the installer worker, sudoers, the root helpers,
     the Wi-Fi power-save file, the station PIN and its wrong tries (the box comes back with none: install
     asks again); then oasis-web, so the page follows the reset until here
  6. data/ and what plugins keep outside it deleted (kept in the backup, or
     gone for good: the operator's choice)
  7. the reboot brought forward (REBOOT_FINAL_S)
  8. the root-owned copy of the code this job runs from (/opt/oasis-station) and
     the recorded operator: last, every import done

What stays: the code in ~/oasis-station (bash install.sh --clean starts over),
the backup, and the OS (the OASIS-AP profile is kept, as removing the fallback
always keeps it).
"""
import pwd
import shutil
import subprocess
from pathlib import Path

from oasis.common import codecopy, db, features, graph, paths, privileges, station_pin, units

REBOOT_UNIT = "oasis-factory-reboot"
REBOOT_SAFETY_S = 900          # if a step hangs, the station still reboots
REBOOT_FINAL_S = 20            # the page has time to say so before it goes
CORE_UNITS = [units.REFRESH_TIMER, units.INSTALLER_PATH, units.STATE, units.DETECT, units.SAFETY,
              units.WEBSSH, units.REFRESH_SERVICE]
LAST_UNIT = units.SERVER       # the page follows the reset until this stops
SELF_UNIT = units.INSTALLER_SERVICE    # the worker running this: its file goes, the process finishes


class Reset:
    def __init__(self, user, backup, log, run=subprocess.run, dry_run=False, root=None, home=None):
        self.user = user
        self.backup = backup
        self.log = log
        self.runner = run
        self.dry_run = dry_run
        self.root = Path(root) if root else paths.data_dir().parent
        self.home = Path(home) if home else Path(pwd.getpwnam(user).pw_dir)
        self.steps = []

    def say(self, line):
        try:
            self.log(line)
        except OSError:          # the log lives in data/: gone once data/ is
            pass

    def step(self, name, ok=True, error=None):
        self.steps.append({"name": name, "ok": ok, **({"error": error} if error else {})})
        self.say(f"{'ok' if ok else 'FAILED'}: {name}{f' ({error})' if error else ''}")
        return ok

    def sh(self, *argv):
        self.say(("would run: " if self.dry_run else "run: ") + " ".join(argv))
        if self.dry_run:
            return subprocess.CompletedProcess(argv, 0, "", "")
        return self.runner(list(argv), capture_output=True, text=True)

    # -- 1, 7: the reboot ------------------------------------------------------------

    def schedule_reboot(self, seconds):
        self.sh("systemctl", "stop", f"{REBOOT_UNIT}.timer")       # one at a time: a later call brings it forward
        r = self.sh("systemd-run", f"--unit={REBOOT_UNIT}", f"--on-active={seconds}", privileges.SYSTEMCTL, "reboot")
        return self.step(f"reboot scheduled in {seconds} s", r.returncode == 0, (r.stderr or "").strip()[:200] or None)

    def cancel_reboot(self):
        self.sh("systemctl", "stop", f"{REBOOT_UNIT}.timer")
        self.step("scheduled reboot cancelled")

    # -- 2: stop -------------------------------------------------------------------------

    def units_running(self):
        listed = self.sh("systemctl", "list-units", "--all", "--plain", "--no-legend", "oasis-*").stdout or ""
        names = {line.split()[0] for line in listed.splitlines() if line.strip()} | set(features.granted_units())
        names -= {SELF_UNIT, LAST_UNIT, f"{REBOOT_UNIT}.timer", f"{REBOOT_UNIT}.service"}
        first = [u for u in CORE_UNITS if u in names]
        return first + sorted(names - set(first))

    def stop(self):
        stopped = []
        for unit in self.units_running():
            if self.sh("systemctl", "stop", unit).returncode == 0:
                stopped.append(unit)
        self.stopped = stopped
        return self.step(f"stopped {len(stopped)} unit(s)")

    def start_again(self):
        for unit in reversed(getattr(self, "stopped", [])):
            self.sh("systemctl", "start", unit)
        self.step("what was stopped started again")

    # -- 3: backup -----------------------------------------------------------------------

    def make_backup(self):
        from oasis.cli import backup
        # to the folder holding the station: its backup/ beside data/, where install --restore looks
        b = backup.Backup(self.root, self.user, to=self.root.parent, dry_run=self.dry_run, out=self.say,
                          run=self.runner, home=self.home)
        try:
            for method in ("gather", "checkpoint", "copy", "verify"):
                self.say(f"backup: {getattr(b, method)()}")
        except (backup.Failed, OSError) as exc:
            return self.step("backup", False, str(exc)[:300])
        self.backup_dest = getattr(b, "dest", None)
        if self.backup_dest is not None:       # the operator's to restore from, not root's
            self.sh("chown", "-R", f"{self.user}:", str(self.backup_dest))
        return self.step(f"backup in {self.backup_dest or self.root / 'backup'}")

    # -- 4: features ---------------------------------------------------------------------

    def installed(self):
        conn = db.connect()
        try:
            return features.installed(conn)
        finally:
            conn.close()

    @staticmethod
    def removal_order(have, ms=None):
        """Every installed feature, each after what needs it (options before their plugin)."""
        left, order = set(have), []
        while left:
            free = sorted(f for f in left if not graph.dependents(f, left, ms)
                          and not any((ms or features.nodes()).get(o, {}).get("parent") == f for o in left))
            if not free:                    # a loop: take them as they are rather than never finish
                free = sorted(left)
            order += free
            left -= set(free)
        return order

    def remove_features(self):
        have = self.installed()
        failed = []
        for fid in self.removal_order(have):
            self.say(f"remove {fid}")
            try:
                steps = features.remove_job({"feature": fid, "dry_run": self.dry_run}, self.say)
                if not all(s.get("ok", True) for s in steps):
                    failed.append(fid)
            except Exception as exc:        # one feature's remover never stops the reset
                self.say(f"{fid}: {exc}")
                failed.append(fid)
        return self.step(f"{len(have)} feature(s) removed", not failed,
                         f"not cleanly: {', '.join(failed)}" if failed else None)

    # -- 5: core -------------------------------------------------------------------------

    def remove_core(self):
        d = privileges.declared()
        for unit in [*CORE_UNITS, SELF_UNIT, *units.RETIRED]:
            self.sh("systemctl", "disable", unit)
            self.remove(Path(units.SYSTEMD_DIR) / unit)
        self.remove(Path(d["sudoers_path"]))
        self.remove(Path(d["helper_dir"]))
        self.remove(Path(units.WIFI_CONF))
        for path in (station_pin.PIN_FILE, station_pin.TRIES_DIR, station_pin.LINK):
            self.remove(path)
        self.sh("systemctl", "daemon-reload")
        return self.step("core removed: units, the installer worker, sudoers, the root helpers, the station PIN")

    def stop_web(self):
        self.say("the web server stops now: this page will lose the station")
        self.sh("systemctl", "disable", "--now", LAST_UNIT)
        self.remove(Path(units.SYSTEMD_DIR) / LAST_UNIT)
        return self.step("web server stopped")

    # -- 6: data ---------------------------------------------------------------------------

    def delete_data(self):
        from oasis.cli import backup
        gone = [Path(i["source"]) for i in backup.items(self.root, self.home)]
        for path in reversed(gone):          # data/ last: the job's own log is in it
            self.remove(path)
        return self.step("station data deleted" + (" (kept in the backup)" if self.backup else " for good"))

    # -- 8: the code this job runs ---------------------------------------------------------

    def remove_copy(self):
        self.remove(codecopy.BASE)
        self.remove(codecopy.OPERATOR_FILE.parent)
        return self.step("the installer's root-owned code copy removed")

    def remove(self, path):
        self.say(("would remove " if self.dry_run else "remove ") + str(path))
        if self.dry_run or not (path.exists() or path.is_symlink()):
            return
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)

    # -- the run -----------------------------------------------------------------------------

    def run(self):
        if not self.schedule_reboot(REBOOT_SAFETY_S):
            return self.steps                       # no reboot guaranteed: touch nothing
        self.stop()
        if self.backup and not self.make_backup():
            self.start_again()
            self.cancel_reboot()
            return self.steps
        self.remove_features()
        self.remove_core()
        self.stop_web()
        self.delete_data()                  # before the reboot is brought forward: never cut short
        self.schedule_reboot(REBOOT_FINAL_S)
        self.remove_copy()                  # this job's own code: nothing is imported after it
        return self.steps


def job(payload, log):
    """The worker's handler: {"user", "backup": bool, "dry_run"}."""
    return Reset(payload["user"], bool(payload.get("backup")), log, dry_run=bool(payload.get("dry_run"))).run()
