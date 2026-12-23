"""configuration/ (decided 2026-10-06): every static JSON the station ships, one
subfolder per owner (core, or a feature's id), read only by its owner; each
owner's words in its languages/ (texts.py assembles them all) and what it says
aloud in its announcements.json (announcements.py does). The one exception
is a feature's manifest.json: the loader finds a feature by its folder."""
import re
from pathlib import Path

from oasis.common import features, paths

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"
READ = re.compile(r"""\bpaths\.config\(\s*["']([a-z0-9_]+)["']""")


def _owner_of(path):
    """core, or the feature a source file belongs to."""
    parts = path.relative_to(SRC).parts
    return parts[1] if parts[0] in ("plugins", "countries") else "core"


def test_every_static_json_is_in_configuration():
    stray = []
    for p in SRC.rglob("*.json"):
        rel = p.relative_to(SRC)
        if rel.parts[0] == "configuration" or p.name == "manifest.json" or rel == Path("version.json"):
            continue
        stray.append(str(rel))
    assert not stray, stray


def test_each_subfolder_is_core_or_a_shipped_feature():
    owners = {p.name for p in paths.configuration_dir().iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert "core" in owners
    assert owners - {"core"} <= set(features.manifests()), owners - {"core"} - set(features.manifests())


def test_only_the_owner_reads_its_subfolder():
    found, wrong = 0, []
    for p in SRC.rglob("*.py"):
        for owner in READ.findall(p.read_text()):
            found += 1
            if owner != _owner_of(p):
                wrong.append(f"{p.relative_to(SRC)} reads configuration/{owner}/")
    assert found >= 7                       # the scan is reading the tree
    assert not wrong, wrong


def test_nothing_serves_the_folder():
    assert paths.configuration_dir() not in paths.web_root().parents
    assert not (paths.web_root() / "configuration").exists()
