"""The offline bundle's Debian packages: index parsing, dependency closure, the
flat repository, and how a plugin installs from it."""
import json
import shutil

from oasis.common import debs, features

INDEX = """Package: libiio-utils
Version: 0.25-1
Depends: libiio0 (>= 0.25), libc6 (>= 2.34)
Filename: pool/main/libi/libiio/libiio-utils_0.25-1_arm64.deb
SHA256: aa

Package: libiio0
Version: 0.25-1
Depends: libxml2 (>= 2.9) | libxml2-legacy, libusb-1.0-0, avahi-client-virtual
Filename: pool/main/libi/libiio/libiio0_0.25-1_arm64.deb
SHA256: bb

Package: libxml2
Version: 2.12
Depends: libc6
Filename: pool/main/libx/libxml2/libxml2_2.12_arm64.deb
SHA256: cc

Package: libusb-1.0-0
Version: 1.0.27
Pre-Depends: libc6
Filename: pool/main/libu/libusb/libusb-1.0-0_1.0.27_arm64.deb
SHA256: dd

Package: libavahi-client3
Version: 0.8
Provides: avahi-client-virtual
Description: a long description
 that continues on the next line
Filename: pool/main/a/avahi/libavahi-client3_0.8_arm64.deb
SHA256: ee

Package: libc6
Version: 2.41
Priority: required
Filename: pool/main/g/glibc/libc6_2.41_arm64.deb
SHA256: ff
"""


def test_the_index_is_parsed_with_continuation_lines():
    idx = debs.parse_packages(INDEX)
    assert set(idx) == {"libiio-utils", "libiio0", "libxml2", "libusb-1.0-0", "libavahi-client3", "libc6"}
    assert idx["libavahi-client3"]["Description"].endswith("next line")


def test_the_closure_follows_alternatives_and_provides_and_skips_the_base():
    names, missing = debs.resolve(debs.parse_packages(INDEX), ["libiio-utils"])
    assert names == {"libiio-utils", "libiio0", "libxml2", "libusb-1.0-0", "libavahi-client3"}
    assert missing == []                       # libc6 is required: on every system already


def test_a_need_nothing_satisfies_is_reported():
    _, missing = debs.resolve(debs.parse_packages(INDEX), ["libiio-utils", "no-such-tool"])
    assert missing == ["no-such-tool"]


def test_the_repository_index_points_at_files_beside_it():
    idx = debs.parse_packages(INDEX)
    text = debs.repo_packages([idx["libiio0"], idx["libxml2"]])
    assert "Filename: ./libiio0_0.25-1_arm64.deb" in text
    assert "pool/main" not in text
    assert debs.parse_packages(text)["libxml2"]["SHA256"] == "cc"


def test_the_shipped_distributions_are_named():
    bundle = json.loads((features.paths.config("core", "bundle.json")).read_text())
    names = [debs.repo_name(d) for d in bundle["apt"]["distributions"]]
    assert names == ["debian-trixie-arm64", "raspios-trixie-arm64", "debian-trixie-amd64", "ubuntu-noble-amd64"]
    assert "groups" not in bundle["apt"]                    # the packages are the manifests' "apt"


def _install(tmp_path, monkeypatch, with_bundle):
    root = tmp_path / "oasis-station"
    if with_bundle:
        repo = root / "bundle" / "apt" / "debian-trixie-arm64"
        repo.mkdir(parents=True)
        (repo / "Packages").write_text("Package: x\n")
    monkeypatch.setattr(features.paths, "install_root", lambda: root)
    osr = tmp_path / "os-release"
    osr.write_text('PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\nVERSION_CODENAME=trixie\n')
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
    ctx.apt_install("libiio-utils", "avahi-daemon", os_release=osr)
    return lines


def test_a_plugin_installs_from_the_bundled_repository_only(tmp_path, monkeypatch):
    lines = _install(tmp_path, monkeypatch, with_bundle=True)
    assert lines[0] == "apt: bundled repository debian-trixie-arm64"
    install = lines[-1]
    assert install.startswith("$ apt-get -o Dir::Etc::SourceList=")
    assert "Dir::Etc::SourceParts=/nonexistent" in install          # the system's sources are not read
    assert "APT::Sandbox::User=root" in install                     # _apt cannot read a 0700 home (.120)
    assert install.endswith("install -y --no-install-recommends libiio-utils avahi-daemon")


def test_without_a_bundle_apt_uses_the_network(tmp_path, monkeypatch):
    lines = _install(tmp_path, monkeypatch, with_bundle=False)
    assert "installing from the network" in lines[0]
    assert lines[-1] == "$ apt-get install -y --no-install-recommends libiio-utils avahi-daemon"   # sandboxed as usual


def test_versions_compare_as_dpkg_does():
    newer = lambda a, b: debs.compare_versions(a, b) > 0       # noqa: E731
    assert newer("17.0+dfsg1-2+rpt1", "17.0+dfsg1-2+b1")       # Raspberry Pi's rebuild wins, as apt says on .120
    assert newer("1.10", "1.9")
    assert newer("1:0.1", "2.0")                                # an epoch beats everything
    assert newer("1.0", "1.0~rc1")                              # a tilde sorts before the end
    assert newer("1.0-2", "1.0-1")
    assert newer("1.0a", "1.0")
    assert newer("1.0+x", "1.0a")                               # non-letters after letters
    assert debs.compare_versions("1.0-1", "1.0-1") == 0
    assert debs.compare_versions("0:1.0", "1.0") == 0


def test_an_overlay_brings_its_newer_builds_only():
    base = {"libpulse0": {"Version": "17.0+dfsg1-2+b1"}, "curl": {"Version": "8.14.1-2"}}
    over = {"libpulse0": {"Version": "17.0+dfsg1-2+rpt1"}, "curl": {"Version": "8.14.1-1+rpt1"},
            "raspi-config": {"Version": "20250707"}}
    merged = debs.overlay(base, over)
    assert merged["libpulse0"]["Version"] == "17.0+dfsg1-2+rpt1"
    assert merged["curl"]["Version"] == "8.14.1-2"              # Debian's is newer: apt would take it too
    assert "raspi-config" in merged


def _release(tmp_path, raspi):
    tmp_path.mkdir()
    osr = tmp_path / "os-release"
    osr.write_text("ID=debian\nVERSION_CODENAME=trixie\n")
    lists = tmp_path / "sources.list.d"
    lists.mkdir()
    if raspi:
        (lists / "raspi.sources").write_text("Types: deb\nURIs: http://archive.raspberrypi.com/debian/\n")
    return features._os_release(osr, sources=lists)


def test_raspberry_pi_os_is_told_apart_from_debian(tmp_path):
    assert _release(tmp_path / "pi", raspi=True) == {"id": "raspios", "suite": "trixie"}
    assert _release(tmp_path / "plain", raspi=False) == {"id": "debian", "suite": "trixie"}


def test_raspberry_pi_os_takes_its_own_repository_else_debians(tmp_path):
    base = tmp_path / "apt"
    for name in ("debian-trixie-arm64", "raspios-trixie-arm64"):
        (base / name).mkdir(parents=True)
        (base / name / "Packages").write_text("Package: x\n")
    pi = {"id": "raspios", "suite": "trixie"}
    assert features.bundled_apt_repo(pi, "arm64", root=base).name == "raspios-trixie-arm64"
    shutil.rmtree(base / "raspios-trixie-arm64")                # a stick built before 2.332.24
    assert features.bundled_apt_repo(pi, "arm64", root=base).name == "debian-trixie-arm64"
