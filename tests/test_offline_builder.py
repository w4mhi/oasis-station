import json
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path

from oasis.common import manifest

REPO = Path(__file__).resolve().parent.parent
_loader = SourceFileLoader("create_oasis_offline", str(REPO / "src/scripts/create-oasis-offline"))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
builder = importlib.util.module_from_spec(_spec)
_loader.exec_module(builder)


def test_assemble_exports_head_and_keeps_backups(tmp_path):
    stick = tmp_path / "stick"
    (stick / "oasis-station" / "backup" / "2026-09-30T1200").mkdir(parents=True)
    (stick / "oasis-station" / "backup" / "2026-09-30T1200" / "state.db").write_text("x")
    (stick / "oasis-station" / "stale.txt").write_text("old")
    wheels = tmp_path / "w" / "aarch64-py3.13"
    wheels.mkdir(parents=True)
    (wheels / "flask.whl").write_text("w")
    ttyd = tmp_path / "b" / "aarch64" / "ttyd"
    ttyd.parent.mkdir(parents=True)
    ttyd.write_text("bin")
    release = builder.assemble(stick, [wheels], [ttyd])
    assert (release / "backup/2026-09-30T1200/state.db").read_text() == "x"
    assert not (release / "stale.txt").exists()
    assert (release / "src/oasis/version.json").exists()
    assert not (release / "tests").exists() and not (release / "CLAUDE.md").exists()
    assert (release / "bundle/wheels/aarch64-py3.13/flask.whl").exists()
    assert (release / "bundle/bin/aarch64/ttyd").exists()
    assert manifest.verify(release) == ([], [], [])
    files = manifest.build(release, "x")["files"]
    assert not any(f.startswith("backup/") for f in files)


def test_manifest_is_deterministic(tmp_path):
    (tmp_path / "a").write_text("1")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "c").write_text("2")
    assert manifest.build(tmp_path, "v") == manifest.build(tmp_path, "v")


def test_a_feature_names_its_packages_once_and_the_builder_takes_them_all():
    # Offline, a feature installs from the bundle only. Its packages are its
    # manifest's "apt", which the builder reads: never a list in its install
    # (that was a second list, and it drifted).
    import ast
    from oasis.common import features
    src = Path(__file__).resolve().parent.parent / "src" / "oasis"
    for install in sorted(src.glob("*/*/install.py")):
        if install.parent.parent.name not in ("plugins", "countries"):
            continue
        for call in ast.walk(ast.parse(install.read_text())):
            if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "apt_install":
                assert not call.args, f"{install.parent.name}: apt_install names packages; they belong in its manifest"
    wanted = set(builder.wanted_packages())
    for pid, m in features.manifests().items():
        assert set(m.get("apt", [])) <= wanted, pid


def test_no_feature_install_fetches_anything_itself():
    # Every fetch goes through ctx.download, which needs a declared, pinned
    # file: an install that ran curl itself was how GrayWolf ("latest") and
    # dump1090-fa stayed off the stick.
    import ast
    src = Path(__file__).resolve().parent.parent / "src" / "oasis"
    for install in sorted(src.glob("*/*/install.py")):
        if install.parent.parent.name not in ("plugins", "countries"):
            continue
        for node in ast.walk(ast.parse(install.read_text())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + ([node.module] if getattr(node, "module", None) else [])
                assert not any(n.split(".")[0] in ("urllib", "requests", "http") for n in names), install
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "run" and node.args:
                first = node.args[0]
                assert not (isinstance(first, ast.Constant) and first.value in ("curl", "wget")), install


def test_every_download_is_pinned_with_its_checksum():
    import re
    from oasis.common import features
    found = 0
    for pid, m in features.nodes().items():                 # options too (receiver.dmr)
        for name, spec in m.get("downloads", {}).items():
            assert spec["version"] and "latest" not in spec["version"], (pid, name)
            for arch, f in spec["files"].items():
                assert arch in ("arm64", "armhf", "amd64"), (pid, name, arch)
                assert f["url"].startswith("https://") and "latest" not in f["url"], (pid, name)
                assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]), (pid, name, arch)
                found += 1
    assert found                                            # GrayWolf, FlightAware's repository


