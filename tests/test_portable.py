"""run-portable: the server's portable mode and the first run on a stick."""
import socket
from pathlib import Path

import pytest

from oasis.cli import portable as P
from oasis.common import db, layout, userfiles
from oasis.countries.us import fcc


@pytest.fixture
def stick(tmp_path, monkeypatch):
    """A stick's release folder: portable/ for the data, user/ for the operator's files."""
    root = tmp_path / "oasis-station"
    (root / "user" / "manuals").mkdir(parents=True)
    (root / "user" / "manuals" / "radio.pdf").write_text("pdf")
    for k, v in P.environment(root / "portable", root / "user").items():
        monkeypatch.setenv(k, v)
    return root


def test_the_environment_says_portable_and_where(stick):
    env = P.environment(stick / "portable", stick / "user")
    assert env == {"OASIS_PORTABLE": "1", "OASIS_DATA_DIR": str(stick / "portable"),
                   "OASIS_USER_DIR": str(stick / "user")}
    assert "OASIS_USER_DIR" not in P.environment(stick / "portable", stick / "nothing-here")


def test_the_first_run_makes_its_data_and_records_the_country_pack(stick):
    assert P.prepare(stick / "portable") == ["us"]
    conn = db.connect(stick / "portable" / "state.db")
    assert {"base", "us"} <= set(db.installed_components(conn))
    conn.close()
    assert P.prepare(stick / "portable") == ["us"]                      # again: nothing breaks


def test_the_operators_files_are_read_from_the_stick(stick):
    assert userfiles.user_dir() == stick / "user"
    assert (userfiles.user_dir() / "manuals" / "radio.pdf").read_text() == "pdf"


def test_the_board_is_net_logger_and_the_rail_without_sysop(stick):
    P.prepare(stick / "portable")
    doc = layout.document()
    assert doc["portable"] is True
    assert [p["id"] for p in doc["panels"]] == ["netlog"] and doc["default_panel"] == "netlog"
    keys = [s["key"] for s in doc["nav"]]
    assert "sysop" not in keys and {"library", "tools"} <= set(keys)
    assert doc["service_cards"] == [] and doc["masthead"] == [] and doc["speakers"] == []


def test_a_station_board_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("OASIS_PORTABLE", raising=False)
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "data"))
    doc = layout.document()
    assert "portable" not in doc and len(doc["panels"]) > 1


def test_fcc_reads_the_sticks_copy_in_portable_only(tmp_path, monkeypatch):
    bundled = tmp_path / "bundle" / "countries" / "us" / fcc.DB_NAME
    bundled.parent.mkdir(parents=True)
    bundled.write_text("db")
    monkeypatch.setattr(fcc.paths, "install_root", lambda: tmp_path)
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OASIS_PORTABLE", "1")
    assert fcc.db_path() == bundled
    monkeypatch.delenv("OASIS_PORTABLE")
    assert fcc.db_path() == tmp_path / "data" / "downloads" / "us" / fcc.DB_NAME   # a station builds its own


def test_a_busy_port_is_seen():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not P.port_free("127.0.0.1", s.getsockname()[1])


def test_the_launchers_unpack_the_right_python_and_clean_up():
    root = Path(__file__).resolve().parent.parent
    sh = (root / "run-portable.sh").read_text()
    for target in ("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu", "x86_64-apple-darwin", "aarch64-apple-darwin"):
        assert target in sh
    assert "trap 'rm -rf \"$tmp\"' EXIT" in sh and "src/oasis/cli/portable.py" in sh
    bat = (root / "run-portable.bat").read_bytes()
    assert b"\r\n" in bat and bat.count(b"\n") == bat.count(b"\r\n")         # Windows line endings, all of them
    text = bat.decode()
    assert "x86_64-pc-windows-msvc" in text and "aarch64-pc-windows-msvc" in text and 'rmdir /s /q "%PY%"' in text
    assert "run-portable.sh" in (root / "run-portable.command").read_text()
    import json
    spec = json.loads((root / "src/oasis/configuration/core/bundle.json").read_text())["portable"]
    assert set(spec["python"]["targets"]) == {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu",
                                              "x86_64-apple-darwin", "aarch64-apple-darwin",
                                              "x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc"}
    assert all(len(h) == 64 for h in spec["python"]["targets"].values())


def test_the_sticks_folder_notes_are_not_listed_as_your_files(stick):
    (stick / "user" / "manuals" / "README.txt").write_text("Radio manuals (PDF).")
    (stick / "user" / "manuals" / "TH-D75").mkdir()
    (stick / "user" / "manuals" / "TH-D75" / "README.txt").write_text("a manual's own readme")
    names = [e["name"] for e in userfiles.listing("manuals")]
    assert names == ["TH-D75", "radio.pdf"]
    assert [e["name"] for e in userfiles.listing("manuals", "TH-D75")] == ["README.txt"]    # yours, deeper: shown
