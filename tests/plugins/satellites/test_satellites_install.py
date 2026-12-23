"""Installing the satellites plugin (plugins/satellites/install.py): the
predictor's unit and the roster, kept, from the bundle, or downloaded."""
import pytest

from oasis.common import paths
from oasis.plugins.satellites import install, roster

AO7 = {"norad": 7530, "name": "OSCAR 7", "l1": "1 07530U 74089B   26278.26412103 -.00000040  00000+0  37435-4 0  9997",
       "l2": "2 07530 101.9911 292.6591 0011944 281.6714 141.1733 12.53699853374310"}


class Ctx:
    dry_run = False
    manifest = {"apt": ["python3-sgp4"]}

    def __init__(self, payload=None):
        self.payload = payload or {"user": "op"}
        self.files, self.removed, self.ran, self.steps, self.apt = {}, [], [], [], 0

    def apt_install(self):
        self.apt += 1

    def step(self, text, ok=True, error=None):
        self.steps.append((text, ok))

    def log(self, text):
        pass

    def run(self, *args, check=True):
        self.ran.append(args)

    def write_root_file(self, path, text):
        self.files[path] = text

    def remove_file(self, path):
        self.removed.append(path)


@pytest.fixture
def where(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(paths, "install_root", lambda: tmp_path)
    monkeypatch.setattr(roster, "fetch", lambda log=None: pytest.fail("no network in this test"))
    return tmp_path


def test_the_predictor_runs_as_the_operator_and_never_restarts_itself(where):
    text = install.unit("op", "/home/op/oasis-station", "/home/op/oasis-station/data")
    assert "User=op" in text and "-m oasis.plugins.satellites" in text and "OASIS_DATA_DIR=" in text
    assert "Restart=" not in text and "[Install]" not in text


def test_the_bundled_roster_is_copied_then_kept(where):
    roster.save({"count": 1, "satellites": [AO7]}, where / "bundle" / "plugins" / "satellites" / "roster.json")
    ctx = Ctx()
    install.install(ctx)
    assert roster.load(where / "data" / "satellites" / "roster.json")["count"] == 1
    assert ctx.apt == 1 and f"/etc/systemd/system/{install.UNIT}" in ctx.files
    assert ("chown", "-R", "op:", str(where / "data" / "satellites")) in ctx.ran
    again = Ctx()
    install.install(again)
    assert any("present" in s for s, _ in again.steps)


def test_refresh_downloads_and_an_empty_answer_fails(where, monkeypatch):
    roster.save({"count": 1, "satellites": [AO7]}, where / "data" / "satellites" / "roster.json")
    monkeypatch.setattr(roster, "fetch", lambda log=None: {"built_at": "x", "count": 2, "satellites": [AO7, AO7]})
    ctx = Ctx({"user": "op", "refresh": True})
    install.install(ctx)
    assert roster.load(where / "data" / "satellites" / "roster.json")["count"] == 2 and ctx.apt == 0
    monkeypatch.setattr(roster, "fetch", lambda log=None: {"built_at": "x", "count": 0, "satellites": []})
    with pytest.raises(RuntimeError):
        install.install(Ctx({"user": "op", "refresh": True}))
    assert roster.load(where / "data" / "satellites" / "roster.json")["count"] == 2     # the old one stays


def test_remove_keeps_the_roster(where):
    ctx = Ctx()
    install.remove(ctx)
    assert ctx.removed == [f"/etc/systemd/system/{install.UNIT}"]
