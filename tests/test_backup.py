"""backup and install --restore: what is copied, that a copy is checked, and that
it goes back where it came from."""
import json
import sqlite3
import subprocess
import sys
from datetime import datetime

import pytest

from oasis.cli import backup as B
from oasis.cli import install as I
from oasis.common import db


def station(tmp_path):
    """A station's tree: data/ with state.db, an overlay, the installer's queue."""
    root = tmp_path / "home" / "oasis-station"
    data = root / "data"
    (data / "maps" / "overlays").mkdir(parents=True)
    (data / "maps" / "overlays" / "zones.geojson").write_text('{"type": "FeatureCollection", "features": []}')
    (data / "installer-queue").mkdir()
    (data / "installer-queue" / "old.result.json").write_text("{}")
    (data / "aprs").mkdir()
    (data / "aprs" / "graywolf.json").write_text('{"password": "x"}')
    (data / "aprs" / "graywolf.json").chmod(0o600)
    db.connect(data / "state.db").close()
    return root


def quiet(argv, **kw):
    """systemctl and lsblk as a machine with nothing running and no drive."""
    return subprocess.CompletedProcess(argv, 1, "", "")


def take(tmp_path, root):
    drive = tmp_path / "drive"
    drive.mkdir(exist_ok=True)
    lines = []
    b = B.Backup(root, None, to=drive, out=lines.append, run=quiet, home=tmp_path / "home")
    assert b.run(lock=tmp_path / "backup.lock") == 0, "\n".join(lines)
    (folder,) = (drive / "oasis-station" / "backup").iterdir()
    return folder, lines


def test_the_items_are_data_then_what_plugins_declare():
    ms = {"aprs": {"backup": [{"id": "graywolf", "path": "/var/lib/graywolf", "owner": "graywolf"}]},
          "winlink": {"backup": [{"id": "mailbox", "path": "~/.local/share/pat", "owner": "operator"}]},
          "adsb": {}}
    out = B.items("/home/op/oasis-station", "/home/op", ms)
    assert [i["id"] for i in out] == ["data", "aprs.graywolf", "winlink.mailbox"]
    assert out[0]["source"] == "/home/op/oasis-station/data"
    assert out[2]["source"] == "/home/op/.local/share/pat" and out[2]["path"] == "host/winlink.mailbox"
    assert out[1]["owner"] == "graywolf"


def test_the_shipped_plugins_declare_graywolf_and_pats_mailbox():
    ids = [i["id"] for i in B.items("/r", "/h")]
    assert {"aprs.graywolf", "winlink.mailbox"} <= set(ids) and ids[0] == "data"


def test_a_backup_copies_everything_and_reads_it_back(tmp_path):
    root = station(tmp_path)
    folder, lines = take(tmp_path, root)
    assert ":" not in folder.name
    index = json.loads((folder / "backup.json").read_text())
    names = set(index["files"])
    assert {"data/state.db", "data/maps/overlays/zones.geojson", "data/installer-queue/old.result.json",
            "data/aprs/graywolf.json"} <= names
    assert index["files"]["data/aprs/graywolf.json"]["mode"] == 0o600
    assert B.check_folder(folder, index) == []
    assert any("read back and match" in line for line in lines)


def test_a_damaged_backup_is_named(tmp_path):
    folder, _ = take(tmp_path, station(tmp_path))
    index = B.load_index(folder)
    (folder / "data/maps/overlays/zones.geojson").write_text("changed")
    (folder / "data/aprs/graywolf.json").unlink()
    assert sorted(B.check_folder(folder, index)) == ["data/aprs/graywolf.json", "data/maps/overlays/zones.geojson"]


def test_put_back_keeps_modes_and_leaves_out_what_it_is_told(tmp_path):
    folder, _ = take(tmp_path, station(tmp_path))
    index = B.load_index(folder)
    dest = tmp_path / "new" / "data"
    n = B.put_back(folder, index, "data", dest, skip=("installer-queue",))
    assert (dest / "maps/overlays/zones.geojson").exists() and (dest / "state.db").exists()
    assert not (dest / "installer-queue").exists()
    assert (dest / "aprs/graywolf.json").stat().st_mode & 0o777 == 0o600
    assert n == len([f for f in index["files"] if not f.startswith("data/installer-queue/")])


