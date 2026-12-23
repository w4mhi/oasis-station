"""The operator's own files under data/user/, in a few named roots.

Nothing outside these roots can be listed or read. Old oasis browsed its whole
install tree, configuration included; oasis browses only what belongs to the
operator. Every path is resolved and checked against its root, so `..`,
absolute paths and symlinks that point outside are all refused.
"""
import os
from pathlib import Path

from oasis.common import paths, portable, texts

ROOTS = ("forms", "chirp", "manuals", "radio-cards", "overlays", "reports")    # core's; installed features add theirs (manifest "roots")

# The kinds of form the form store accepts. A country pack adds its own (the US
# pack adds the ICS forms); a kind not listed here can never name a folder.
FORM_KINDS = {"net-log"}           # core's; installed features add theirs (manifest "forms")
FORM_EXTS = (".json", ".csv")
HIDDEN_PREFIXES = (".",)


class Refused(texts.CodedError):
    """A root, kind, path or filename that is not allowed."""


def user_dir():
    """data/user/; run-portable reads the stick's user/ in place (OASIS_USER_DIR)."""
    override = os.environ.get("OASIS_USER_DIR")
    return Path(override) if override else paths.data_dir() / "user"


def form_kinds():
    """The kinds of form that can be saved: core's, and those of every
    installed feature that declares some (the US pack: the ICS forms)."""
    from oasis.common import features        # features -> db -> station: import late
    installed = features.installed_now()
    return FORM_KINDS | {k for m in features.manifests().values() if m["id"] in installed
                         for k in m.get("forms", [])}


def roots():
    """The named roots: core's, and those of every installed feature that
    declares some (the US pack: repeaterbook)."""
    from oasis.common import features        # features -> db -> station: import late
    installed = features.installed_now()
    return ROOTS + tuple(r for m in features.manifests().values() if m["id"] in installed
                         for r in m.get("roots", []))


def every_root():
    """Core's areas and every shipped feature's, installed or not (the stick's user/)."""
    from oasis.common import features
    return ROOTS + tuple(r for m in features.manifests().values() for r in m.get("roots", []) if r not in ROOTS)


def root_dir(root):
    if root not in roots():
        raise Refused("files.unknown_root", name=root)
    return user_dir() / root


def resolve(root, rel):
    """The absolute path for rel inside root, or Refused."""
    base = root_dir(root).resolve()
    target = (base / (rel or "").lstrip("/")).resolve()
    if target != base and base not in target.parents:
        raise Refused("files.escapes_root")
    return target


def listing(root, rel=""):
    target = resolve(root, rel)
    if not target.is_dir():
        if target == root_dir(root).resolve():
            return []           # a root nobody has written to yet is simply empty
        raise FileNotFoundError(rel)
    entries = []
    # run-portable reads the stick's user/ in place: its folders' README.txt (the
    # builder's "what goes here", which install never copies) is not a file of yours.
    stick_note = portable.on() and target == root_dir(root).resolve()
    for child in target.iterdir():
        if child.name.startswith(HIDDEN_PREFIXES) or (stick_note and child.name == "README.txt"):
            continue
        st = child.stat()
        is_dir = child.is_dir()
        entries.append({"name": child.name, "type": "dir" if is_dir else "file",
                        "size": None if is_dir else st.st_size, "modified": int(st.st_mtime)})
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
    return entries


def form_dir(kind):
    if kind not in form_kinds():
        raise Refused("files.unknown_kind", name=kind)
    return root_dir("forms") / kind


def _check_filename(name):
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name.startswith(".") or not name.endswith(FORM_EXTS):
        raise Refused("files.bad_filename")
    return name


def save_form(kind, filename, content):
    folder = form_dir(kind)
    name = _check_filename(filename)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{name}.tmp"
    tmp.write_text(content if isinstance(content, str) else "", encoding="utf-8")
    tmp.replace(folder / name)
    return f"forms/{kind}/{name}"


def save_file(root, filename, content):
    """Write one file at the top of a root (a .json or .csv), atomically.
    Returns its path relative to the user folder."""
    folder = root_dir(root)
    name = _check_filename(filename)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{name}.tmp"
    tmp.write_text(content if isinstance(content, str) else "", encoding="utf-8")
    tmp.replace(folder / name)
    return f"{root}/{name}"


def list_forms(kind, ext="json"):
    folder = form_dir(kind)
    wanted = "." + str(ext or "json").strip().lstrip(".").lower()
    if wanted not in FORM_EXTS:
        raise Refused("files.unknown_extension", name=ext)
    if not folder.is_dir():
        return []
    files = []
    for f in folder.iterdir():
        if f.name.endswith(wanted) and not f.name.startswith("."):
            st = f.stat()
            files.append({"name": f.name, "size": st.st_size, "mtime": int(st.st_mtime)})
    files.sort(key=lambda f: f["mtime"], reverse=True)
    return files


def form_path(kind, filename):
    path = form_dir(kind) / _check_filename(filename)
    if not path.is_file():
        raise FileNotFoundError(filename)
    return path
