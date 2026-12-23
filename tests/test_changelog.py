"""CHANGELOG.md holds the history code comments no longer carry: every
version has its entry, newest first, and the newest is the one shipping."""
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HEADING = re.compile(r"^## (\d+\.\d+\.\d+) — (\d{4}-\d{2}-\d{2})$", re.M)


def _versions():
    return [m.group(1) for m in HEADING.finditer((REPO / "CHANGELOG.md").read_text())]


def _key(v):
    return tuple(int(x) for x in v.split("."))


def test_the_version_shipping_has_its_entry_and_it_is_first():
    current = json.loads((REPO / "src" / "oasis" / "version.json").read_text())["version"]
    assert _versions()[0] == current, f"CHANGELOG.md has no entry for {current} at the top"


def test_entries_are_newest_first_and_each_version_once():
    versions = _versions()
    assert len(versions) == len(set(versions))
    assert versions == sorted(versions, key=_key, reverse=True)


def test_every_entry_says_what_changed():
    text = (REPO / "CHANGELOG.md").read_text()
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        assert "\n### " in block, block.splitlines()[0]
