"""The root-owned copy of the code the installer worker runs (decided
2026-10-21, item 5's option 2). Root runs nothing from the operator's tree:
anything running as the operator could otherwise edit it and queue a job.

    /opt/oasis-station/<version>/src         the copy, root-owned, written by install.sh
    /opt/oasis-station/<version>/bundle-apt.json
                                             {repository: sha256 of its Packages}
    /opt/oasis-station/current -> <version>
    /etc/oasis/operator                      the operator's name: every job's user

Only `bash install.sh` (or `--sync`, the copy alone) writes them. The
worker refuses every job while it runs from anywhere else or the copy is not the
tree's version (SYNC NEEDED in Setup). Stdlib only: oasis-web reads it too.
"""
import hashlib
import json
from pathlib import Path

BASE = Path("/opt/oasis-station")
CURRENT = BASE / "current"
OPERATOR_FILE = Path("/etc/oasis/operator")
BUNDLE_PINS = "bundle-apt.json"
KEEP = 2                                     # the current version and the one before


def version_of(src):
    """The version in a src/ folder, or None."""
    try:
        return json.loads((Path(src) / "oasis" / "version.json").read_text())["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def copy_version(base=BASE):
    return version_of(Path(base) / "current" / "src")


def sync_needed(tree_src, base=BASE):
    """True while the copy is missing or another version than the tree's."""
    return copy_version(base) != version_of(tree_src)


def running_from_copy(package_file, base=BASE):
    """True when this package is the copy's (the worker's own __file__)."""
    try:
        return Path(package_file).resolve().is_relative_to(Path(base).resolve())
    except OSError:
        return False


def operator(path=OPERATOR_FILE):
    """The operator's name, written by install.sh; None without it."""
    try:
        name = Path(path).read_text().strip()
    except OSError:
        return None
    return name if name and name.replace("-", "").replace("_", "").replace(".", "").isalnum() else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def bundle_pins(apt_dir):
    """{repository: sha256 of its Packages} for each bundle/apt repository in a tree."""
    out = {}
    for packages in sorted(Path(apt_dir).glob("*/Packages")):
        out[packages.parent.name] = sha256(packages)
    return out


def pinned(repo, base=BASE):
    """Whether a bundle repository's Packages is the one install.sh saw."""
    try:
        pins = json.loads((Path(base) / "current" / BUNDLE_PINS).read_text())
    except (OSError, ValueError):
        return False
    want = pins.get(Path(repo).name) if isinstance(pins, dict) else None
    try:
        return bool(want) and sha256(Path(repo) / "Packages") == want
    except OSError:
        return False


def stale(base=BASE, keep=KEEP):
    """The versions to remove: all but the newest `keep` (current among them)."""
    base = Path(base)
    try:
        current = (base / "current").resolve().name
        versions = [p for p in base.iterdir() if p.is_dir() and not p.is_symlink() and p.name != "current"]
    except OSError:
        return []
    def key(p):
        try:
            return tuple(int(x) for x in p.name.split("."))
        except ValueError:
            return (-1,)
    ordered = sorted(versions, key=key, reverse=True)
    kept = {current, *(p.name for p in ordered[:keep])}
    return [p for p in ordered if p.name not in kept]


def _files(src):
    src = Path(src)
    return {str(p.relative_to(src)): p for p in src.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts}


def compare(tree_src, base=BASE):
    """The copy against the tree: [path in the copy] of each file that differs or is
    missing on one side; None when there is no copy at all."""
    copy_src = Path(base) / "current" / "src"
    if not copy_src.is_dir():
        return None
    tree, copy = _files(tree_src), _files(copy_src)
    out = []
    for rel in sorted(set(tree) | set(copy)):
        a, b = tree.get(rel), copy.get(rel)
        try:
            if a is None or b is None or a.stat().st_size != b.stat().st_size or sha256(a) != sha256(b):
                out.append(str(copy_src / rel))
        except OSError:
            out.append(str(copy_src / rel))
    return out
