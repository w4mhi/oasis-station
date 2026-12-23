"""Feature updates (specs/2026-11-15-feature-updates-spec.md): the ledger's record of
what an install downloaded, what is outdated, the update job and Setup's routes."""
import json
import subprocess
import sys

import pytest

from oasis.common import db, features, jobs, updates

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    conn.close()
    return tmp_path


def test_a_ledger_from_before_reads_as_not_recorded(tmp_path, monkeypatch):
    with monkeypatch.context() as before:                       # a station as 2.340.4 left it
        before.setattr(db, "SCHEMA_VERSION", 13)
        conn = db.connect(tmp_path / "state.db")
        conn.execute("INSERT INTO installed (host_id, component, version, installed_at) VALUES (?, 'winlink', '2.340.4', 'then')",
                     (db.host_id(),))
        conn.close()
    conn = db.connect(tmp_path / "state.db")
    assert db.schema_version(conn) == db.SCHEMA_VERSION >= 14
    assert db.installed_downloads(conn) == {"winlink": None}
    conn.close()


def test_a_record_without_downloads_keeps_what_is_recorded(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    db.record_installed(conn, "winlink", "2.341.0", downloads={"pat": "1.0.0"})
    db.record_installed(conn, "winlink", "2.341.1")                      # a refresh
    assert db.installed_downloads(conn)["winlink"] == {"pat": "1.0.0"}
    assert db.installed_components(conn)["winlink"] == "2.341.1"
    db.record_installed(conn, "gps", "2.341.1", downloads={})
    assert db.installed_downloads(conn)["gps"] == {}
    conn.close()


def test_an_install_says_what_it_downloaded_a_dataset_pass_does_not():
    m = features.manifest("winlink")
    assert set(features.pinned(m)) == {"pat", "pat-web", "pat-forms"}
    steps = features.with_downloads([{"name": "x", "ok": True}], m, {"feature": "winlink"})
    assert steps[-1] == {"name": "downloads", "ok": True, "downloads": features.pinned(m)}
    assert features.with_downloads([], m, {"feature": "winlink", "refresh": True}) == []
    assert features.with_downloads([], m, {"feature": "winlink", "dry_run": True}) == []


def test_only_a_job_that_succeeded_writes_the_record(station):
    conn = db.connect()
    said = {"name": "downloads", "ok": True, "downloads": {"pat": "1.0.0"}}
    features.record_result(conn, "install_feature", {"feature": "winlink"}, {"ok": True, "steps": [said]})
    assert db.installed_downloads(conn)["winlink"] == {"pat": "1.0.0"}
    newer = {"name": "downloads", "ok": True, "downloads": {"pat": "1.0.1"}}
    features.record_result(conn, "install_feature", {"feature": "winlink"}, {"ok": False, "steps": [newer]})
    features.record_result(conn, "refresh_feature", {"feature": "winlink"}, {"ok": True, "steps": []})
    assert db.installed_downloads(conn)["winlink"] == {"pat": "1.0.0"}
    conn.close()


POLICY = """direwolf:
  Installed: 1.7+dfsg-2+deb13u1
  Candidate: 1.7+dfsg-2+deb13u2
  Version table:
     1.8.1+dfsg1-1~bpo13+1 100
        100 http://deb.debian.org/debian trixie-backports/main arm64 Packages
 *** 1.7+dfsg-2+deb13u1 500
        500 http://deb.debian.org/debian trixie/main arm64 Packages
        100 /var/lib/dpkg/status
gpsd:
  Installed: 3.25-5+deb13u2
  Candidate: 3.25-5+deb13u2
satdump:
  Installed: (none)
  Candidate: 1.2.2
"""


def test_not_recorded_is_offered_and_the_manifests_pins_are_not(station):
    conn = db.connect()
    db.record_installed(conn, "winlink", "2.340.4")
    assert {(r["feature"], r["kind"], r["name"], r["from"]) for r in updates.pins(conn)} == {
        ("winlink", "download", "pat", None), ("winlink", "download", "pat-web", None),
        ("winlink", "download", "pat-forms", None)}
    db.record_installed(conn, "winlink", "2.341.0", downloads=features.pinned(features.manifest("winlink")))
    assert updates.pins(conn) == []
    conn.close()


def test_another_pin_and_a_download_added_since_are_rows(station):
    conn = db.connect()
    now = features.pinned(features.manifest("winlink"))
    db.record_installed(conn, "winlink", "2.341.0", downloads={"pat": "0.19.2", "pat-web": now["pat-web"]})
    assert [(r["name"], r["from"], r["to"]) for r in updates.pins(conn)] == [
        ("pat", "0.19.2", now["pat"]), ("pat-forms", None, now["pat-forms"])]
    conn.close()


def test_a_feature_with_no_download_is_never_a_pin_row_and_an_option_is_its_own(station):
    conn = db.connect()
    for fid in ("gps", "radio", "receiver.dmr"):
        db.record_installed(conn, fid, "2.340.4")
    assert {r["feature"] for r in updates.pins(conn)} == {"receiver.dmr"}
    conn.close()


def test_apts_answer_is_read_as_installed_and_candidate():
    assert updates.parse_policy(POLICY) == {
        "direwolf": ("1.7+dfsg-2+deb13u1", "1.7+dfsg-2+deb13u2"), "gpsd": ("3.25-5+deb13u2", "3.25-5+deb13u2"),
        "satdump": (None, "1.2.2")}


def test_a_newer_candidate_is_a_row_under_every_feature_that_declares_the_package():
    asked = []

    def policy(names):
        asked.append(set(names))
        return updates.parse_policy(POLICY)

    rows = updates.packages({"ax25", "bench", "gps"}, policy)
    assert {"direwolf", "gpsd", "chrony"} <= asked[0]
    assert [(r["feature"], r["name"], r["from"], r["to"]) for r in rows] == [
        ("ax25", "direwolf", "1.7+dfsg-2+deb13u1", "1.7+dfsg-2+deb13u2"),
        ("bench", "direwolf", "1.7+dfsg-2+deb13u1", "1.7+dfsg-2+deb13u2")]
    assert updates.together("ax25", rows) == ["bench"] and updates.together("gps", rows) == []
    assert set(updates.by_feature(rows)) == {"ax25", "bench"}


def test_no_apt_is_no_package_row(monkeypatch):
    def gone(*a, **k):
        raise FileNotFoundError("apt-cache")
    monkeypatch.setattr(updates.subprocess, "run", gone)
    assert updates.packages({"ax25"}) == []


def _fake_install(monkeypatch):
    monkeypatch.setattr(features, "entry", lambda ref: lambda ctx: ctx.step("installed"))


def test_an_update_upgrades_the_features_own_packages_never_the_payloads(station, monkeypatch):
    _fake_install(monkeypatch)
    log = []
    steps = features.install_job({"feature": "ax25", "dry_run": True, "user": "op", "update": True,
                                  "packages": ["bash"]}, log.append)
    line = next(l for l in log if "--only-upgrade" in l)
    assert line.endswith("ax25-tools socat direwolf nftables") and "bash" not in line
    assert "--force-confold" in line and "--no-remove" in line
    assert "Dir::Etc::SourceList" not in line                 # the system's sources, never the bundle
    assert all(s.get("ok", True) for s in steps)


def test_an_install_without_update_upgrades_nothing(station, monkeypatch):
    _fake_install(monkeypatch)
    log = []
    features.install_job({"feature": "ax25", "dry_run": True, "user": "op"}, log.append)
    assert not [l for l in log if "--only-upgrade" in l]


def test_debians_reboot_flag_appearing_is_a_reboot_step(tmp_path, monkeypatch):
    flag = tmp_path / "reboot-required"
    ctx = features.Context(lambda line: None, {})
    monkeypatch.setattr(ctx, "run", lambda *argv, **k: (flag.touch() if "install" in argv else None,
                                                        subprocess.CompletedProcess(argv, 0, "", ""))[1])
    ctx.apt_upgrade(("direwolf",), flag=str(flag))
    assert ctx.steps[-1].get("reboot") is True
    ctx.apt_upgrade(("direwolf",), flag=str(flag))            # there before this job: not its doing
    assert "reboot" not in ctx.steps[-1]


def test_the_check_refreshes_apts_lists_and_installs_nothing(station):
    from oasis.cli import worker
    from oasis.common import privileges
    privileges.check_job("check_updates")
    assert worker.handlers()["check_updates"] is features.check_updates_job
    log = []
    steps = features.check_updates_job({"user": "op", "dry_run": True}, log.append)
    assert [l for l in log if l.startswith("$ ")] == ["$ apt-get update"]
    assert steps and all(s.get("ok", True) for s in steps)


@pytest.mark.parametrize("fid", sorted(f for f, m in features.nodes().items() if m.get("downloads") or m.get("apt")))
def test_every_feature_with_something_to_update_replays_its_install_dry(fid, station, monkeypatch):
    monkeypatch.setattr(features.Context, "_dpkg_arch", lambda self: "arm64")    # a dev machine has no dpkg
    monkeypatch.setattr(features, "_os_release", lambda path, sources="": {"id": "debian", "suite": "trixie"})
    steps = features.install_job({"feature": fid, "dry_run": True, "user": "oasis", "update": True}, lambda line: None)
    assert steps and all(s.get("ok", True) for s in steps), steps


def _app(monkeypatch, package_rows=()):
    from oasis.server import api_setup
    from oasis.server.app import create_app
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(updates, "packages", lambda installed: list(package_rows))
    monkeypatch.setitem(api_setup._updates, "at", None)
    return create_app().test_client()


def _row(c, fid):
    rows = c.get("/api/setup/features").get_json()["features"]
    return next(r for r in rows + [o for r in rows for o in r.get("options", [])] if r["id"] == fid)


def test_setup_says_what_an_update_would_change_and_update_queues_its_install(station, monkeypatch):
    conn = db.connect()
    db.record_installed(conn, "winlink", "2.340.4")
    conn.close()
    c = _app(monkeypatch)
    assert {(u["kind"], u["name"], u["from"]) for u in _row(c, "winlink")["updates"]} == {
        ("download", "pat", None), ("download", "pat-web", None), ("download", "pat-forms", None)}
    assert c.get("/api/updates").get_json()["count"] >= 1
    out = c.post("/api/setup/update", json={"features": ["winlink"]}, headers=H).get_json()
    assert [(j["feature"], j["action"]) for j in out["jobs"]] == [("winlink", "update")]
    job = next(j for j in jobs.pending("install_feature") if j["payload"].get("update"))
    assert job["payload"]["feature"] == "winlink" and "packages" not in job["payload"]
    done = {"name": "downloads", "ok": True, "downloads": features.pinned(features.manifest("winlink"))}
    jobs.run_pending({"install_feature": lambda p, log: [done] if p.get("update") else [], "refresh_feature": lambda p, log: []})
    assert _row(c, "winlink")["updates"] == []


def test_a_shared_package_takes_every_feature_that_declares_it(station, monkeypatch):
    conn = db.connect()
    for fid in ("ax25", "bench"):
        db.record_installed(conn, fid, "2.341.0", downloads={})
    conn.close()
    shared = [{"feature": f, "kind": "package", "name": "direwolf", "from": "1.7-2", "to": "1.7-3"} for f in ("ax25", "bench")]
    c = _app(monkeypatch, shared)
    assert _row(c, "ax25")["update_with"] == [_row(c, "bench")["title"]]
    out = c.post("/api/setup/update", json={"features": ["ax25"]}, headers=H).get_json()
    assert sorted(j["feature"] for j in out["jobs"]) == ["ax25", "bench"]


def test_a_row_says_whether_its_update_stops_anything_and_names_what_else_it_interrupts(station, monkeypatch):
    conn = db.connect()
    for fid in ("ax25", "winlink", "rmsgw", "gps"):
        db.record_installed(conn, fid, "2.341.0", downloads={})
    conn.close()
    c = _app(monkeypatch)
    ax25, gps = _row(c, "ax25"), _row(c, "gps")
    assert ax25["update_stops_own"] and sorted(ax25["update_interrupts"]) == sorted(
        [_row(c, "rmsgw")["title"], _row(c, "winlink")["title"]])
    assert gps["update_stops_own"] and gps["update_interrupts"] == []
    assert _row(c, "us")["update_stops_own"] is False and _row(c, "aprs")["update_interrupts"] == []


def test_update_refuses_what_it_cannot_do(station, monkeypatch):
    c = _app(monkeypatch)
    assert c.post("/api/setup/update", json={}, headers=H).status_code == 400
    assert c.post("/api/setup/update", json={"features": ["gps"]}, headers=H).status_code == 409
    assert c.post("/api/setup/update", json={"all": True}, headers=H).status_code == 409


def _check(state, **kw):
    queued = []
    args = dict(now=1_000_000.0, is_online=True, is_metered=False, state=state, installed={"ax25"},
                submit=lambda kind, payload: queued.append(kind) or "job-1", job_status=lambda jid: None,
                pending=lambda kind=None: [], user="op", log=lambda line: None)
    args.update(kw)
    return updates.run_check(**args), queued


def test_the_check_is_queued_once_a_day_online_and_unmetered(station):
    assert _check({}) == (True, ["check_updates"])
    assert _check({}, is_online=False)[1] == [] and _check({}, is_online=None)[1] == []
    assert _check({}, is_metered=True)[1] == [] and _check({}, is_metered=None)[1] == []
    assert _check({}, installed={"kiosk"})[1] == []                       # nothing installed declares a package
    assert _check({"check": {"last_success": 1_000_000.0 - 3600}})[1] == []
    assert _check({"check": {"last_success": 1_000_000.0 - 90000}})[1] == ["check_updates"]
    assert _check({}, pending=lambda kind=None: [{"type": "check_updates"}])[1] == []


def test_a_check_that_failed_waits_as_a_dataset_does(station):
    state = {"check": {"job": "job-0", "last_attempt": 1_000_000.0 - 60}}
    failed = lambda jid: {"state": "done", "result": {"ok": False, "error": "no route"}}
    assert _check(state, job_status=failed)[1] == []                      # 30 minutes first
    assert state["check"]["failures"] == 1 and "job" not in state["check"]
    assert _check(state, now=1_000_000.0 + 1900, job_status=failed)[1] == ["check_updates"]


def _result(job_id, job_type, feature, ok=True):
    q = jobs.queue_dir()
    q.mkdir(parents=True, exist_ok=True)
    (q / f"{job_id}{jobs.RESULT_SUFFIX}").write_text(json.dumps(
        {"ok": ok, "steps": [], "job": {"type": job_type, "payload": {"feature": feature, "user": "op"}}}))


def test_a_failed_job_does_not_make_an_installed_feature_read_as_not_installed(station):
    conn = db.connect()
    db.record_installed(conn, "radio", "2.341.0", downloads={})
    conn.close()
    assert features._installed_or_just_done("radio") is True               # no result: the ledger
    _result("20261115-000001-a", "install_feature", "radio", ok=False)
    assert features._installed_or_just_done("radio") is True               # a failure decides nothing
    _result("20261115-000002-b", "install_feature", "radio", ok=True)
    _result("20261115-000003-c", "remove_feature", "radio", ok=True)
    assert features._installed_or_just_done("radio") is False              # the newest good one decides


def test_a_package_upgrade_that_fails_does_not_stop_the_pins():
    ctx = features.Context(lambda line: None, {})

    def run(*argv, **k):
        if "install" in argv:
            return subprocess.CompletedProcess(argv, 100, "", "E: Unable to locate package\nE: Failed to fetch x")
        return subprocess.CompletedProcess(argv, 0, "", "")
    ctx.run = run
    ctx.apt_upgrade(("direwolf",), flag="/nonexistent/flag")
    last = ctx.steps[-1]
    assert last["ok"] and "not upgraded" in last["name"] and "Failed to fetch x" in last["name"]
    assert "reboot" not in last


def test_an_update_install_job_reaches_the_ledger_end_to_end(station, monkeypatch):
    from oasis.common import graph
    conn = db.connect()
    for need in graph.needs("winlink"):
        for p in graph.providers(need)[:1]:
            db.record_installed(conn, p, "2.341.0", downloads={})
    db.record_installed(conn, "winlink", "2.340.4")                      # recorded before downloads were
    assert updates.pins(conn)
    monkeypatch.setattr(features, "entry", lambda ref: lambda ctx: ctx.step("installed"))
    monkeypatch.setattr(features, "regenerate_sudoers", lambda ctx, user: None)
    jobs.submit("install_feature", {"feature": "winlink", "user": "op", "update": True})
    jobs.run_pending({"install_feature": features.install_job})
    features.record_finished(conn)
    assert updates.pins(conn) == []
    assert db.installed_downloads(conn)["winlink"] == features.pinned(features.manifest("winlink"))
    conn.close()


def _pkg(*fids):
    return [{"feature": f, "kind": "package", "name": f"pkg-{f}", "from": "1", "to": "2"} for f in fids]


def test_update_all_queues_the_plugins_first_and_their_options_after(station, monkeypatch):
    c = _app(monkeypatch, _pkg("aprs.feed", "winlink", "gps"))
    out = c.post("/api/setup/update", json={"all": True}, headers=H).get_json()
    assert [j["feature"] for j in out["jobs"]] == ["gps", "winlink", "aprs.feed"]
    assert all(j["payload"].get("update") for j in jobs.pending("install_feature"))


def test_update_skips_a_feature_any_pending_job_names(station, monkeypatch):
    jobs.submit("remove_feature", {"feature": "gps", "user": "op"})
    c = _app(monkeypatch, _pkg("gps", "winlink"))
    out = c.post("/api/setup/update", json={"all": True}, headers=H).get_json()
    assert [j["feature"] for j in out["jobs"]] == ["winlink"]
    assert c.post("/api/setup/update", json={"features": ["gps"]}, headers=H).status_code == 409


def test_update_rows_survive_another_thread_resetting_the_clock(station, monkeypatch):
    from oasis.server import api_setup

    class Once(dict):                       # reads None the second time: another request reset it
        n = 0

        def __getitem__(self, k):
            if k == "at":
                Once.n += 1
                return 1.0 if Once.n == 1 else None
            return super().__getitem__(k)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(api_setup, "_updates", Once(at=1.0, packages=[]))
    monkeypatch.setattr(api_setup.time, "monotonic", lambda: 2.0)
    conn = db.connect()
    assert api_setup.update_rows(conn) == []
    conn.close()


def test_no_check_is_queued_while_the_root_copy_is_not_this_version(station):
    assert _check({}, sync_needed=lambda: True) == (False, [])
    assert _check({}, sync_needed=lambda: False)[1] == ["check_updates"]


def test_the_record_is_written_only_when_it_changed(station):
    path = updates.check_path()
    state = {"check": {"last_success": 1_000_000.0 - 3600}}
    _check(state)                                       # nothing due, nothing changed
    assert not path.exists()
    _check({})                                          # a check queued: the record changes
    first = path.stat().st_mtime_ns
    doc = json.loads(path.read_text())
    _check(doc, now=1_000_000.0 + 5, job_status=lambda jid: {"state": "queued"})
    assert path.stat().st_mtime_ns == first


def test_a_failing_check_does_not_stop_the_data_pass(monkeypatch, capsys):
    from oasis.cli import refresh
    called = []
    monkeypatch.setattr(refresh.datasets, "online", lambda: True)
    monkeypatch.setattr(refresh.datasets, "metered", lambda: False)
    monkeypatch.setattr(refresh.datasets, "run_pass", lambda **k: [{"ok": True}, {"ok": False}])
    monkeypatch.setattr(refresh.updates, "run_check", lambda **k: 1 / 0)
    monkeypatch.setattr(refresh.client, "call", lambda *a, **k: called.append(a[0]))
    assert refresh.main() == 1                          # the datasets' status
    assert called == ["data.changed"]
    assert "the check for updates failed" in capsys.readouterr().out


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


def _worker_update(monkeypatch, answers, payload=None, release=({"down": False},), install=None, log=print):
    """The worker's install_feature with oasis-state faked: answers to the hold, one per
    call, the last repeated (an exception is raised); release: the same for on false.
    Returns (steps, calls, whether install_job ran); steps is the exception if it raised."""
    from oasis.cli import worker
    calls, ran, answers, release = [], [], list(answers), list(release)

    def install_job(p, log):
        ran.append(p)
        if install:
            raise install
        return [{"name": "install", "ok": True}]
    monkeypatch.setattr(features, "install_job", install_job)

    def call(name, args, source):
        calls.append((name, dict(args), source))
        queue = answers if args.get("on") else release
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer
    clock = _Clock()
    try:
        steps = worker.install_feature(payload or {"feature": "adsb", "update": True}, log, call=call,
                                       sleep=clock.sleep, clock=clock)
    except Exception as exc:                                        # noqa: BLE001 - what the job runner sees
        steps = exc
    return steps, calls, bool(ran)


RELEASE = ("plugins.update", {"feature": "adsb", "on": False}, "oasis-worker")


def test_an_update_job_has_the_reconciler_stop_its_services_first(station, monkeypatch):
    from oasis.cli import worker
    assert worker.handlers()["install_feature"] is worker.install_feature
    steps, calls, ran = _worker_update(monkeypatch, [{"down": False}, {"down": True}])
    assert steps[0] == {"name": "its services are stopped", "ok": True} and ran
    assert steps[1:] == [{"name": "install", "ok": True}]
    assert calls == [("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")] * 2 + [RELEASE]


def test_the_worker_releases_its_hold_after_an_install_that_raises(station, monkeypatch):
    steps, calls, ran = _worker_update(monkeypatch, [{"down": True}], install=RuntimeError("apt failed"))
    assert isinstance(steps, RuntimeError) and ran and calls[-1] == RELEASE


def test_a_release_that_fails_three_times_does_not_fail_the_job(station, monkeypatch):
    from oasis.state import client
    steps, calls, ran = _worker_update(monkeypatch, [{"down": True}], release=[client.StateUnavailable("gone")])
    assert ran and steps[-1] == {"name": "install", "ok": True}
    assert calls.count(RELEASE) == 3


def test_a_release_that_raises_anything_does_not_hide_the_install(station, monkeypatch):
    steps, calls, ran = _worker_update(monkeypatch, [{"down": True}], release=[ValueError("malformed reply")])
    assert ran and steps[0]["ok"] and steps[-1] == {"name": "install", "ok": True}
    assert calls.count(RELEASE) == 3


def test_a_release_that_never_succeeds_says_the_hold_stands_and_does_not_fail_the_job(station, monkeypatch):
    from oasis.state import client
    lines = []
    steps, _, ran = _worker_update(monkeypatch, [{"down": True}], release=[client.StateUnavailable("gone")],
                                   log=lines.append)
    assert ran and steps[-1] == {"name": "install", "ok": True}
    assert lines[-1] == "FAIL its hold could not be released: its services start again when the hold lapses"
    assert not any("may start again" in l for l in lines)


def test_a_log_that_raises_while_releasing_does_not_mask_the_install(station, monkeypatch):
    def log(line):
        if "start again" in line:
            raise OSError("log gone")
    steps, calls, ran = _worker_update(monkeypatch, [{"down": True}], log=log)
    assert ran and steps[-1] == {"name": "install", "ok": True} and calls[-1] == RELEASE


def test_several_neighbours_wait_for_their_own_update(station, monkeypatch):
    from oasis.cli import worker
    lines = []
    worker._release("ax25", ["bench", "satellites.listen"], lines.append, lambda *a, **k: {}, lambda s: None)
    assert lines == ["OK   its services may start again; bench, satellites.listen wait for their own update"]


def test_an_update_goes_on_when_oasis_state_does_not_answer(station, monkeypatch):
    from oasis.state import client
    for gone in (client.StateUnavailable("down"), client.StateRefused("state.unknown_call")):
        steps, _, ran = _worker_update(monkeypatch, [gone])
        assert steps[0] == {"name": GONE[5:], "ok": True} and ran


def test_an_update_whose_services_never_stop_changes_nothing(station, monkeypatch):
    from oasis.cli import worker
    steps, calls, ran = _worker_update(monkeypatch, [{"down": False}])
    assert steps == [{"name": LATE, "ok": False, "error": LATE}] and not ran
    assert calls[-1] == RELEASE
    assert len(calls) == worker.HOLD_WAIT_S + 2                     # once a second, then the release


def test_an_install_or_a_dry_run_asks_for_no_hold(station, monkeypatch):
    for payload in ({"feature": "adsb"}, {"feature": "adsb", "update": True, "dry_run": True}):
        steps, calls, ran = _worker_update(monkeypatch, [AssertionError("no call")], payload)
        assert calls == [] and ran and steps == [{"name": "install", "ok": True}]


# -- a running service still using what the update replaced ---------------------

def _tree(tmp_path, units, maps):
    """A fake /proc and cgroup tree. units {unit: (cgroup or "", [pids])}; maps {pid: text}."""
    out = []
    for unit, (cg, pids) in units.items():
        out.append(f"Id={unit}\nControlGroup={cg}\n")
        if cg:
            d = tmp_path / "cgroup" / cg.lstrip("/")
            d.mkdir(parents=True)
            (d / "cgroup.procs").write_text("".join(f"{p}\n" for p in pids))
    for pid, text in maps.items():
        d = tmp_path / "proc" / str(pid)
        d.mkdir(parents=True)
        (d / "maps").write_text(text)
    answer = "\n".join(out)
    return lambda *argv, **k: subprocess.CompletedProcess(argv, 0, answer, "")


def _line(path, tail=" (deleted)"):
    return f"7f00-7f01 r-xp 00000000 fe:01 1234                     {path}{tail}\n"


def test_a_deleted_package_file_is_reported_under_its_unit(tmp_path):
    lib = "/usr/lib/aarch64-linux-gnu/libhamlib.so.4.2"
    run = _tree(tmp_path, {"a.service": ("/system.slice/a.service", [10, 11])},
                {10: _line(lib) + _line("/usr/lib/live.so", ""), 11: _line(lib) + _line("/opt/oasis-station/x")})
    got = features.stale_programs(["a.service"], run, tmp_path / "proc", tmp_path / "cgroup")
    assert got == {"a.service": ["/opt/oasis-station/x", lib]}


def test_only_what_packages_and_oasis_own_counts(tmp_path):
    bad = "".join(_line(p) for p in ("/memfd:x", "/tmp/y", "/dev/shm/z", "/run/r", "/var/v", "/home/h"))
    bad += "7f00-7f01 rw-s 00000000 00:01 5   /SYSV00000000 (deleted)\n7f00-7f01 rw-p 00000000 00:00 0\n"
    run = _tree(tmp_path, {"a.service": ("/a", [10])}, {10: bad})
    assert features.stale_programs(["a.service"], run, tmp_path / "proc", tmp_path / "cgroup") == {}
    ok = "".join(_line(p) for p in ("/lib/x.so", "/bin/b", "/sbin/s"))
    run = _tree(tmp_path / "2", {"a.service": ("/a", [10])}, {10: ok})
    got = features.stale_programs(["a.service"], run, tmp_path / "2" / "proc", tmp_path / "2" / "cgroup")
    assert got == {"a.service": ["/bin/b", "/lib/x.so", "/sbin/s"]}


def test_a_stopped_unit_a_vanished_pid_and_a_failing_systemctl_are_skipped(tmp_path):
    run = _tree(tmp_path, {"off.service": ("", []), "a.service": ("/a", [10, 99])}, {10: _line("/usr/bin/x")})
    got = features.stale_programs(["off.service", "a.service"], run, tmp_path / "proc", tmp_path / "cgroup")
    assert got == {"a.service": ["/usr/bin/x"]}
    def gone(*a, **k):
        raise OSError("no systemctl")
    assert features.stale_programs(["a.service"], gone, tmp_path / "proc", tmp_path / "cgroup") == {}
    bad = lambda *a, **k: subprocess.CompletedProcess(a, 1, "Id=a.service\nControlGroup=/a\n", "")
    assert features.stale_programs(["a.service"], bad, tmp_path / "proc", tmp_path / "cgroup") == {}


def test_the_watched_units_are_the_plugins_and_cores():
    w = features.watched_units()
    assert "pat.service" in w and "oasis-web.service" in w and "oasis-state.service" in w
    assert "oasis-safety.service" in w and "oasis-detect.service" in w and w == sorted(set(w))


def _stale_job(monkeypatch, before, after, payload):
    answers = iter([before, after])
    calls = []
    monkeypatch.setattr(features, "stale_programs", lambda units, run=None: calls.append(units) or next(answers))
    monkeypatch.setattr(features, "entry", lambda ref: lambda ctx: ctx.step("installed"))
    monkeypatch.setattr(features, "regenerate_sudoers", lambda ctx, user: None)
    return features._job("install", {"feature": "winlink", "user": "op", **payload}, lambda line: None), calls


def test_an_update_that_leaves_a_service_on_a_replaced_program_says_reboot(station, monkeypatch):
    rig = {"oasis-rigctld@0.service": ["/usr/bin/rigctld"]}
    steps, calls = _stale_job(monkeypatch, {}, rig, {"update": True})
    reboot = [s for s in steps if s.get("reboot")]
    assert len(reboot) == 1 and "oasis-rigctld@0.service" in reboot[0]["name"] and len(calls) == 2
    conn = db.connect()
    from oasis.common import graph
    for need in graph.needs("winlink"):
        for p in graph.providers(need)[:1]:
            db.record_installed(conn, p, "2.341.0", downloads={})
    got = []
    jobs.submit("install_feature", {"feature": "winlink", "user": "op", "update": True})
    answers = iter([{}, rig])
    monkeypatch.setattr(features, "stale_programs", lambda units, run: next(answers))
    jobs.run_pending({"install_feature": features.install_job})
    features.record_finished(conn, on_reboot=got.append)
    conn.close()
    assert got == ["winlink"]


def test_what_was_stale_before_the_job_is_not_the_jobs(station, monkeypatch):
    old = {"oasis-web.service": ["/usr/lib/x.so"]}
    steps, _ = _stale_job(monkeypatch, old, old, {"update": True})
    assert not any(s.get("reboot") for s in steps)
    steps, _ = _stale_job(monkeypatch, old, {**old, "oasis-web.service": ["/usr/lib/x.so", "/usr/lib/y.so"]},
                          {"update": True})
    assert any(s.get("reboot") for s in steps)


def test_the_units_named_are_sorted_and_capped_at_six(station, monkeypatch):
    after = {f"u{i}.service": ["/usr/x"] for i in range(9)}
    steps, _ = _stale_job(monkeypatch, {}, after, {"update": True})
    name = next(s["name"] for s in steps if s.get("reboot"))
    assert "u0.service, u1.service, u2.service, u3.service, u4.service, u5.service and 3 more" in name


def test_a_dry_run_and_a_plain_install_never_look(station, monkeypatch):
    for payload in ({"update": True, "dry_run": True}, {}):
        steps, calls = _stale_job(monkeypatch, {}, {}, payload)
        assert calls == []


def test_an_unknown_unit_a_path_with_spaces_and_a_nonzero_exit(tmp_path):
    lib = "/usr/lib/my lib/x y.so"
    text = "Id=ghost.service\nControlGroup=\n\nId=a.service\nControlGroup=/a\n\nId=b.service\nControlGroup=\n"
    run = _tree(tmp_path, {"a.service": ("/a", [10])}, {10: _line(lib)})
    ans = lambda *argv, **k: subprocess.CompletedProcess(argv, 0, text, "")
    got = features.stale_programs(["ghost.service", "a.service", "b.service"], ans, tmp_path / "proc", tmp_path / "cgroup")
    assert got == {"a.service": [lib]}
    bad = lambda *a, **k: subprocess.CompletedProcess(a, 3, text, "")
    assert features.stale_programs(["a.service"], bad, tmp_path / "proc", tmp_path / "cgroup") == {}


def test_the_check_puts_nothing_but_its_step_in_the_jobs_log(station, monkeypatch):
    seen = []
    def quiet(*argv, **k):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "Id=a.service\nControlGroup=\n", "")
    monkeypatch.setattr(features, "_quiet_run", quiet)
    monkeypatch.setattr(features, "entry", lambda ref: lambda ctx: ctx.step("installed"))
    monkeypatch.setattr(features, "regenerate_sudoers", lambda ctx, user: None)
    monkeypatch.setattr(features.Context, "apt_upgrade", lambda self, p: None)
    log = []
    features._job("install", {"feature": "winlink", "user": "op", "update": True}, log.append)
    assert len(seen) == 2 and not any("systemctl" in l for l in log)


