"""DIAG's STATION view, the parts that only read and reckon: VERIFY (is the
installed tree what was released, may OASIS still do what it needs to) and
STORAGE (what holds the disk). Nothing here changes anything.
"""
import os
import re
from pathlib import Path

from oasis.common import manifest

PLACEHOLDER = re.compile(r"@[A-Z_]+@")


# -- VERIFY: the tree ------------------------------------------------------------------

def tree(root):
    """{"available", "files", "version", "missing", "altered", "extra"}: the tree
    against its MANIFEST.json. available False: a development checkout has none."""
    root = Path(root)
    try:
        missing, altered, extra = manifest.verify(root)
    except (OSError, ValueError, KeyError):
        return {"available": False, "files": 0, "version": None, "missing": [], "altered": [], "extra": []}
    doc = manifest.json.loads((root / manifest.NAME).read_text())

    def found(rels):
        return [{"path": rel, "mtime": _mtime(root / rel)} for rel in sorted(rels)]
    return {"available": True, "files": len(doc["files"]), "version": doc.get("version"),
            "missing": [{"path": rel, "mtime": None} for rel in sorted(missing)],
            "altered": found(altered), "extra": found(extra)}


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


# -- VERIFY: the grants ----------------------------------------------------------------

def not_granted(listing, commands):
    """The commands `sudo -l` does not list. listing: its output, None when it
    could not be asked. A command is matched whole: `start x` is not `restart x`,
    and `oasis-rmsgw` is not `oasis-rmsgw-aci`."""
    if listing is None:
        return list(commands)
    flat = " ".join(listing.split())
    return [c for c in commands if not re.search(r"(?<![\w/-])" + re.escape(c) + r"(?![\w@.-])", flat)]


def same_copy(source, copy):
    """Is a helper's root-owned copy the one the tree would lay down now? A line
    install fills in (@SETTINGS@) may differ; nothing else."""
    a, b = source.splitlines(), copy.splitlines()
    return len(a) == len(b) and all(x == y or PLACEHOLDER.search(x) for x, y in zip(a, b))


# -- STORAGE ---------------------------------------------------------------------------

def du(path):
    """(bytes on disk, partial): a file's or a folder's, links not followed.
    partial: something under it could not be read, so it holds more than this."""
    path = str(path)
    try:
        st = os.lstat(path)
    except OSError:
        return 0, False
    total, partial, stack = st.st_blocks * 512, False, []
    if os.path.isdir(path) and not os.path.islink(path):
        stack.append(path)
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            partial = True
            continue
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                partial = True
                continue
            total += st.st_blocks * 512
            if entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
    return total, partial


def stem(name):
    """state.db-wal and state.db-shm are state.db's."""
    return re.sub(r"-(wal|shm)$", "", name)


def lamps(size, of, n=10):
    """How many of n lamps a size lights against a budget or the largest row; one for anything at all."""
    if not size or not of:
        return 0
    return max(1, min(n, round(n * size / of)))
