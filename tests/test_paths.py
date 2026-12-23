from pathlib import Path

import pytest

from oasis.common import paths

REPO = Path(__file__).resolve().parent.parent


def test_install_root_is_the_folder_holding_src():
    assert paths.install_root() == REPO


def test_data_dir_defaults_next_to_src(monkeypatch):
    monkeypatch.delenv(paths.DATA_DIR_ENV, raising=False)
    assert paths.data_dir() == REPO / "data"


def test_data_dir_override(monkeypatch, tmp_path):
    monkeypatch.setenv(paths.DATA_DIR_ENV, str(tmp_path))
    assert paths.data_dir() == tmp_path
    assert paths.state_db_path() == tmp_path / "state.db"


def test_shipped_dirs_are_inside_the_package():
    package = REPO / "src" / "oasis"
    assert paths.web_root() == package / "web"
    assert paths.configuration_dir() == package / "configuration"
    assert paths.config("core", "hardware.json") == package / "configuration" / "core" / "hardware.json"


def test_data_dir_is_never_inside_src(monkeypatch):
    monkeypatch.delenv(paths.DATA_DIR_ENV, raising=False)
    with pytest.raises(ValueError):
        paths.data_dir().relative_to(REPO / "src")