def test_the_builder_takes_a_features_packages_only_where_it_exists():
    assert "dump1090-fa" in builder.wanted_packages("arm64")
    assert "dump1090-fa" not in builder.wanted_packages("amd64")        # FlightAware: arm only
    trixie = {"id": "debian", "suite": "trixie", "arch": "arm64"}
    assert sorted(s["suite"] for s in builder.apt_sources(trixie)) == ["trixie", "trixie-backports"]
    assert [s["suite"] for s in builder.apt_sources(dict(trixie, arch="amd64"))] == ["trixie-backports"]
    assert builder.apt_sources({"id": "ubuntu", "suite": "noble", "arch": "amd64"}) == []


def test_download_prefers_the_bundle_and_checks_the_checksum(tmp_path, monkeypatch):
    import hashlib
    import pytest
    from oasis.common import features, paths
    data = b"graywolf"
    sha = hashlib.sha256(data).hexdigest()
    m = {"downloads": {"gw": {"version": "1.0", "files": {"arm64": {"url": "https://x/gw_1.0_arm64.deb", "sha256": sha}}}}}
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    ctx = features.Context(lambda line: None, {})
    ctx.manifest = m
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
    ran = []
    monkeypatch.setattr(ctx, "run", lambda *a, **k: ran.append(a) or type("R", (), {"returncode": 1})())
    bundled = tmp_path / "bundle" / "downloads" / "gw" / "gw_1.0_arm64.deb"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(data)
    assert ctx.download("gw") == bundled and ran == []                  # offline: nothing fetched
    bundled.write_bytes(b"tampered")
    with pytest.raises(RuntimeError, match="not downloaded"):
        ctx.download("gw")                                               # not trusted: fetched (and here, failed)
    assert ran and ran[0][0] == "curl"
    with pytest.raises(RuntimeError, match="not a declared download"):
        ctx.download("anything-else")
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "amd64")
    with pytest.raises(RuntimeError, match="no gw for amd64"):
        ctx.download("gw")


def test_prebuilt_builds_missing_or_old_files_and_keeps_fresh_ones(tmp_path, monkeypatch):
    import os
    import sys
    import types
    made = []
    mod = types.ModuleType("fake_bundle_feature")
    mod.build = lambda dest, log: (made.append(dest.name), dest.write_text("built"))
    monkeypatch.setitem(sys.modules, "fake_bundle_feature", mod)
    monkeypatch.setattr(builder, "DOWNLOADS", tmp_path)
    monkeypatch.setattr(builder.features, "manifests", lambda: {"x": {"bundle": [
        {"file": "plugins/x/fresh.json", "build": "fake_bundle_feature:build", "max_age_days": 3},
        {"file": "plugins/x/old.json", "build": "fake_bundle_feature:build", "max_age_days": 3},
        {"file": "plugins/x/missing.json", "build": "fake_bundle_feature:build", "max_age_days": 3}]}})
    for name, days in (("fresh.json", 1), ("old.json", 5)):
        p = tmp_path / "built/plugins/x" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("before")
        t = 1_000_000_000 - days * 86400
        os.utime(p, (t, t))
    out = builder.prebuilt(now=1_000_000_000)
    assert sorted(made) == ["missing.json.part", "old.json.part"]
    assert dict(out)["plugins/x/fresh.json"].read_text() == "before"
    assert dict(out)["plugins/x/old.json"].read_text() == "built"
    assert not list(tmp_path.rglob("*.part"))


def test_assemble_puts_prebuilt_files_where_the_installers_look(tmp_path):
    built = tmp_path / "roster.json"
    built.write_text("{}")
    release = builder.assemble(tmp_path / "stick", [], [], built_files=[("plugins/satellites/roster.json", built)])
    assert (release / "bundle/plugins/satellites/roster.json").read_text() == "{}"


