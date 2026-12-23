"""The root worker runs a root-owned copy of the code (item 5, option 2,
specs/2026-10-21-root-copy-spec.md): never the operator's tree, never the
payload's user, never an unpinned bundle, never through a planted link."""
import json
import os
from pathlib import Path

import pytest

from oasis.cli import install as I
from oasis.cli import worker
from oasis.common import codecopy, features, jobs, units

REPO = Path(__file__).resolve().parents[1]


def tree(root, version, files=None):
    src = root / "src"
    (src / "oasis").mkdir(parents=True)
    (src / "oasis" / "version.json").write_text(json.dumps({"version": version}))
    for rel, text in (files or {}).items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    return src


def copy(base, version, files=None):
    src = tree(base / version, version, files)
    (base / "current").symlink_to(version)
    return src


@pytest.mark.copy_real
def test_sync_is_needed_until_the_copy_is_the_trees_version(tmp_path):
    t = tree(tmp_path / "op", "2.263.1")
    base = tmp_path / "opt"
    assert codecopy.sync_needed(t, base)                               # no copy at all
    copy(base, "2.263.0")
    assert codecopy.copy_version(base) == "2.263.0" and codecopy.sync_needed(t, base)
    (base / "current").unlink()
    copy(base, "2.263.1")
    assert not codecopy.sync_needed(t, base)


def test_the_worker_refuses_every_job_outside_the_copy_and_takes_the_recorded_user(tmp_path):
    t = tree(tmp_path / "op", "2.263.1")
    base = tmp_path / "opt"
    c = copy(base, "2.263.1")
    who = tmp_path / "operator"
    who.write_text("op\n")
    mine = c / "oasis" / "__init__.py"
    assert worker.refusal(package_file=str(t / "oasis" / "__init__.py"), tree_src=t, base=base,
                          operator_file=who) == worker.SYNC_NEEDED            # the operator's tree: never
    assert worker.refusal(package_file=str(mine), tree_src=t, base=base, operator_file=who) is None
    assert worker.refusal(package_file=str(mine), tree_src=t, base=base,
                          operator_file=tmp_path / "none") == worker.SYNC_NEEDED   # no recorded operator
    seen = []
    run = worker.guarded({"install_feature": lambda p, log: seen.append(p) or []}, None, "op")
    run["install_feature"]({"feature": "adsb", "user": "root"}, print)
    assert seen == [{"feature": "adsb", "user": "op"}]                 # the payload's user is never taken
    with pytest.raises(RuntimeError, match="sync_needed"):
        worker.guarded({"install_feature": lambda p, log: []}, worker.SYNC_NEEDED, "op")["install_feature"]({}, print)


def test_the_operator_file_takes_a_plain_name_only(tmp_path):
    f = tmp_path / "operator"
    for text, want in (("op\n", "op"), ("ham-01.x", "ham-01.x"), ("root; rm -rf /", None), ("", None)):
        f.write_text(text)
        assert codecopy.operator(f) == want


def test_the_worker_unit_runs_the_copy_on_the_system_python():
    text = units.installer_service("/opt/oasis-station/current/src", "/home/op/oasis-station", "/home/op/oasis-station/data")
    assert "WorkingDirectory=/opt/oasis-station/current/src" in text
    assert "ExecStart=/usr/bin/python3 -E -s -B -m oasis.cli.worker" in text
    assert "Environment=OASIS_INSTALL_ROOT=/home/op/oasis-station" in text and ".venv" not in text and "User=" not in text


def test_install_lays_the_copy_root_owned_and_records_the_operator():
    lines = []
    inst = I.Installer(REPO, REPO, dry_run=True, out=lines.append)
    inst.root_copy()
    inst.privilege_layer()
    text = "\n".join(lines)
    version = codecopy.version_of(REPO / "src")
    assert f"cp -R {REPO / 'src'} /opt/oasis-station/.{version}.new" in text
    assert "chown -R root:root" in text and "go-w" in text
    assert f"mv -T /opt/oasis-station/.current.new /opt/oasis-station/current" in text
    assert "would write /etc/oasis/operator" in text
    assert [n for n, _ in I.Installer.SYNC] == ["python", "code copy", "privileges", "Wi-Fi", "PIN"]
    assert [n for n, _ in I.Installer.STEPS].index("code copy") < [n for n, _ in I.Installer.STEPS].index("privileges")