def test_a_check_that_breaks_never_fails_the_update(station, monkeypatch):
    def boom():
        raise RuntimeError("broken manifest")
    with monkeypatch.context() as m:
        m.setattr(features, "watched_units", boom)
        m.setattr(features, "entry", lambda ref: lambda ctx: ctx.step("installed"))
        m.setattr(features, "regenerate_sudoers", lambda ctx, user: None)
        m.setattr(features.Context, "apt_upgrade", lambda self, p: None)
        steps = features._job("install", {"feature": "winlink", "user": "op", "update": True}, lambda l: None)
        assert all(s["ok"] for s in steps) and not any(s.get("reboot") for s in steps)
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("systemctl", 30)
    assert features._stale_now(slow) == {}


# -- the hold in the job's log (2.351.3) ------------------------------------------

ASKED = "stopping its services for the update"
DOWN = "OK   its services are stopped"
GONE = "OK   oasis-state does not answer: its services were NOT stopped; installing as an install would"
LATE = "its services did not stop in 90 s: nothing was changed"
FREE = "OK   its services may start again"


def _logged(monkeypatch, answers, **kw):
    lines = []
    steps, calls, ran = _worker_update(monkeypatch, answers, log=lines.append, **kw)
    return steps, calls, ran, lines


def test_the_jobs_log_says_the_services_stopped_and_may_start_again(station, monkeypatch):
    steps, _, ran, lines = _logged(monkeypatch, [{"down": False}, {"down": True}])
    assert ran and lines == [ASKED, DOWN, FREE]
    assert steps[0] == {"name": "its services are stopped", "ok": True}


