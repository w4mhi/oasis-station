"""An update rewrites every installed plugin's root-owned files (helpers,
units, drop-ins): a deploy or an update never touches them otherwise, and a
stale helper copy stopped ADS-B on .46 (2026-10-02)."""
import json
import re
import sys

import pytest

from oasis import __version__
from oasis.common import db, features, jobs
from oasis.server import api_setup


def _writes_root_files(pid):
    path = features.folder(pid) / "install.py"
    return path.is_file() and re.search(r"write_root_file|install_helper|write_traffic_units", path.read_text())


def test_every_plugin_that_writes_root_files_can_refresh_them():
    for pid, m in features.manifests().items():
        if _writes_root_files(pid):
            assert m.get("refresh"), f"{pid} writes root-owned files but declares no refresh"


@pytest.mark.parametrize("pid", sorted(p for p, m in features.manifests().items() if m.get("refresh")))
def test_a_refresh_writes_files_and_installs_no_package(pid, monkeypatch, tmp_path):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))     # never the checkout's own data/
    db.connect(tmp_path / "state.db").close()                 # the worker opens it read-only
    ran = []
    monkeypatch.setattr(features.Context, "apt_install", lambda self, *a, **k: ran.append(("apt", a)))
    steps = features.refresh_job({"feature": pid, "user": "oasis", "dry_run": True}, lambda line: ran.append(line))
    assert steps and all(s.get("ok", True) for s in steps), steps
    assert not [r for r in ran if isinstance(r, tuple)], f"{pid}: a refresh installed packages"
    logged = [r for r in ran if isinstance(r, str)]
    assert not [l for l in logged if re.search(r"systemctl (start|stop|restart|enable|disable)\b", l)], logged
    assert not [l for l in logged if "curl" in l or "apt-get" in l], logged


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    yield conn
    conn.close()


def test_plugins_an_older_version_installed_are_stale(ledger):
    db.record_installed(ledger, "adsb", "2.40.0")
    db.record_installed(ledger, "aprs", __version__)
    db.record_installed(ledger, "bluetooth", "2.40.0")        # no root files of its own: nothing to refresh
    db.record_installed(ledger, "base", "2.40.0")
    assert features.stale(ledger) == ["adsb"]


def test_a_stale_plugin_is_queued_once_and_recorded_when_done(ledger, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    db.record_installed(ledger, "adsb", "2.40.0")
    first = api_setup.refresh_stale(ledger)
    assert len(first) == 1 and api_setup.refresh_stale(ledger) == []      # already queued
    job = jobs.pending("refresh_feature")[0]
    assert job["payload"]["feature"] == "adsb" and job["payload"]["user"]
    features.record_result(ledger, "refresh_feature", job["payload"], {"ok": True})
    assert db.installed_components(ledger)["adsb"] == __version__ and features.stale(ledger) == []


def test_off_linux_nothing_is_queued(ledger, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    db.record_installed(ledger, "adsb", "2.40.0")
    assert api_setup.refresh_stale(ledger) == []


def test_the_worker_runs_refresh_jobs_and_privileges_allow_them():
    from oasis.cli import worker
    assert "refresh_feature" in worker.handlers()
    assert "refresh_feature" in json.loads((features.paths.config("core", "privileges.json")).read_text())["worker_jobs"]
