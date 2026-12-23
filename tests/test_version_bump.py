"""The ships test: src/ changes require a version bump in the same commit."""
import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_version_bump", REPO / "tools-dev" / "check_version_bump.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

V = check.VERSION_PATH


def test_change_outside_src_needs_no_bump():
    assert check.verdict(["README.md", "tests/test_x.py"], "2.0.0", "2.0.0") is None


def test_change_in_src_without_version_is_refused():
    assert check.verdict(["src/oasis/common/db.py"], "2.0.0", "2.0.0")


def test_change_in_src_with_bump_is_allowed():
    assert check.verdict(["src/oasis/common/db.py", V], "2.0.0", "2.0.1") is None


def test_version_must_increase():
    assert check.verdict(["src/oasis/common/db.py", V], "2.0.1", "2.0.1")
    assert check.verdict(["src/oasis/common/db.py", V], "2.1.0", "2.0.9")


def test_first_commit_has_no_head():
    assert check.verdict(["src/oasis/__init__.py", V], None, "2.0.0") is None


def test_version_file_is_the_package_version():
    import oasis
    data = json.loads((REPO / V).read_text())
    assert oasis.__version__ == data["version"]