def test_the_jobs_log_says_oasis_state_did_not_answer(station, monkeypatch):
    from oasis.state import client
    steps, _, ran, lines = _logged(monkeypatch, [client.StateUnavailable("down")])
    assert ran and lines == [ASKED, GONE]                                    # nothing stopped: nothing to start


def test_the_jobs_log_says_the_services_did_not_stop_and_the_step_has_its_error(station, monkeypatch):
    steps, calls, ran, lines = _logged(monkeypatch, [{"down": False}])
    assert not ran and lines == [ASKED, f"FAIL {LATE}", FREE]
    assert steps == [{"name": LATE, "ok": False, "error": LATE}]


def test_a_malformed_reply_during_the_hold_releases_and_goes_on(station, monkeypatch):
    steps, calls, ran, lines = _logged(monkeypatch, [AttributeError("'list' object has no attribute 'get'")])
    assert ran and lines[1] == GONE and steps[-1] == {"name": "install", "ok": True}
    assert calls[-1] == RELEASE


# -- features that share a package are held together (2.351.3) ----------------

def _held_with(monkeypatch, pending, feature="ax25", down_after=2, install=None, fail_on=None):
    """This job's update of feature with jobs pending ({"feature", "update"?} payloads);
    each feature reads down after down_after asks; the fail_on-th hold call raises.
    Returns (calls as (feature, "on" | "off" | "busy"), lines, steps or the exception)."""
    from oasis.cli import worker
    from oasis.state import client
    jobs.submit("install_feature", {"feature": feature, "user": "op", "update": True})   # this job, still queued
    for p in pending:
        jobs.submit("install_feature", {"user": "op", **p})

    def install_job(p, log):
        if install:
            raise install
        return [{"name": "install", "ok": True}]
    monkeypatch.setattr(features, "install_job", install_job)
    calls, asked, lines = [], {}, []

    def call(name, args, source):
        word = "busy" if name == "plugins.busy" else "on" if args["on"] else "off"
        calls.append((args["feature"], word))
        if word != "on":
            return {"down": False}
        if fail_on and sum(1 for c in calls if c[1] == "on") == fail_on:
            raise client.StateUnavailable("gone")
        asked[args["feature"]] = asked.get(args["feature"], 0) + 1
        return {"down": asked[args["feature"]] >= down_after}
    clock = _Clock()
    try:
        steps = worker.install_feature({"feature": feature, "update": True}, lines.append, call=call,
                                       sleep=clock.sleep, clock=clock)
    except Exception as exc:                                        # noqa: BLE001 - what the job runner sees
        steps = exc
    return calls, lines, steps


