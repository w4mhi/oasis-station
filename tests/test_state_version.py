"""oasis-state says which version is on disk (state.version): once, and again
only when it changed."""
import json

from oasis import __version__
from oasis.common import db, paths, version
from oasis.state import version as state_version
from oasis.state.core import State


def test_the_version_on_disk_is_read_each_time(tmp_path, monkeypatch):
    assert version.on_disk() == __version__
    (tmp_path / "version.json").write_text(json.dumps({"version": "9.9.9"}))
    monkeypatch.setattr(paths, "package_files", lambda: tmp_path)
    assert version.on_disk() == "9.9.9"
    (tmp_path / "version.json").write_text("{half a file")          # mid-deploy: the process's own
    assert version.on_disk() == __version__


def test_it_is_retained_and_said_only_when_it_changes(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    st.start()
    first = state_version.event(st)
    assert [(e["topic"], e["retained"], e["logged"], e["data"]) for e in first] == [
        ("state.version", True, False, {"version": __version__})]
    assert state_version.event(st) == []
    monkeypatch.setattr(version, "on_disk", lambda: "9.9.9")
    assert state_version.event(st)[0]["data"] == {"version": "9.9.9"}
    assert st.retained["state.version"]["data"] == {"version": "9.9.9"}
    conn.close()


def test_the_server_tells_its_own_version_from_the_one_on_disk(tmp_path, monkeypatch):
    from oasis.server.app import create_app
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(version, "on_disk", lambda: "9.9.9")
    body = create_app().test_client().get("/api/version").get_json()
    assert body["version"] == __version__ and body["disk"] == "9.9.9"
