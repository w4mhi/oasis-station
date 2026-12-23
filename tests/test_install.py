import json
import os
import re
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from oasis.cli import install as I
from oasis.common import db, manifest

REPO = Path(__file__).resolve().parent.parent


def release(tmp_path):
    """A small release tree with a manifest, as the stick would carry it."""
    root = tmp_path / "stick" / "oasis-station"
    (root / "src/oasis").mkdir(parents=True)
    (root / "src/oasis/a.py").write_text("A = 1\n")
    (root / "src/scripts").mkdir()
    (root / "src/scripts/tool").write_text("#!/bin/sh\n")
    (root / "install.sh").write_text("#!/bin/sh\n")
    (root / "pyproject.toml").write_text('[project]\ndependencies = ["Flask>=3.1,<4"]\n')
    manifest.write(root, "2.1.6")
    return root


def inst(source, target, answer=True, dry_run=False):
    lines = []
    return I.Installer(source, target, dry_run=dry_run, answer=answer, out=lines.append), lines


def test_manifest_round_trip(tmp_path):
    root = release(tmp_path)
    assert manifest.verify(root) == ([], [], [])


def test_missing_or_altered_file_stops_install(tmp_path):
    root = release(tmp_path)
    (root / "src/oasis/a.py").write_text("A = 2\n")
    (root / "install.sh").unlink()
    installer, _ = inst(root, root)
    with pytest.raises(I.Failed, match="1 missing, 1 altered"):
        installer.verify_manifest()


def test_stale_files_are_listed_and_removed_on_yes(tmp_path):
    root = release(tmp_path)
    (root / "src/oasis/old.py").write_text("")
    installer, lines = inst(root, root, answer=True)
    assert "removed 1" in installer.verify_manifest()
    assert not (root / "src/oasis/old.py").exists()
    assert any("src/oasis/old.py" in line for line in lines)


def test_stale_files_are_kept_on_no(tmp_path):
    root = release(tmp_path)
    (root / "src/oasis/old.py").write_text("")
    installer, _ = inst(root, root, answer=False)
    assert "kept" in installer.verify_manifest()
    assert (root / "src/oasis/old.py").exists()


def test_data_and_caches_are_never_checked(tmp_path):
    root = release(tmp_path)
    for d in ("data", "downloads", "backup", "data.old-2026"):
        (root / d).mkdir()
        (root / d / "x").write_text("")
    assert manifest.verify(root) == ([], [], [])


def test_no_manifest_is_refused_unless_a_checkout(tmp_path):
    root = release(tmp_path)
    (root / manifest.NAME).unlink()
    installer, _ = inst(root, root)
    with pytest.raises(I.Failed, match="not a complete"):
        installer.verify_manifest()
    (root / ".git").mkdir()
    assert installer.verify_manifest().startswith("skipped")


def test_in_place_or_copied(tmp_path):
    root = release(tmp_path)
    installer, _ = inst(root, root)
    assert installer.place().startswith("in place")
    target = tmp_path / "home" / "oasis-station"
    installer, _ = inst(root, target)
    assert installer.place().startswith("copied")
    assert (target / "src/oasis/a.py").read_text() == "A = 1\n"


