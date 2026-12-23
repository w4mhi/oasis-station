"""No browser dialog anywhere in the web code: a second press confirms
(js/two-press.js), a message goes on the page. A dialog blocks the page and its
event stream, and the kiosk is a touch screen (the maintainer, 2026-10-23)."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"
DIALOG = re.compile(r"(?<![\w.$])(?:window\.)?(confirm|alert|prompt)\s*\(")


def _code(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(^|\s)//[^\n]*", r"\1", text)


def test_no_confirm_alert_or_prompt():
    found = []
    for path in SRC.rglob("*.js"):
        if "vendor" in path.parts:
            continue
        for n, line in enumerate(_code(path.read_text()).split("\n"), 1):
            if DIALOG.search(line):
                found.append(f"{path.relative_to(SRC)}: {line.strip()}")
    assert not found, "\n".join(found)
