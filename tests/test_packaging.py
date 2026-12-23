"""What ships is what pyproject packages: every file under src/oasis that is
not Python matches its package-data, or `pip install .` leaves it behind (the
mono font, the ICS PDFs and the root helpers were missing, found 2026-10-07)."""
import fnmatch
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PACKAGE = REPO / "src" / "oasis"


def test_every_shipped_file_is_package_data():
    with open(REPO / "pyproject.toml", "rb") as f:
        globs = tomllib.load(f)["tool"]["setuptools"]["package-data"]["oasis"]
    names = [g.removeprefix("**/") for g in globs]
    missing = [str(p.relative_to(PACKAGE)) for p in PACKAGE.rglob("*")
               if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".py"
               and not any(fnmatch.fnmatch(p.name, n) for n in names)]
    assert missing == []