def _freed(calls):
    return [c for c in calls if c[1] != "on"]


NEIGHBOUR = [("bench", "busy"), ("bench", "off")]
BENCH = [{"feature": "bench", "update": True}]


def test_an_update_holds_the_pending_updates_that_share_a_package_and_hands_them_back_to_their_jobs(station, monkeypatch):
    calls, lines, steps = _held_with(monkeypatch, BENCH)
    assert set(features.manifest("ax25")["apt"]) & set(features.manifest("bench")["apt"]) == {"direwolf"}
    assert calls.count(("bench", "on")) == 2                                    # waited for both
    assert _freed(calls) == [("ax25", "off"), *NEIGHBOUR]
    assert "also stopping bench: they share a package" in lines and steps[-1]["ok"]
    assert lines[-1] == "OK   its services may start again; bench waits for its own update"


def test_a_neighbour_is_handed_back_after_an_install_that_raises(station, monkeypatch):
    calls, _, steps = _held_with(monkeypatch, BENCH, install=RuntimeError("apt failed"))
    assert isinstance(steps, RuntimeError) and _freed(calls) == [("ax25", "off"), *NEIGHBOUR]


def test_a_shared_hold_that_times_out_releases_every_hold_it_set(station, monkeypatch):
    calls, lines, steps = _held_with(monkeypatch, BENCH, down_after=10 ** 6)
    assert not steps[-1]["ok"] and _freed(calls) == [("ax25", "off"), *NEIGHBOUR]


