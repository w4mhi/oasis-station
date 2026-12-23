"""The gateway's installer (plugins/rmsgw/install.py): the pinned build, what
it records, its units, and a removal that takes exactly what it put down."""
import json
import os
from pathlib import Path

import pytest

from oasis.plugins.rmsgw import install

STAGED = ["usr/local/bin/rmsgw", "usr/local/bin/rmsgw_aci", "etc/rmsgw/hosts", "etc/rmsgw/banner",
          "etc/rmsgw/channels.xml.dist"]


class Ctx:
    dry_run = False

    def __init__(self):
        self.payload = {"user": "root"}
        self.files, self.removed, self.ran, self.steps, self.apt = {}, [], [], [], 0
        self.helpers = []

    def apt_install(self):
        self.apt += 1

    def step(self, text, ok=True, error=None):
        self.steps.append((text, ok))
        return ok

    def log(self, text):
        pass

    def download(self, name):
        assert name == "rmsgw-src"
        return Path("/bundle/rmsgw.tar.gz")

    def run(self, *argv, check=True, timeout=120, env=None):
        self.ran.append(argv)
        cmd = " ".join(argv)
        if "make install DESTDIR=" in cmd:
            stage = cmd.split("DESTDIR=", 1)[1].strip("'")
            for rel in STAGED:
                p = Path(stage) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(rel)
                p.chmod(0o755)

    def write_root_file(self, path, text, mode=0o644):
        self.files[path] = text

    def remove_file(self, path):
        self.removed.append(path)
        Path(path).unlink(missing_ok=True)

    def install_helper(self, name, replacements=None):
        self.helpers.append((name, replacements))
        return f"/usr/local/libexec/oasis/{name}"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "data"))
    r = tmp_path / "root"
    (r / "usr" / "sbin").mkdir(parents=True)
    (r / "usr" / "sbin" / "ax25d").write_text("")
    (r / "usr" / "sbin" / "ax25d").chmod(0o755)
    monkeypatch.setattr(install, "ROOT", str(r))
    return r


def test_the_units_never_restart_by_themselves():
    for text in (install.rmsgw_unit(), install.aci_service("/x"), install.aci_timer()):
        assert "Restart=" not in text and "[Install]" not in text
    assert "ExecStart=/usr/sbin/ax25d -l -c /etc/ax25/oasis-ax25d.conf" in install.rmsgw_unit()
    assert "OnUnitActiveSec=1h" in install.aci_timer()


def test_the_build_runs_the_pinned_source_and_records_what_it_installed(root):
    (root / "etc" / "rmsgw").mkdir(parents=True)
    (root / "etc" / "rmsgw" / "hosts").write_text("the operator's")
    ctx = Ctx()
    install.install(ctx)
    build = " ".join(next(a for a in ctx.ran if "./configure" in " ".join(a)))
    assert "--prefix=/usr/local" in build and "--sysconfdir=/etc" in build and f"rmsgw-{install.COMMIT}" in build
    rec = json.loads(install.installed_path().read_text())
    assert rec["commit"] == install.COMMIT
    assert rec["files"] == ["/etc/rmsgw/banner", "/usr/local/bin/rmsgw", "/usr/local/bin/rmsgw_aci"]
    assert (root / "etc" / "rmsgw" / "hosts").read_text() == "the operator's"       # kept, not listed
    assert not (root / "etc" / "rmsgw" / "channels.xml.dist").exists()
    assert ("useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", "--user-group", "rmsgw") in ctx.ran
    assert ctx.helpers[0] == ("rmsgw-configure", {"@SETTINGS@": str(install.installed_path().parent / "settings.json")})
    assert "ExecStart=/usr/local/libexec/oasis/rmsgw-aci" in ctx.files["/etc/systemd/system/oasis-rmsgw-aci.service"]
    assert all(ok for _t, ok in ctx.steps)


def test_installing_again_with_the_same_commit_does_not_build_again(root):
    install.install(Ctx())
    ctx = Ctx()
    install.install(ctx)
    assert not [a for a in ctx.ran if "./configure" in " ".join(a)]


def test_a_refresh_never_builds(root):
    ctx = Ctx()
    install.refresh(ctx)
    assert not [a for a in ctx.ran if a[0] in ("tar", "sh")] and ctx.apt == 0


def test_remove_deletes_exactly_what_was_installed_and_keeps_the_settings(root):
    install.install(Ctx())
    settings = install.installed_path().parent / "settings.json"
    settings.write_text("{}")
    (root / "usr" / "local" / "bin" / "other").write_text("not ours")
    ctx = Ctx()
    install.remove(ctx)
    assert not (root / "usr" / "local" / "bin" / "rmsgw").exists()
    assert (root / "usr" / "local" / "bin" / "other").exists()
    assert not (root / "etc" / "rmsgw").exists() and not install.installed_path().exists()
    assert settings.exists()
    assert ("userdel", "rmsgw") in ctx.ran
    assert "/etc/systemd/system/oasis-rmsgw.service" in ctx.removed


def test_a_missing_binary_fails_the_install(root):
    os.remove(root / "usr" / "sbin" / "ax25d")
    with pytest.raises(RuntimeError):
        install.install(Ctx())


def test_the_pinned_commit_is_the_manifests():
    manifest = json.loads((Path(install.__file__).parent / "manifest.json").read_text())
    files = manifest["downloads"]["rmsgw-src"]["files"]
    assert set(files) == {"arm64", "amd64"}
    assert all(install.COMMIT in f["url"] for f in files.values())
    assert manifest["downloads"]["rmsgw-src"]["version"].endswith(install.COMMIT[:7])
