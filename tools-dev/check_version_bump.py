#!/usr/bin/env python3
"""The ships test, enforced at commit time.

A commit that changes anything under src/ must also change
src/oasis/version.json, and the new version must be greater than the one in
HEAD. A commit that changes nothing under src/ needs no bump.

Run by the git pre-commit hook (tools-dev/install-hooks.sh). Exit status 0
allows the commit, 1 refuses it.
"""
import json
import subprocess
import sys

VERSION_PATH = "src/oasis/version.json"


def parse(version):
    return tuple(int(part) for part in version.split("."))


def verdict(staged_paths, head_version, staged_version):
    """Return None if the commit may proceed, or the reason it may not.

    staged_paths: paths changed in the commit.
    head_version: the version in HEAD, or None when there is no HEAD yet.
    staged_version: the version in the index, or None when the file is absent.
    """
    touches_src = any(p.startswith("src/") and p != VERSION_PATH for p in staged_paths)
    if not touches_src:
        return None
    if VERSION_PATH not in staged_paths:
        return f"this commit changes src/ but does not stage {VERSION_PATH}"
    if staged_version is None:
        return f"{VERSION_PATH} is missing from the commit"
    if head_version is not None and parse(staged_version) <= parse(head_version):
        return f"version {staged_version} is not greater than HEAD's {head_version}"
    return None


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _version_at(ref):
    out = _git("show", f"{ref}:{VERSION_PATH}")
    if out.returncode != 0:
        return None
    return json.loads(out.stdout)["version"]


def main():
    staged = _git("diff", "--cached", "--name-only").stdout.split()
    has_head = _git("rev-parse", "--verify", "HEAD").returncode == 0
    reason = verdict(staged, _version_at("HEAD") if has_head else None, _version_at(""))
    if reason:
        print(f"version bump required: {reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