def test_the_fallback_releases_its_own_hold_and_the_neighbours_and_never_says_they_start_again(station, monkeypatch):
    calls, lines, steps = _held_with(monkeypatch, BENCH, down_after=3, fail_on=3)
    assert steps[-1] == {"name": "install", "ok": True}
    assert _freed(calls) == [("ax25", "off"), *NEIGHBOUR]                       # before the install, once
    assert lines[-1] == GONE and not any("may start again" in l for l in lines)


def test_a_pending_update_with_no_shared_package_a_plain_install_or_a_dry_run_is_not_held(station, monkeypatch):
    calls, lines, _ = _held_with(monkeypatch, [{"feature": "gps", "update": True}, {"feature": "bench"},
                                               {"feature": "bench", "update": True, "dry_run": True}])
    assert {f for f, _ in calls} == {"ax25"} and not any("also stopping" in l for l in lines)


def test_one_malformed_pending_job_does_not_hide_the_next(station, monkeypatch):
    from oasis.cli import worker
    jobs.submit("install_feature", {"user": "op", "feature": ["not", "an", "id"], "update": True})
    jobs.submit("install_feature", {"user": "op", "feature": "bench", "update": True})
    assert worker._sharing("ax25") == ["bench"]


def test_a_symlinked_job_file_is_not_listed(station, tmp_path):
    jobs.submit("install_feature", {"user": "op", "feature": "bench", "update": True})
    q = jobs.queue_dir()
    real = next(q.glob("*.job.json"))
    outside = tmp_path / "planted.json"
    outside.write_text(real.read_text())
    real.unlink()
    real.symlink_to(outside)
    assert jobs.pending("install_feature") == []