def test_every_prebuilt_file_has_a_build_function_and_is_where_its_installer_looks():
    import importlib
    from oasis.common import features, paths
    from oasis.countries.us import install as us
    from oasis.plugins.satellites import install as sats
    specs = {s["file"]: s for m in features.manifests().values() for s in m.get("bundle", [])}
    for spec in specs.values():
        module, func = spec["build"].split(":")
        assert callable(getattr(importlib.import_module(module), func)), spec
        assert spec["max_age_days"] > 0
    bundle = Path(paths.install_root()) / "bundle"
    assert us._bundled() == bundle / "countries/us/fcc.sqlite"
    assert sats.bundled() == bundle / "plugins/satellites/roster.json"
    assert set(specs) == {"countries/us/fcc.sqlite", "plugins/satellites/roster.json"}


def test_a_feature_for_one_suite_brings_its_packages_only_there():
    assert "python3-pathvalidate" in builder.wanted_packages("amd64", "trixie")
    assert "python3-pathvalidate" not in builder.wanted_packages("amd64", "noble")    # speech: trixie only


def test_progress_redraws_one_line_on_a_terminal_and_steps_by_tenths_otherwise():
    import io
    t = iter(range(100))
    out = io.StringIO()
    p = builder.Progress("user files", 4, 4 << 20, out=out, tty=True, clock=lambda: next(t))
    for _ in range(4):
        p.add(1 << 20)
    p.finish()
    text = out.getvalue()
    assert text.count("\r") == 4 and text.endswith("\n")
    assert "user files: 100% (4 of 4 MB, 4 of 4 files)" in text
    out = io.StringIO()
    p = builder.Progress("apt x", 100, 100, out=out, tty=False)
    for _ in range(100):
        p.add(1)
    lines = out.getvalue().splitlines()
    assert 10 <= len(lines) <= 11 and lines[-1].startswith("apt x: 100%")


def test_a_copy_is_the_bytes_and_the_date_never_the_macs_metadata(tmp_path):
    import os
    import shutil
    import subprocess
    src, dst = tmp_path / "manual.pdf", tmp_path / "stick" / "user" / "manual.pdf"
    src.write_bytes(b"%PDF")
    os.utime(src, (1_700_000_000, 1_700_000_000))
    # The quarantine mark is the one macOS carries onto a copy by itself.
    has_xattr = shutil.which("xattr") and subprocess.run(
        ["xattr", "-w", "com.apple.quarantine", "0081;6ac0302b;Chrome;B95FA690-177A-4CBF-8008-DE7C2A2AC143",
         str(src)]).returncode == 0
    builder.copy_plain(src, dst)
    assert dst.read_bytes() == b"%PDF" and int(dst.stat().st_mtime) == 1_700_000_000
    if has_xattr:
        # com.apple.provenance: macOS 26 stamps it on every file this Python writes; nothing can remove it.
        left = subprocess.run(["xattr", str(dst)], capture_output=True, text=True).stdout.split()
        assert [a for a in left if a != "com.apple.provenance"] == []
        assert "com.apple.quarantine" in subprocess.run(["xattr", str(src)], capture_output=True, text=True).stdout


def test_the_appledouble_files_are_swept(tmp_path):
    (tmp_path / "user" / "manuals").mkdir(parents=True)
    (tmp_path / "user" / "manuals" / "._a.pdf").write_bytes(b"\0")
    (tmp_path / "user" / "manuals" / "a.pdf").write_bytes(b"pdf")
    assert builder.sweep_appledouble(tmp_path) == 1
    assert [p.name for p in (tmp_path / "user" / "manuals").iterdir()] == ["a.pdf"]


def test_a_rebuild_clears_the_macs_clutter_from_user_and_keeps_the_operators_files(tmp_path):
    release = tmp_path / "release"
    (release / "user" / "manuals").mkdir(parents=True)
    (release / "user" / "manuals" / "._manual.pdf").write_bytes(b"\0\5\26\7")
    (release / "user" / ".DS_Store").write_bytes(b"x")
    (release / "user" / "manuals" / "by-hand.pdf").write_text("kept")
    source = tmp_path / "data-user"
    (source / "manuals").mkdir(parents=True)
    (source / "manuals" / "manual.pdf").write_text("pdf")
    builder.seed_user_files(release, source=source, roots=["manuals"])
    names = sorted(p.name for p in (release / "user").rglob("*") if p.is_file())
    assert names == ["README.txt", "by-hand.pdf", "manual.pdf"]


