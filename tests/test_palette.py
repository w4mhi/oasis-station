"""One green, one amber, one red, one blue (decided 2026-10-01). css/common.css
defines them, and no page writes one of them out as a literal. Colours for
other purposes (a data series, a radio brand) are decided where they are
needed and are not checked. The handbook is left out: it will be rewritten."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "src" / "oasis" / "web"
FOUR = ("green", "amber", "red", "blue")


def _palette(css):
    return {n: re.search(rf"--{n}:\s*(#[0-9a-fA-F]{{6}})", css).group(1).lower() for n in FOUR}


def test_the_one_green():
    assert _palette((WEB / "css" / "common.css").read_text())["green"] == "#00d98b"


def test_no_dim_shade_is_a_value_of_its_own():
    css = (WEB / "css" / "common.css").read_text()
    for name in ("green-dim", "amber-dim"):
        assert re.search(rf"--{name}:\s*color-mix\(in srgb, var\(--", css), name
    assert "--accent-dim" not in css and "--blue-dim" not in css
    assert re.search(r"--accent:\s*var\(--green\)", css)


def test_no_page_writes_a_status_colour_as_a_literal():
    common = _palette((WEB / "css" / "common.css").read_text())
    hexes = {v[1:] for v in common.values()}
    rgbs = {",".join(str(int(v[i:i + 2], 16)) for i in (1, 3, 5)) for v in common.values()}
    # Brands and series are other purposes: their own variables, decided there.
    allowed = re.compile(r"--(brand-[a-z]+|cardaccent|src-[a-z-]+)\s*:")
    found = []
    for path in WEB.rglob("*"):
        if path.suffix not in (".css", ".html", ".js") or "handbook" in path.parts:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if allowed.search(line) or re.match(r"\s*--(green|amber|red|blue):", line):
                continue
            low = line.lower()
            if any(re.search(rf"#{h}(?:[0-9a-f]{{2}})?\b", low) for h in hexes) \
                    or any(rgb in low.replace(" ", "") for rgb in rgbs):
                found.append(f"{path.relative_to(WEB)}:{n}: {line.strip()[:90]}")
    assert not found, "\n".join(found)