# -- what else an update stops (2.351.3), on the shipped catalogue ---------------

ALL = {"ax25", "cat", "winlink", "rmsgw", "aprs", "gps", "satellites", "bench"}


def test_ax25_ships_the_draws_dra_pi_and_bt_kiss_chains_and_interrupts_winlink_and_the_gateway_not_aprs():
    # hardware.json: draws-audio, dra-pi and bt-kiss carry "chain": {"plugin": "ax25"}; their ports route
    # aprs, winlink and winlink-gw, but only Winlink and the gateway declare "chain": true in their manifests
    # (services.py attaches a chain to those alone), so GrayWolf (aprs) keeps running.
    assert updates.interrupts("ax25", ALL) == ["rmsgw", "winlink"]


ALL_LISTEN = ALL | {"satellites.listen"}


def test_cat_interrupts_its_chains_services_and_what_needs_cat_on_a_digirig_or_an_ic_705():
    # hardware.json: digirig, digirig-lite and ic-705 carry "chain": {"plugin": "cat"} (Winlink, the
    # gateway); the digirig and ic-705 audio ports have "with": "cat" and route aprs and satellites,
    # and the satellites service is the satellites.listen option's (its manifest "services").
    assert updates.interrupts("cat", ALL_LISTEN) == ["aprs", "rmsgw", "satellites.listen", "winlink"]
    assert updates.interrupts("cat", ALL) == ["aprs", "rmsgw", "winlink"]       # listening not installed


