"""MANIFEST.json: every shipped file with its SHA-256.

Built by src/scripts/create-oasis-offline when it writes a release to the USB
stick; checked by install before it changes anything. It catches a copy that
stopped halfway (a file missing or different) and a new version copied over an
old one (files no release ships, left behind).

Never checked: the operator's data and the build caches.
"""
import hashlib
import json
from pathlib import Path

NAME = "MANIFEST.json"
SKIP_TOP = {"data", "downloads", "backup", "user", "portable", ".git", ".venv", "specs", NAME}
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".DS_Store"}


def _skipped(rel):
    parts = rel.parts
    return (parts[0] in SKIP_TOP or parts[0].startswith("data.old-")
            or any(p in SKIP_PARTS or p.endswith(".egg-info") for p in parts))


def shipped_files(root):
    root = Path(root)
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and not path.is_symlink() and not _skipped(rel):
            yield rel


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build(root, version):
    root = Path(root)
    return {"version": version,
            "files": {rel.as_posix(): sha256(root / rel) for rel in shipped_files(root)}}


def write(root, version):
    doc = build(root, version)
    (Path(root) / NAME).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return doc


def verify(root, each=None):
    """(missing, altered, extra): lists of relative paths. Raises FileNotFoundError
    when the tree carries no manifest at all. each(nbytes): told of every file read."""
    root = Path(root)
    doc = json.loads((root / NAME).read_text())
    expected = doc["files"]
    missing, altered = [], []
    for rel, digest in expected.items():
        path = root / rel
        if not path.is_file():
            missing.append(rel)
        elif sha256(path) != digest:
            altered.append(rel)
        if each:
            each(path.stat().st_size if path.is_file() else 0)
    extra = [rel.as_posix() for rel in shipped_files(root) if rel.as_posix() not in expected]
    return missing, altered, extra