def test_old_copies_go_but_the_current_and_the_one_before_stay(tmp_path):
    for v in ("2.9.0", "2.10.0", "2.11.0", "2.11.1"):
        (tmp_path / v).mkdir()
    (tmp_path / "current").symlink_to("2.10.0")                        # rolled back
    assert sorted(p.name for p in codecopy.stale(tmp_path)) == ["2.9.0"]


def test_the_bundle_is_used_only_as_install_pinned_it(tmp_path):
    repo = tmp_path / "bundle" / "apt" / "debian-trixie-arm64"
    repo.mkdir(parents=True)
    (repo / "Packages").write_text("Package: satdump\n")
    base = tmp_path / "opt"
    copy(base, "2.263.1")
    (base / "2.263.1" / codecopy.BUNDLE_PINS).write_text(json.dumps(codecopy.bundle_pins(repo.parent)))
    assert codecopy.pinned(repo, base)
    (repo / "Packages").write_text("Package: satdump\nPackage: evil\n")
    assert not codecopy.pinned(repo, base)


def test_apt_install_refuses_an_unpinned_bundle_in_the_worker(tmp_path, monkeypatch):
    repo = tmp_path / "debian-trixie-arm64"
    repo.mkdir()
    (repo / "Packages").write_text("x")
    monkeypatch.setattr(features, "bundled_apt_repo", lambda release, arch, root=None: repo)
    monkeypatch.setattr(features, "_from_copy", lambda: True)
    monkeypatch.setattr(codecopy, "pinned", lambda r, base=None: False)
    ctx = features.Context(lambda line: None, {})
    ctx.manifest = {"apt": ["x"]}
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
    ran = []
    monkeypatch.setattr(ctx, "run", lambda *a, **k: ran.append(a))
    with pytest.raises(RuntimeError, match="not the one install pinned"):
        ctx.apt_install(os_release=str(tmp_path / "none"))
    assert ran == []


@pytest.mark.copy_real
def test_diag_lists_every_file_the_copy_has_otherwise(tmp_path):
    t = tree(tmp_path / "op", "1", {"oasis/a.py": "a", "oasis/b.py": "b"})
    base = tmp_path / "opt"
    assert codecopy.compare(t, base) is None                           # no copy: one finding
    copy(base, "1", {"oasis/a.py": "a", "oasis/c.py": "c"})
    c = base / "current" / "src"                                       # named by the path the worker runs
    assert codecopy.compare(t, base) == [str(c / "oasis/b.py"), str(c / "oasis/c.py")]


def test_the_queue_never_writes_through_a_link(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    q = jobs.queue_dir()
    q.mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.write_text("keep")
    job_id = "20261021T000000-aaaa"
    (q / f"{job_id}.job.json").write_text(json.dumps({"id": job_id, "type": "install_feature", "payload": {}}))
    os.symlink(victim, q / f"{job_id}.log")
    result = jobs.run_one(q / f"{job_id}.job.json", {"install_feature": lambda p, log: (log("hello"), [])[1]})
    assert result["ok"] and victim.read_text() == "keep"
    assert not (q / f"{job_id}.result.json").is_symlink()


def test_setup_says_sync_needed_and_queues_nothing_meanwhile(tmp_path, monkeypatch):
    import sys

    from oasis.common import db
    from oasis.server.app import OASIS_REQUEST_HEADER, create_app
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(codecopy, "sync_needed", lambda *a, **k: True)
    c = create_app().test_client()
    assert c.get("/api/setup/features").get_json()["sync"] is True
    r = c.post("/api/setup/queue/run", json={"install": ["adsb"], "remove": []}, headers={OASIS_REQUEST_HEADER: "1"})
    assert r.status_code == 409 and r.get_json()["code"] == "setup.sync_needed" and jobs.pending() == []