def test_ax25_still_does_not_interrupt_aprs_no_ax25_port_has_a_with():
    assert "aprs" not in updates.interrupts("ax25", ALL_LISTEN)


def test_winlink_and_the_gateway_are_co_tenants_of_one_route_each_restarts_the_other():
    # hardware.json: ["winlink", "winlink-gw"] is one route on every chain kind's audio port.
    assert updates.interrupts("rmsgw", ALL) == ["winlink"]
    assert updates.interrupts("winlink", ALL) == ["rmsgw"]


def test_gps_and_aprs_interrupt_nothing_and_what_is_not_installed_is_never_named():
    assert updates.interrupts("gps", ALL) == [] and updates.interrupts("aprs", ALL) == []
    assert updates.interrupts("ax25", {"ax25", "winlink"}) == ["winlink"]
    assert updates.interrupts("winlink", {"winlink", "ax25"}) == []


def test_what_an_update_stops_of_its_own():
    assert all(updates.stops_own(f) for f in ("ax25", "cat", "winlink", "gps", "traffic", "receiver.dmr", "aprs.feed"))
    assert not any(updates.stops_own(f) for f in ("us", "draws", "radio", "satellites.lrpt"))


def test_one_update_runs_the_chain_shipping_features_first_so_none_waits_behind_another_features_job():
    # A handed-back chain shipper lets other features' services on its chain start (the job hold
    # counts only an item's own plugin); chain shippers first keeps that gap to seconds.
    from oasis.server.api_setup import update_order
    known = features.nodes()
    ships = {f for f, m in known.items() if m.get("chain_units")}
    for fid in ships:
        for other in set(known) - ships:
            assert update_order(fid) < update_order(other), (fid, other)
    assert sorted(ships, key=update_order) == sorted(ships)
    assert sorted(["satellites.listen", "bench", "cat", "ax25"], key=update_order) == [
        "ax25", "cat", "bench", "satellites.listen"]


def test_cat_and_ax25_both_declare_direwolf():
    assert updates.declared_packages({"ax25", "cat"})["direwolf"] == ["ax25", "cat"]


def test_ax25s_update_holds_cat_bench_and_listening_and_hands_each_back(station, monkeypatch):
    pending = [{"feature": f, "update": True} for f in ("cat", "bench", "satellites.listen")]
    calls, lines, steps = _held_with(monkeypatch, pending)
    assert steps[-1]["ok"] and "also stopping bench, cat, satellites.listen: they share a package" in lines
    assert _freed(calls) == [("ax25", "off"), *[(f, w) for f in ("bench", "cat", "satellites.listen")
                                                  for w in ("busy", "off")]]