def test_the_bundles_downloads_and_portable_site_are_copied_the_stations_own_are_not(tmp_path):
    # .31, 2026-10-24: every folder named downloads or portable was skipped, at any depth, so
    # bundle/downloads and bundle/portable/site never reached ~/oasis-station while MANIFEST.json
    # listed them: an install in place (--restore) then stopped on 222 missing files.
    root = release(tmp_path)
    for rel in ("bundle/downloads/pat/pat.deb", "bundle/portable/site/index.html",
                "downloads/cache.bin", "portable/run.txt", "src/oasis/__pycache__/a.pyc"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x")
    manifest.write(root, "2.1.6")
    target = tmp_path / "home" / "oasis-station"
    installer, _ = inst(root, target)
    installer.place()
    assert (target / "bundle/downloads/pat/pat.deb").exists() and (target / "bundle/portable/site/index.html").exists()
    assert not (target / "downloads").exists() and not (target / "portable").exists()
    assert not (target / "src/oasis/__pycache__").exists()
    installer, _ = inst(target, target)
    assert installer.verify_manifest().startswith("verified")


def test_permissions_are_set_not_inherited(tmp_path):
    root = release(tmp_path)
    for p in root.rglob("*"):
        if p.is_file():
            p.chmod(0o600)          # what a FAT copy can look like
    installer, _ = inst(root, root)
    installer.fix_permissions()
    mode = lambda p: stat.S_IMODE((root / p).stat().st_mode)
    assert mode("install.sh") == 0o755 and mode("src/scripts/tool") == 0o755
    assert mode("src/oasis/a.py") == 0o644


def test_fresh_data(tmp_path):
    root = release(tmp_path)
    installer, _ = inst(root, root)
    assert installer.data().startswith("data/ and state.db created")
    conn = db.connect(root / "data/state.db")
    assert db.station_settings(conn)["country"] == "US"


def test_existing_data_no_changes_nothing(tmp_path):
    root = release(tmp_path)
    (root / "data").mkdir()
    (root / "data/keep").write_text("log")
    installer, _ = inst(root, root, answer=False)
    with pytest.raises(I.Failed, match="nothing changed"):
        installer.data()
    assert (root / "data/keep").read_text() == "log"


def test_existing_data_yes_moves_it_aside_never_deletes(tmp_path):
    root = release(tmp_path)
    (root / "data").mkdir()
    (root / "data/keep").write_text("log")
    installer, _ = inst(root, root, answer=True)
    assert "moved to data.old-" in installer.data()
    [aside] = root.glob("data.old-*")
    assert (aside / "keep").read_text() == "log" and ":" not in aside.name
    assert (root / "data/state.db").exists()


def test_dry_run_of_root_steps_writes_nothing(tmp_path):
    root = release(tmp_path)
    (root / "src/oasis/configuration/core").mkdir(parents=True)
    installer, lines = inst(REPO, REPO, dry_run=True)
    installer.privilege_layer()
    installer.services()
    text = "\n".join(lines)
    assert "would write /etc/sudoers.d/oasis" in text
    assert "would write /usr/local/libexec/oasis/oasis-netctl (0755)" in text        # Wi-Fi is core: install lays its helper
    assert "would write /etc/systemd/system/oasis-web.service" in text
    assert "would write /etc/systemd/system/oasis-state.service" in text
    assert "would write /etc/systemd/system/oasis-detect.service" in text
    assert "would write /etc/systemd/system/oasis-safety.service" in text
    assert ("systemctl enable --now oasis-state.service oasis-detect.service oasis-safety.service "
            "oasis-web.service oasis-installer.path") in text


def test_help_with_no_flag(capsys):
    assert I.main([]) == 0
    assert "--clean" in capsys.readouterr().out


def test_nothing_shipped_tells_the_operator_to_run_install_under_sudo():
    # 2026-11-15: Setup's SYNC NEEDED, DIAG, the handbook and the worker all said "sudo bash install.sh --sync",
    # which install refuses (below).
    said = [str(f.relative_to(REPO)) for f in (REPO / "src").rglob("*")
            if f.is_file() and f.suffix in {".py", ".js", ".json", ".html", ""} and "__pycache__" not in f.parts
            and re.search(r"sudo (bash )?(\./)?install\.sh", f.read_text(errors="ignore"))]
    assert said == []


def test_install_under_sudo_is_refused_with_how_to_run_it(monkeypatch, capsys):
    # .28, .31 2026-10-24: `sudo bash install.sh --sync` looked in /root/oasis-station.
    monkeypatch.setattr(I.os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_USER", "op")
    monkeypatch.setattr(I.sys, "platform", "linux")
    assert I.main(["--sync"]) == 2
    out = capsys.readouterr().out
    assert "not with sudo" in out and "bash install.sh --sync" in out


def test_preflight_refuses_unsupported(monkeypatch, tmp_path):
    installer, _ = inst(tmp_path, tmp_path)
    monkeypatch.setattr(installer, "arch", "armv7l")
    with pytest.raises(I.Failed, match="armv7l is not supported"):
        installer.preflight()


def test_install_sh_runs_with_system_python(tmp_path):
    r = subprocess.run(["sh", str(REPO / "install.sh")], capture_output=True, text=True)
    assert r.returncode == 0 and "--clean" in r.stdout


def test_units_restart_rules():
    from oasis.common import units
    assert "Restart=always" in units.server("op", "/r", "/r/.venv/bin/python", "/r/data")
    assert "Restart" not in units.webssh("/x/ttyd", "/x/login")       # the reconciler keeps it running
    assert "User=" not in units.installer_service("/p", "/r", "/r/data")


def test_dry_run_with_a_copy_reads_from_the_source(tmp_path, monkeypatch):
    root = release(tmp_path)
    (root / "src/oasis/configuration/core").mkdir(parents=True)
    (root / "src/oasis/configuration/core/bundle.json").write_text('{"targets": [], "binaries": {}}')
    target = tmp_path / "home" / "oasis-station"
    installer, lines = inst(root, target, dry_run=True)
    installer.place()
    installer.python_env()
    assert not target.exists()
    assert any("venv" in line for line in lines)


def test_a_renamed_unit_is_retired(tmp_path, monkeypatch):
    # .46 ran the web server as oasis.service; left enabled beside oasis-web it
    # would take port 8083 at the next boot.
    from oasis.common import units
    monkeypatch.setattr(units, "SYSTEMD_DIR", str(tmp_path))
    (tmp_path / "oasis.service").write_text("[Unit]\n")
    installer, lines = inst(REPO, REPO, dry_run=True)
    installer.services()
    text = "\n".join(lines)
    assert "retiring oasis.service" in text
    assert "systemctl disable --now oasis.service" in text
    assert "rm -f /etc/systemd/system/oasis.service" in text


def test_the_state_units_run_as_the_operator_and_restart_always():
    from oasis.common import units
    s = units.state("op", "/home/op/oasis-station", "/home/op/oasis-station/.venv/bin/python", "/home/op/oasis-station/data")
    d = units.detect("op", "/home/op/oasis-station", "/home/op/oasis-station/.venv/bin/python",
                     "/home/op/oasis-station/data")
    for text in (s, d):
        assert "User=op" in text and "Restart=always" in text
        assert "Environment=OASIS_DATA_DIR=/home/op/oasis-station/data" in text
    assert "RuntimeDirectory=oasis" in s
    assert "-m oasis.state --socket /run/oasis/state.sock --port 8087" in s
    assert "-m oasis.hardware --publish /run/oasis/state.sock" in d
    assert "After=oasis-state.service" in d


def test_the_operators_files_from_the_stick_are_copied_in_never_over(tmp_path):
    # create-oasis-offline fills the stick's user/, beside the release.
    stick = tmp_path / "stick" / "oasis-station"
    src = stick / "user"
    (src / "chirp").mkdir(parents=True)
    (src / "chirp" / "ICST.csv").write_text("Location,Name,Frequency\n0,WX1,162.55\n")
    (src / "chirp" / "README.txt").write_text("what goes here")
    (src / "chirp" / ".DS_Store").write_text("x")
    (src / "manuals" / "TH-D75").mkdir(parents=True)
    (src / "manuals" / "TH-D75" / "manual.pdf").write_text("pdf")
    (src / "overlays").mkdir()
    (src / "overlays" / "zones.geojson").write_text("{}")
    (src / "repeaterbook").mkdir()
    (src / "repeaterbook" / "repeaterbook.csv").write_text("new")
    installer, _ = inst(stick, tmp_path / "station")
    user = tmp_path / "station" / "data" / "user"
    (user / "repeaterbook").mkdir(parents=True)
    (user / "repeaterbook" / "repeaterbook.csv").write_text("mine")      # already on the station
    assert installer.seed_user_files(user) == 3
    assert (user / "chirp" / "ICST.csv").read_text().startswith("Location,")
    assert (user / "manuals" / "TH-D75" / "manual.pdf").read_text() == "pdf"       # subfolders too
    assert (user / "overlays" / "zones.geojson").exists()
    assert (user / "repeaterbook" / "repeaterbook.csv").read_text() == "mine"     # never over
    assert not (user / "chirp" / "README.txt").exists() and not (user / "chirp" / ".DS_Store").exists()


def _builder():
    import importlib.machinery
    import importlib.util
    path = Path(__file__).resolve().parent.parent / "src" / "scripts" / "create-oasis-offline"
    loader = importlib.machinery.SourceFileLoader("create_oasis_offline", str(path))
    builder = importlib.util.module_from_spec(importlib.util.spec_from_loader("create_oasis_offline", loader))
    loader.exec_module(builder)
    return builder


def test_the_builder_carries_all_of_data_user_onto_the_stick(tmp_path):
    builder = _builder()
    data = tmp_path / "repo-data-user"
    (data / "chirp").mkdir(parents=True)
    (data / "chirp" / "plan.csv").write_text("x")
    (data / "chirp" / ".DS_Store").write_text("x")
    (data / "manuals" / "TH-D75").mkdir(parents=True)
    (data / "manuals" / "TH-D75" / "manual.pdf").write_text("x")
    (data / "overlays").mkdir()
    (data / "overlays" / "zones.geojson").write_text("{}")
    (data / ".DS_Store").write_text("x")
    release = tmp_path / "release"
    copied = builder.seed_user_files(release, source=data)
    assert copied == {"chirp": 1, "manuals": 1, "overlays": 1}
    files = sorted(str(p.relative_to(release / "user")) for p in (release / "user").rglob("*")
                   if p.is_file() and p.name != "README.txt")
    assert files == ["chirp/plan.csv", "manuals/TH-D75/manual.pdf", "overlays/zones.geojson"]
    # every area has its folder and a README, even an empty one
    for root in ("manuals", "chirp", "radio-cards", "forms", "overlays", "repeaterbook", "radio-memory"):
        assert (release / "user" / root / "README.txt").read_text().strip(), root


def test_a_rebuild_keeps_what_was_put_on_the_stick_and_the_check_ignores_it(tmp_path):
    builder = _builder()
    stick = tmp_path / "stick"
    release = stick / "oasis-station"
    (release / "user" / "manuals").mkdir(parents=True)
    (release / "user" / "manuals" / "by-hand.pdf").write_text("put there by hand")
    (release / "stale.txt").write_text("old")
    builder.assemble(stick, [], [])
    assert (release / "user" / "manuals" / "by-hand.pdf").read_text() == "put there by hand"
    assert not (release / "stale.txt").exists()
    assert manifest.verify(release) == ([], [], [])          # user/ is not part of the release
    assert not any(f.startswith("user/") for f in manifest.build(release, "x")["files"])


def test_the_last_lines_say_a_reboot_is_needed_when_a_board_asked(tmp_path):
    installer, lines = inst(REPO, REPO, dry_run=True)
    installer.STEPS = []                                      # the steps themselves are tested elsewhere
    installer.feature_report = (["draws"], [], True)
    assert installer.clean() == 0
    assert lines[-2].strip().startswith("Reboot first") and "finish in Setup" in lines[-1]
    lines.clear()
    installer.feature_report = (["gps"], [], False)
    installer.clean()
    assert not any("Reboot first" in line for line in lines)


# -- the offline hotspot (the maintainer, 2026-10-24: a box with no screen, no known network and no
# internet is reached only through it, so every install on a machine with Wi-Fi sets it up) --------

def _station(tmp_path):
    root = release(tmp_path)
    (root / "data").mkdir()
    conn = db.connect(root / "data" / "state.db")
    conn.close()
    installer, lines = inst(root, root)
    return installer, lines, root


def test_wifi_is_found_by_its_wireless_folder(tmp_path):
    net = tmp_path / "net"
    (net / "eth0").mkdir(parents=True)
    assert I.has_wifi(str(net)) is False
    (net / "wlan0" / "wireless").mkdir(parents=True)
    assert I.has_wifi(str(net)) is True
    assert I.has_wifi(str(tmp_path / "none")) is False


def test_wifi_power_save_is_turned_off_without_dropping_the_link(tmp_path, monkeypatch):
    # .46, 2026-11-15: with power save on, the Pi's Wi-Fi stalled the audio stream for up to 2.4 s.
    conf = tmp_path / "NetworkManager" / "conf.d" / "oasis-wifi-powersave.conf"
    monkeypatch.setattr(I.units, "WIFI_CONF", str(conf))
    monkeypatch.setattr(I, "wifi_devices", lambda *_: ["wlan0"])
    monkeypatch.setattr(I.shutil, "which", lambda name: f"/usr/sbin/{name}")
    monkeypatch.setattr(I.Path, "exists", lambda self: True)
    installer, lines = inst(REPO, REPO, dry_run=True)
    assert installer.wifi().startswith("skipped")                 # no NetworkManager: nothing of ours
    conf.parent.mkdir(parents=True)
    assert installer.wifi() == "power save off (wlan0 now)"
    text = "\n".join(lines)
    assert f"would write {conf} (0644)" in text
    assert "iw dev wlan0 set power_save off" in text              # now, by iw
    assert "nmcli general reload conf" in text and "connection up" not in text and "restart" not in text
    assert I.units.WIFI_CONF_TEXT == "[connection]\nwifi.powersave = 2\n"
    for steps in (I.Installer.STEPS, I.Installer.RESTORE, I.Installer.SYNC):     # --sync: a deploy brings it
        assert ("Wi-Fi", "wifi") in steps


def test_no_wifi_no_hotspot(tmp_path, monkeypatch):
    installer, _, _ = _station(tmp_path)
    monkeypatch.setattr(I, "has_wifi", lambda *_: False)
    assert installer.hotspot().startswith("skipped")


def test_the_hotspot_is_selected_and_installed_as_setup_does_it(tmp_path, monkeypatch):
    from oasis.common import jobs
    installer, _, root = _station(tmp_path)
    monkeypatch.setattr(I, "has_wifi", lambda *_: True)
    sent = []
    monkeypatch.setattr(jobs, "submit", lambda kind, payload: sent.append((kind, payload["feature"])) or "job-1")
    monkeypatch.setattr(jobs, "status", lambda _id: {"state": "done", "result": {"ok": True}})
    assert installer.hotspot().startswith("installed")
    assert sent == [("install_feature", "ap_fallback")]
    conn = db.connect(root / "data" / "state.db")
    assert "ap_fallback" in db.selected_features(conn)
    conn.close()
    assert installer.hotspot() == "already installed" and len(sent) == 1        # a second install: nothing again


def test_a_hotspot_that_fails_does_not_fail_the_install(tmp_path, monkeypatch):
    from oasis.common import jobs
    installer, _, _ = _station(tmp_path)
    monkeypatch.setattr(I, "has_wifi", lambda *_: True)
    monkeypatch.setattr(jobs, "submit", lambda *_: "job-1")
    monkeypatch.setattr(jobs, "status", lambda _id: {"state": "done", "result": {"ok": False, "error": "no NetworkManager"}})
    assert "install it from Setup" in installer.hotspot()


def test_the_venv_takes_pyprojects_packages_and_sync_installs_them(tmp_path):
    assert I.packages(REPO) == tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    assert ("python", "python_env") == I.Installer.SYNC[0]          # a deploy's --sync applies a new list
    with pytest.raises(I.Failed):
        I.packages(tmp_path)                                         # no pyproject.toml: said, never guessed
