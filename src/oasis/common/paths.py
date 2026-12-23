"""Where oasis's files are.

Two kinds of location, and they never mix:

- SHIPPED files (web pages, configuration) are read through the package with
  importlib.resources, never by walking up from some other file.
- RUNTIME data (state.db, user files, downloads) lives in the data directory,
  which is never inside src/. It is OASIS_DATA_DIR when set, otherwise data/
  next to src/ in the install root (~/oasis-station on a Pi, the checkout in
  development).
"""
import os
from importlib import resources
from pathlib import Path

DATA_DIR_ENV = "OASIS_DATA_DIR"
INSTALL_ROOT_ENV = "OASIS_INSTALL_ROOT"      # the root worker runs a copy in /opt: units still name this tree


def package_files():
    """The shipped package as a Traversable (importlib.resources)."""
    return resources.files("oasis")


def web_root():
    """The only directory the web server serves files from."""
    return Path(str(package_files() / "web"))


def configuration_dir():
    """configuration/: static JSON, shipped and read-only, one subfolder per owner
    (core, or a feature's id). Nothing writes it; nothing serves it as a folder."""
    return Path(str(package_files() / "configuration"))


def config(owner, *parts):
    """A file in its owner's subfolder: config("core", "hardware.json"). Only the
    owner reads its subfolder (tests/test_configuration.py)."""
    return configuration_dir().joinpath(owner, *parts)



def install_root():
    """The folder that holds src/ (and data/).

    oasis is installed editable from its own folder, so the package sits at
    <root>/src/oasis. Anything else is not a layout oasis creates, and is
    refused rather than guessed at.
    """
    override = os.environ.get(INSTALL_ROOT_ENV)
    if override:
        return Path(override)
    package = Path(str(package_files())).resolve()
    if package.parent.name != "src":
        raise RuntimeError(
            f"oasis is not installed from an oasis-station folder ({package}); "
            f"set {DATA_DIR_ENV} to say where its data lives")
    return package.parent.parent


def data_dir():
    """The runtime data directory. Not created here: install creates it."""
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override)
    return install_root() / "data"


def state_db_path():
    return data_dir() / "state.db"
