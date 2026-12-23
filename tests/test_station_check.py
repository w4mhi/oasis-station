"""DIAG's STATION view, the reckoning: the tree, the grants, the disk."""
import os

from oasis.common import manifest, station_check


def test_the_tree_against_its_manifest(tmp_path):
    (tmp_path / "src").mkdir()
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / "src" / name).write_text(name)
    assert station_check.tree(tmp_path)["available"] is False          # a development checkout
    manifest.write(tmp_path, "2.0.0")
    clean = station_check.tree(tmp_path)
    assert (clean["available"], clean["files"], clean["version"]) == (True, 3, "2.0.0")
    assert clean["missing"] == clean["altered"] == clean["extra"] == []
    (tmp_path / "src" / "a.py").unlink()
    (tmp_path / "src" / "b.py").write_text("edited")
    (tmp_path / "src" / "old.py").write_text("left behind")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "state.db").write_text("never checked")
    found = station_check.tree(tmp_path)
    assert [f["path"] for f in found["missing"]] == ["src/a.py"] and found["missing"][0]["mtime"] is None
    assert [f["path"] for f in found["altered"]] == ["src/b.py"] and found["altered"][0]["mtime"]
    assert [f["path"] for f in found["extra"]] == ["src/old.py"]


# One line, as `sudo -n -l` prints it on .46 (2026-10-13).
LISTING = """User op may run the following commands on host:
    (ALL : ALL) ALL
    (root) NOPASSWD: /usr/bin/systemctl restart oasis-rmsgw-aci.timer, /usr/bin/systemctl start oasis-kissbridge@0.service,
        /usr/bin/systemctl reboot, /usr/local/libexec/oasis/adsb-configure *, /usr/local/libexec/oasis/winlink-audio-store ""
"""


def test_a_grant_is_matched_whole():
    asked = ["/usr/bin/systemctl restart oasis-rmsgw-aci.timer", "/usr/bin/systemctl start oasis-rmsgw-aci.timer",
             "/usr/bin/systemctl restart oasis-rmsgw", "/usr/bin/systemctl start oasis-kissbridge@0.service",
             "/usr/bin/systemctl start oasis-kissbridge", "/usr/bin/systemctl reboot",
             "/usr/local/libexec/oasis/adsb-configure", "/usr/local/libexec/oasis/adsb",
             "/usr/local/libexec/oasis/winlink-audio-store"]
    assert station_check.not_granted(LISTING, asked) == [
        "/usr/bin/systemctl start oasis-rmsgw-aci.timer", "/usr/bin/systemctl restart oasis-rmsgw",
        "/usr/bin/systemctl start oasis-kissbridge", "/usr/local/libexec/oasis/adsb"]
    assert station_check.not_granted(None, asked) == asked              # sudo could not be asked


def test_a_helpers_copy_may_differ_only_where_install_fills_in():
    source = 'A = 1\nSETTINGS = "@SETTINGS@"\nB = 2\n'
    assert station_check.same_copy(source, 'A = 1\nSETTINGS = "/home/op/data/x.json"\nB = 2\n')
    assert not station_check.same_copy(source, 'A = 1\nSETTINGS = "/home/op/data/x.json"\nB = 3\n')
    assert not station_check.same_copy(source, 'A = 1\nSETTINGS = "x"\n')


def test_du_counts_what_is_on_disk_and_follows_no_link(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "big").write_bytes(b"x" * 100_000)
    (tmp_path / "outside").write_bytes(b"x" * 500_000)
    os.symlink(tmp_path / "outside", tmp_path / "a" / "link")
    size, partial = station_check.du(tmp_path / "a")
    assert 100_000 <= size < 300_000 and partial is False
    assert station_check.du(tmp_path / "nothing") == (0, False)
    assert station_check.stem("state.db-wal") == "state.db" and station_check.stem("traffic.db") == "traffic.db"


def test_lamps_light_one_for_anything_at_all():
    assert [station_check.lamps(n, 100) for n in (0, 1, 49, 100, 250)] == [0, 1, 5, 10, 10]
    assert station_check.lamps(5, 0) == 0