def test_no_drive_no_copy(tmp_path):
    root = station(tmp_path)
    lines = []
    b = B.Backup(root, None, out=lines.append, run=quiet, home=tmp_path / "home", answer="")
    assert b.run() == 1
    assert any("no USB drive is mounted" in line for line in lines)
    assert any("0  this station" in line for line in lines)
    assert not (root / "backup").exists()


@pytest.mark.parametrize("how", [{"here": True}, {"answer": "0"}])
def test_a_backup_kept_on_the_station_goes_beside_data(tmp_path, how):
    root = station(tmp_path)
    lines = []
    b = B.Backup(root, None, out=lines.append, run=quiet, home=tmp_path / "home", **how)
    assert b.run(lock=tmp_path / "backup.lock") == 0, "\n".join(lines)
    (folder,) = (root / "backup").iterdir()
    assert folder in B.found(root)
    assert B.check_folder(folder, B.load_index(folder)) == []
    assert not any(p.name == "backup" for p in (folder / "data").rglob("*"))


def test_a_drive_too_small_stops_before_copying(tmp_path, monkeypatch):
    root = station(tmp_path)
    monkeypatch.setattr(B.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    lines = []
    b = B.Backup(root, None, to=tmp_path, out=lines.append, run=quiet, home=tmp_path / "home")
    assert b.run() == 1 and any("MB free" in line for line in lines)
    assert not (tmp_path / "oasis-station").exists()


def test_the_wal_is_folded_in(tmp_path):
    path = tmp_path / "x.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    assert (tmp_path / "x.db-wal").stat().st_size > 0
    assert B.checkpoint(path)
    assert (tmp_path / "x.db-wal").stat().st_size == 0
    conn.close()
    (tmp_path / "plain.txt").write_text("not a database")
    assert not B.checkpoint(tmp_path / "plain.txt")


def test_fat_names_and_sizes():
    names = {"data/ok.txt": 1, "data/a:b.txt": 1, "data/dir./x": 1, "data/big.db": 5 << 30}
    assert sorted(B.fat_problems(names, "exfat", names)) == ["data/a:b.txt", "data/dir./x"]
    assert "data/big.db (over 4 GB)" in B.fat_problems(names, "vfat", names)
    assert B.fat_problems(names, "ext4", names) == []
    assert B.stamp(datetime(2026, 10, 9, 10, 5, 7)) == "2026-10-09T100507"


def test_only_removable_or_usb_partitions_are_offered():
    lsblk = {"blockdevices": [
        {"name": "mmcblk0", "rm": False, "tran": None, "children": [
            {"name": "mmcblk0p1", "mountpoints": ["/boot/firmware"]}, {"name": "mmcblk0p2", "mountpoints": ["/"]}]},
        {"name": "sda", "rm": True, "tran": "usb", "size": "232G", "children": [
            {"name": "sda1", "mountpoints": ["/media/op/Data"], "label": "Data", "fstype": "exfat"}]},
        {"name": "sdb", "rm": False, "tran": "usb", "children": [{"name": "sdb1", "mountpoints": [None]}]}]}
    assert B.drives(lsblk) == [{"mount": "/media/op/Data", "label": "Data", "fstype": "exfat", "size": ""}]


def test_the_backups_beside_a_release_newest_first(tmp_path):
    for name in ("2026-10-08T100000", "2026-10-09T100000", "not-a-backup"):
        (tmp_path / "backup" / name).mkdir(parents=True)
    for name in ("2026-10-08T100000", "2026-10-09T100000"):
        (tmp_path / "backup" / name / "backup.json").write_text("{}")
    assert [p.name for p in B.found(tmp_path)] == ["2026-10-09T100000", "2026-10-08T100000"]


def test_restore_takes_data_from_a_checked_backup_and_leaves_the_queue(tmp_path):
    folder, _ = take(tmp_path, station(tmp_path))
    target = tmp_path / "pi" / "oasis-station"
    (target / "data").mkdir(parents=True)
    (target / "data" / "keep.txt").write_text("the old data")
    lines = []
    inst = I.Installer(tmp_path / "stick", target, answer=True, out=lines.append, backup_from=folder)
    detail = inst.restore_data()
    assert "data/ from backup" in detail
    assert (target / "data/maps/overlays/zones.geojson").exists()
    assert list((target / "data/installer-queue").iterdir()) == []          # a per-host fact: not taken
    (aside,) = [p for p in target.iterdir() if p.name.startswith("data.old-")]
    assert (aside / "keep.txt").read_text() == "the old data"


def test_restore_refuses_a_damaged_backup_and_changes_nothing(tmp_path):
    folder, _ = take(tmp_path, station(tmp_path))
    (folder / "data/state.db").write_bytes(b"x")
    target = tmp_path / "pi" / "oasis-station"
    (target / "data").mkdir(parents=True)
    inst = I.Installer(tmp_path / "stick", target, answer=True, out=lambda s: None, backup_from=folder)
    with pytest.raises(I.Failed, match="damaged"):
        inst.restore_data()
    assert (target / "data").exists() and not list(target.glob("data.old-*"))


def test_restore_with_nothing_to_restore_says_so(tmp_path):
    target = tmp_path / "pi" / "oasis-station"
    target.mkdir(parents=True)
    inst = I.Installer(tmp_path / "stick", target, answer=False, out=lambda s: None)
    with pytest.raises(I.Failed, match="nothing to restore"):
        inst.restore_data()


def test_the_replay_order_puts_needs_first_and_keeps_the_chosen_provider():
    ms = {"traffic": {}, "rtl_sdr": {"capabilities": ["sdr"]}, "pluto": {"capabilities": ["sdr"]},
          "radio": {"needs": ["sdr"]}, "nwr": {"needs": ["radio", "traffic", "country:us"]},
          "us": {"kind": "country"}, "ax25": {}, "winlink": {"needs": ["ax25"]}}
    order = I.replay_order(["winlink", "nwr", "radio", "pluto", "traffic", "ax25", "us"], ms)
    assert set(order) == {"winlink", "nwr", "radio", "pluto", "traffic", "ax25", "us"}
    assert "rtl_sdr" not in order                                     # the station had chosen the Pluto
    for before, after in (("ax25", "winlink"), ("pluto", "radio"), ("radio", "nwr"), ("traffic", "nwr"), ("us", "nwr")):
        assert order.index(before) < order.index(after)


def test_clean_and_restore_together_are_refused(capsys):
    with pytest.raises(SystemExit):
        I.main(["--clean", "--restore"])


def test_the_web_terminal_is_never_stopped(tmp_path):
    root = station(tmp_path)
    calls = []

    def systemd(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["systemctl", "list-units"]:
            return subprocess.CompletedProcess(argv, 0, "oasis-webssh.service loaded active running x\n"
                                                        "oasis-web.service loaded active running y\n", "")
        if argv[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")
    b = B.Backup(root, None, to=tmp_path, dry_run=True, out=lambda s: None, run=systemd, home=tmp_path / "home")
    assert b.stop().startswith("would stop")
    assert "oasis-web.service" in b.stopped and "oasis-webssh.service" not in b.stopped
    assert not any(c[:2] == ["systemctl", "stop"] for c in calls)        # a dry run stops nothing


def systemd_with(running):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["systemctl", "list-units"]:
            return subprocess.CompletedProcess(argv, 0, "".join(f"{u} loaded active running x\n" for u in running), "")
        if argv[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(argv, 0 if argv[-1] in running else 3, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")
    return run, calls


def test_what_was_stopped_is_started_again_even_when_the_copy_fails(tmp_path, monkeypatch):
    root = station(tmp_path)
    run, calls = systemd_with(["oasis-web.service", "oasis-refresh.timer"])
    monkeypatch.setattr(B.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    lines = []
    b = B.Backup(root, None, to=tmp_path, out=lines.append, run=run, home=tmp_path / "home")
    assert b.run(lock=tmp_path / "backup.lock") == 1                       # too little room
    stops = [c[2] for c in calls if c[:2] == ["systemctl", "stop"]]
    starts = [c[2] for c in calls if c[:2] == ["systemctl", "start"]]
    assert stops == ["oasis-refresh.timer", "oasis-web.service"]            # the timer first
    assert starts == ["oasis-web.service", "oasis-refresh.timer"]           # the service first
    assert any("started again" in line for line in lines)


def test_the_plan_says_what_stops_what_is_copied_and_why_sudo(tmp_path):
    root = station(tmp_path)
    run, calls = systemd_with(["oasis-web.service"])
    b = B.Backup(root, None, to=tmp_path, out=lambda s: None, run=run, home=tmp_path / "home")
    text = "\n".join(b.plan())
    assert "stops 1 unit(s)" in text and "oasis-web.service" in text and "starts them again" in text
    assert "MB: data" in text and "sudo" in text
    assert not any(c[:2] == ["systemctl", "stop"] for c in calls)


def test_a_database_is_checkpointed_as_its_owner_never_as_root(tmp_path):
    db_path = tmp_path / "state.db"
    sqlite3.connect(db_path).close()
    seen = []

    def run(argv, **kw):
        seen.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")
    st = db_path.stat()
    assert B.checkpoint_as_owner(db_path, run=run, euid=0)              # as root: handed to the owner
    (argv, kw), = seen
    assert argv[1] == "-c" and argv[-1] == str(db_path) and (kw["user"], kw["group"]) == (st.st_uid, st.st_gid)
    assert kw["cwd"] == "/" and "/home" not in argv[0] and ".venv" not in argv[0]   # nothing under a 0700 home
    seen.clear()
    assert B.checkpoint_as_owner(db_path, run=run, euid=st.st_uid)      # already its owner: done here
    assert seen == []


def test_the_hidden_checkpoint_flag_folds_the_wal(tmp_path):
    path = tmp_path / "x.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    assert B.main(["--checkpoint", str(path)]) == 0
    assert (tmp_path / "x.db-wal").stat().st_size == 0
    conn.close()


def test_the_reconciler_stops_right_after_the_timers_so_nothing_starts_meanwhile(tmp_path):
    run, calls = systemd_with(["oasis-web.service", "oasis-state.service", "graywolf.service",
                               "oasis-installer.path", "oasis-clock-floor.timer"])
    b = B.Backup(station(tmp_path), None, to=tmp_path, out=lambda line: None, run=run, home=tmp_path / "home")
    order = b.running()
    assert order[:3] == ["oasis-clock-floor.timer", "oasis-installer.path", "oasis-state.service"]


def test_a_unit_that_will_not_stop_still_gets_the_others_started_again(tmp_path):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["systemctl", "list-units"]:
            return subprocess.CompletedProcess(argv, 0, "oasis-installer.path loaded active running x\n"
                                                        "oasis-state.service loaded active running x\n"
                                                        "oasis-web.service loaded active running x\n", "")
        if argv[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(argv, 0 if argv[-1] in ("oasis-installer.path", "oasis-state.service",
                                                                     "oasis-web.service") else 3, "", "")
        if argv[:2] == ["systemctl", "stop"] and argv[2] == "oasis-web.service":
            return subprocess.CompletedProcess(argv, 1, "", "timed out")
        return subprocess.CompletedProcess(argv, 0, "", "")
    b = B.Backup(station(tmp_path), None, to=tmp_path, out=lambda line: None, run=run, home=tmp_path / "home")
    assert b.run(lock=tmp_path / "backup.lock") == 1
    starts = [c[2] for c in calls if c[:2] == ["systemctl", "start"]]
    assert starts == ["oasis-state.service", "oasis-installer.path"]       # what had stopped, the path last


def test_one_backup_at_a_time(tmp_path):
    import fcntl
    lock = tmp_path / "backup.lock"
    held = open(lock, "w")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    lines = []
    b = B.Backup(station(tmp_path), None, to=tmp_path, out=lines.append, run=quiet, home=tmp_path / "home")
    assert b.run(lock=lock) == 1 and any("another backup is running" in line for line in lines)
    held.close()


def test_the_owners_checkpoint_folds_the_wal_with_the_inline_code(tmp_path):
    path = tmp_path / "y.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    r = subprocess.run([sys.executable, "-c", B.CHECKPOINT_PY, str(path)], cwd="/", capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "y.db-wal").stat().st_size == 0
    conn.close()


def test_an_owner_who_cannot_run_it_is_named_never_skipped_quietly(tmp_path, monkeypatch):
    def denied(argv, **kw):
        raise PermissionError(13, "Permission denied")
    assert B.checkpoint_as_owner(_db(tmp_path), run=denied, euid=0) is False


def _db(tmp_path):
    p = tmp_path / "z.db"
    sqlite3.connect(p).close()
    if p.stat().st_uid == 0:              # the root branch never hands over; this test is about the hand-over
        pytest.skip("running as root")
    return p