def test_destination_defaults_to_offline_beside_src(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "OFFLINE", tmp_path / "offline")
    assert builder.destination("/Volumes/STICK") == Path("/Volumes/STICK")
    assert builder.destination(None) == tmp_path / "offline"
    assert (tmp_path / "offline").is_dir()


def test_a_source_that_names_its_packages_gives_only_those():
    # Hamlib 4.7.2 from trixie-backports, never the rest of backports over trixie's own.
    src = {"suite": "trixie-backports", "packages": ["libhamlib-utils"]}
    stanzas = {"libhamlib-utils": {"Version": "4.7.2"}, "linux-image-arm64": {"Version": "6.16"}}
    assert builder.taken(src, stanzas) == {"libhamlib-utils": {"Version": "4.7.2"}}
    assert builder.taken({"suite": "trixie"}, stanzas) == stanzas


def test_raspberry_pi_os_gets_its_own_builds_over_debians(monkeypatch):
    # .120, 2026-11-06: Debian's libpulse-dev needs Debian's libpulse0, Pi OS has its own (+rpt1).
    archives = {
        "https://deb.debian.org/debian": {"libpulse-dev": {"Version": "17.0+dfsg1-2+b1"},
                                          "curl": {"Version": "8.14.1-2"}},
        "http://archive.raspberrypi.com/debian": {"libpulse-dev": {"Version": "17.0+dfsg1-2+rpt1"}},
    }
    monkeypatch.setattr(builder, "_index", lambda base, suite, component, arch, name: dict(archives.get(base, {}) if suite == "trixie" else {}))
    monkeypatch.setattr(builder, "apt_sources", lambda distro: [])
    bundle = json.loads((REPO / "src/oasis/configuration/core/bundle.json").read_text())
    pi = next(d for d in bundle["apt"]["distributions"] if d["id"] == "raspios")
    plain = next(d for d in bundle["apt"]["distributions"] if d["id"] == "debian" and d["arch"] == "arm64")
    assert builder.apt_index(pi)["libpulse-dev"]["Version"] == "17.0+dfsg1-2+rpt1"
    assert builder.apt_index(pi)["curl"]["Version"] == "8.14.1-2"
    assert builder.apt_index(plain)["libpulse-dev"]["Version"] == "17.0+dfsg1-2+b1"


def test_an_options_downloads_go_on_the_stick(tmp_path, monkeypatch):
    # .120, 2026-11-06: DSD-FME and mbelib (receiver.dmr) were never bundled.
    import hashlib
    body = b"dsd-fme source"
    spec = {"version": "1", "files": {"arm64": {"url": "https://example.org/dsd.tar.gz",
                                                "sha256": hashlib.sha256(body).hexdigest()}}}
    monkeypatch.setattr(builder, "DOWNLOADS", tmp_path)
    monkeypatch.setattr(builder.features, "manifests", lambda: {"receiver": {}})
    monkeypatch.setattr(builder.features, "nodes", lambda: {"receiver": {}, "receiver.dmr": {"downloads": {"dsd": spec}}})
    monkeypatch.setattr(builder, "_fetch", lambda url: body)
    assert [p.name for p in builder.downloads(["arm64"])] == ["dsd.tar.gz"]


def test_every_distribution_brings_its_security_and_updates_suites():
    # .120, 2026-11-06: libpcre2-8-0 ~deb13u3 from trixie-security installed, the stick had
    # libpcre2-dev ~deb13u2 (it pins its library exactly): DMR could not install.
    bundle = json.loads((REPO / "src/oasis/configuration/core/bundle.json").read_text())
    for d in bundle["apt"]["distributions"]:
        suites = {o["suite"] for o in d.get("overlays", [])}
        assert {f"{d['suite']}-updates", f"{d['suite']}-security"} <= suites, debs_name(d)


def debs_name(d):
    return f"{d['id']}-{d['suite']}-{d['arch']}"
