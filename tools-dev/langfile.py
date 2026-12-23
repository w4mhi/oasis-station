"""Edit a language file: add or replace keys, keep the file sorted.

    python3 tools-dev/langfile.py <file.json> < keys.json

The meta keys (_name, _plural, _comment) stay first; every other key is sorted,
so a file reads in groups (forms.*, layout.*, netlog.*, ...) and a diff shows
only what changed.
"""
import json
import sys
from pathlib import Path


def write(path, doc):
    meta = {k: doc[k] for k in ("_name", "_plural", "_complete", "_comment") if k in doc}
    keys = {k: doc[k] for k in sorted(doc) if not k.startswith("_")}
    Path(path).write_text(json.dumps({**meta, **keys}, indent=2, ensure_ascii=False) + "\n")


def main():
    path = Path(sys.argv[1])
    doc = json.loads(path.read_text()) if path.exists() else {}
    doc.update(json.load(sys.stdin))
    write(path, doc)


if __name__ == "__main__":
    main()
