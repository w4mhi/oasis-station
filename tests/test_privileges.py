import json
import os
import shutil
from pathlib import Path

import pytest

from oasis.common import jobs, paths, privileges


def test_sudoers_grants_exactly_what_is_declared():
    # privileges.json's units, and every plugin's service and keep_running units.
    d = privileges.declared()
    text = privileges.sudoers_text("op")
    units = privileges.all_units()
    assert set(d["units"]) <= set(units) and "dump1090-fa.service" in units
    for unit in units:
        for action in d["unit_actions"]:
            assert f"/usr/bin/systemctl {action} {unit}" in text
    assert text.count("/usr/bin/systemctl ") == len(units) * len(d["unit_actions"]) + len(d["system_actions"])
    assert "oasis-web.service" not in text, "the server must not be able to stop itself"
    # Setup's REBOOT, and oasis-safety's poweroff when the battery runs out (2026-10-19): nothing else
    assert "Cmnd_Alias OASIS_SYSTEM = /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot\n" in text
    assert text.rstrip().endswith("op ALL=(root) NOPASSWD: OASIS_UNITS, OASIS_SYSTEM, OASIS_HELPERS")


def test_helpers_are_granted_from_a_root_owned_directory():
    d = privileges.declared()
    text = privileges.sudoers_text("op")
    for name in d["helpers"]:
        path = str(privileges.helper_path(name))
        assert path.startswith(d["helper_dir"] + "/")
        assert path in text
    assert "oasis-station" not in text and "/home/" not in text


def test_only_a_declared_system_action_has_a_command():
    assert privileges.system_command("reboot") == ["/usr/bin/systemctl", "reboot"]
    assert privileges.system_command("poweroff") == ["/usr/bin/systemctl", "poweroff"]
    with pytest.raises(privileges.NotAllowed):
        privileges.system_command("halt")


def test_undeclared_actions_are_refused():
    with pytest.raises(privileges.NotAllowed):
        privileges.check_unit_action("start", "ssh.service")
    with pytest.raises(privileges.NotAllowed):
        privileges.check_unit_action("mask", "oasis-webssh.service")
    with pytest.raises(privileges.NotAllowed):
        privileges.check_job("run_anything")
    with pytest.raises(privileges.NotAllowed):
        privileges.helper_path("rm")


@pytest.mark.skipif(shutil.which("visudo") is None, reason="visudo is not installed here")
def test_generated_sudoers_passes_visudo():
    assert privileges.validate(privileges.sudoers_text("op"))


# -- the job queue ------------------------------------------------------------

@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    return tmp_path


def test_undeclared_job_cannot_be_queued(data):
    with pytest.raises(privileges.NotAllowed):
        jobs.submit("run_anything", {})


def test_job_runs_and_leaves_a_result(data):
    job_id = jobs.submit("install_feature", {"feature": "x"})
    assert jobs.status(job_id)["state"] == "queued"

    def handler(payload, log):
        log(f"installing {payload['feature']}")
        return [{"name": "copy", "ok": True}]

    [result] = jobs.run_pending({"install_feature": handler})
    assert result["ok"]
    st = jobs.status(job_id)
    assert st["state"] == "done" and "installing x" in st["log"]
    assert not list(jobs.queue_dir().glob("*.job.json"))


def test_a_failing_step_is_reported_not_swallowed(data):
    job_id = jobs.submit("install_feature", {})
    jobs.run_pending({"install_feature": lambda p, log: [
        {"name": "a", "ok": True}, {"name": "b", "ok": False, "error": "nmcli missing"}]})
    result = jobs.status(job_id)["result"]
    assert result["ok"] is False and result["error"] == "nmcli missing"


def test_a_crashing_handler_still_leaves_a_result(data):
    job_id = jobs.submit("remove_feature", {})

    def boom(payload, log):
        raise RuntimeError("disk full")

    jobs.run_pending({"remove_feature": boom})
    result = jobs.status(job_id)["result"]
    assert result["ok"] is False and "disk full" in result["error"]
    assert "RuntimeError" in jobs.status(job_id)["log"]


def test_a_tampered_job_type_is_refused_by_the_worker(data):
    job_id = jobs.submit("install_feature", {})
    path = jobs.queue_dir() / f"{job_id}.job.json"
    job = json.loads(path.read_text())
    job["type"] = "run_anything"
    path.write_text(json.dumps(job))
    jobs.run_pending({"run_anything": lambda p, log: []})
    assert jobs.status(job_id)["result"]["ok"] is False


def test_status_rejects_path_tricks(data):
    assert jobs.status("../../etc/passwd") is None


def test_every_configure_helper_ignores_arguments_it_does_not_know():
    # The root-owned copy only changes when its plugin is installed: when the
    # reconciler adds an argument, an older copy must not refuse the call
    # (.46, 2026-10-02: adsb-configure refused --station and ADS-B retried).
    import re
    from oasis.common import features
    found = 0
    for pid, m in features.manifests().items():
        for spec in m.get("services", {}).values():
            if not spec.get("configure"):
                continue
            found += 1
            # Found by name among every plugin's helpers, as the reconciler does (Winlink runs ax25's).
            source = Path(str(paths.package_files())) / features.granted_helpers()[spec["configure"]]["source"]
            code = re.sub(r"(^|\s)#[^\n]*", r"\1", source.read_text())
            assert "parse_known_args(" in code and ".parse_args(" not in code, spec["configure"]
    assert found >= 3


def _finished(job_id, age_s, now):
    q = jobs.queue_dir()
    q.mkdir(parents=True, exist_ok=True)
    for name in (f"{job_id}{jobs.RESULT_SUFFIX}", f"{job_id}.log"):
        (q / name).write_text("{}")
        os.utime(q / name, (now - age_s, now - age_s))


def test_the_queue_keeps_a_week_of_recorded_jobs_and_every_unrecorded_one(data):
    # .31, 2026-10-11: some 400 results and logs in three days, never removed.
    now = 2_000_000_000.0
    week = jobs.KEEP_S
    _finished("20261001T000000000000-aaaa", week + 60, now)        # recorded, old: goes
    _finished("20261009T000000000000-bbbb", 60, now)               # recorded, recent: kept
    _finished("20261010T000000000000-cccc", week + 60, now)        # old but not recorded yet: kept
    (jobs.queue_dir() / jobs.RECORDED).write_text(json.dumps({"through": "20261009T000000000000-bbbb"}))
    assert jobs.prune(now) == 2
    left = sorted(p.name for p in jobs.queue_dir().iterdir())
    assert left == ["20261009T000000000000-bbbb.log", "20261009T000000000000-bbbb.result.json",
                    "20261010T000000000000-cccc.log", "20261010T000000000000-cccc.result.json", jobs.RECORDED]


def test_nothing_is_pruned_before_anything_was_recorded(data):
    now = 2_000_000_000.0
    _finished("20261001T000000000000-aaaa", jobs.KEEP_S * 2, now)
    assert jobs.prune(now) == 0
