"""Factory reset (cli/reset.py): the reboot is scheduled before anything is
removed (old oasis's reset removed its sudoers grant and could not reboot), a
failed backup removes nothing, and Setup asks before it queues it."""
import subprocess
import sys

import pytest

from oasis import __version__
from oasis.cli import reset
from oasis.common import db, jobs
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    (tmp_path / "home").mkdir()
    conn = db.connect(tmp_path / "data" / "state.db")
    db.seed_station_defaults(conn)
    db.record_installed(conn, "ap_fallback", __version__)        # current: nothing stale to refresh
    conn.close()
    return tmp_path


def _run(station, backup, run=None):
    lines = []
    r = reset.Reset("op", backup, lines.append, run=run or subprocess.run, dry_run=True,
                    root=station, home=station / "home")
    steps = r.run()
    return steps, lines


def _at(lines, text):
    return next(i for i, line in enumerate(lines) if text in line)


def test_the_reboot_is_scheduled_before_anything_is_removed_and_brought_forward_last(station):
    steps, lines = _run(station, backup=False)
    assert all(s["ok"] for s in steps), steps
    first = _at(lines, "systemd-run --unit=oasis-factory-reboot --on-active=900")
    assert first < _at(lines, "remove ap_fallback") < _at(lines, "would remove /etc/sudoers.d/oasis")
    assert _at(lines, "would remove /etc/sudoers.d/oasis") < _at(lines, "disable --now oasis-web.service")
    assert _at(lines, "would remove /etc/NetworkManager/conf.d/oasis-wifi-powersave.conf")    # ours: it goes with core
    data = _at(lines, f"would remove {station / 'data'}")
    assert data < _at(lines, "--on-active=20")                     # data never cut short by the reboot
    assert _at(lines, "ok: reboot scheduled in 20 s") < _at(lines, "would remove /opt/oasis-station")
    assert lines[-1].startswith("ok: the installer's root-owned code copy removed")    # its own code, last


def test_a_backup_comes_before_any_removal(station):
    steps, lines = _run(station, backup=True)
    assert all(s["ok"] for s in steps), steps
    assert _at(lines, "backup: would copy") < _at(lines, "remove ap_fallback")
    assert "kept in the backup" in steps[-3]["name"]


def test_a_failed_backup_removes_nothing_and_cancels_the_reboot(station, monkeypatch):
    from oasis.cli import backup
    monkeypatch.setattr(backup.Backup, "copy", lambda self: (_ for _ in ()).throw(backup.Failed("disk full")))
    steps, lines = _run(station, backup=True)
    assert not any("remove ap_fallback" in line or "sudoers" in line for line in lines)
    assert steps[-1]["name"] == "scheduled reboot cancelled"
    assert any(s["name"] == "backup" and not s["ok"] and "disk full" in s["error"] for s in steps)


def test_no_reboot_scheduled_means_nothing_touched(station):
    lines = []
    r = reset.Reset("op", False, lines.append, run=lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "no"),
                    root=station, home=station / "home")
    monkey = r.run()
    assert [s["name"] for s in monkey] == ["reboot scheduled in 900 s"] and not monkey[0]["ok"]


def test_what_needs_another_goes_first_and_an_option_before_its_plugin():
    ms = {"rtl": {"capabilities": ["sdr"]}, "radio": {"needs": ["sdr"]}, "rx": {"needs": ["radio"]},
          "aprs": {}, "aprs.feed": {"parent": "aprs", "needs": ["aprs"]}}
    order = reset.Reset.removal_order({"rtl", "radio", "rx", "aprs", "aprs.feed"}, ms)
    assert order.index("rx") < order.index("radio") < order.index("rtl")
    assert order.index("aprs.feed") < order.index("aprs")


def test_setup_asks_for_the_callsign_and_queues_one_job(station, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    conn = db.connect()
    db.set_station_settings(conn, {"callsign": "N0CALL"})
    conn.close()
    callsign = "N0CALL"
    c = create_app().test_client()
    assert c.post("/api/setup/factory-reset", json={"confirm": callsign}, headers=H).status_code == 400   # backup unsaid
    r = c.post("/api/setup/factory-reset", json={"confirm": "WRONG", "backup": True}, headers=H)
    assert r.status_code == 400 and r.get_json()["code"] == "setup.reset_unconfirmed" and jobs.pending() == []
    jobs.submit("install_feature", {"feature": "x"})
    assert c.post("/api/setup/factory-reset", json={"confirm": callsign, "backup": True},
                  headers=H).get_json()["code"] == "setup.reboot_busy"
    jobs.run_pending({"install_feature": lambda p, log: []})
    body = c.post("/api/setup/factory-reset", json={"confirm": callsign.lower(), "backup": False}, headers=H).get_json()
    [job] = jobs.pending()
    assert body["ok"] and job["type"] == "factory_reset" and job["payload"]["backup"] is False


def test_the_worker_runs_it_and_privileges_allow_it():
    from oasis.cli import worker
    from oasis.common import privileges
    privileges.check_job("factory_reset")
    assert worker.handlers()["factory_reset"] is reset.job


def test_the_station_pin_goes_with_core(station):
    # Decided 2026-10-22: a factory-reset box comes back with no PIN; install asks again.
    _, lines = _run(station, backup=False)
    for path in ("/etc/oasis/pin", "/var/lib/oasis", "/usr/local/sbin/oasis-pin"):
        assert _at(lines, f"would remove {path}") < _at(lines, "disable --now oasis-web.service")
