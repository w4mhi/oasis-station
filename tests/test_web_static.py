"""Static checks on everything the browser loads."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
WEB_ROOTS = [REPO / "src" / "oasis"]


def _files(*suffixes):
    out = []
    for root in WEB_ROOTS:
        for suffix in suffixes:
            out += [p for p in root.rglob(f"*{suffix}") if "__pycache__" not in p.parts]
    return sorted(out)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_js_parses():
    for path in _files(".js"):
        # .js files are ES modules; --check alone treats them as CommonJS.
        r = subprocess.run(["node", "--input-type=module", "--check"],
                           input=path.read_text(), capture_output=True, text=True)
        assert r.returncode == 0, f"{path.relative_to(REPO)}: {r.stderr}"


def test_no_emoji():
    # The Pi has no emoji font: anything at or above U+1F000 renders as a box.
    for path in _files(".html", ".js", ".css"):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            bad = [c for c in line if ord(c) >= 0x1F000]
            assert not bad, f"{path.relative_to(REPO)}:{n} emoji {bad!r}"


def test_no_curly_quotes_in_html_attributes():
    # A curly quote as an attribute delimiter silently breaks the attribute.
    pattern = re.compile(r"=\s*[“”‘’]")
    for path in _files(".html"):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            assert not pattern.search(line), f"{path.relative_to(REPO)}:{n} curly-quoted attribute"


def test_the_segmented_row_is_common_and_radio_uses_it():
    web = REPO / "src" / "oasis"
    common = (web / "web" / "css" / "common.css").read_text()
    assert ".seg {" in common and '.seg button[aria-pressed="true"]' in common
    rx = web / "plugins" / "receiver" / "web" / "panel"
    for name in ("panel.css", "panel.html", "panel.js"):
        text = (rx / name).read_text()
        assert not re.search(r"\brx-seg\b(?!-)", text), name   # the base class moved; modifiers stay


def test_the_band_plan_bar_does_not_wear_the_common_seg():
    # Band Plan loads common.css; a bar segment classed "seg" gets the choice row's border and corners.
    bp = REPO / "src" / "oasis" / "web" / "static" / "tools" / "band-plan"
    selector = re.compile(r"(?<![\w-])\.seg(?![\w-])")
    token = re.compile(r"""class=["'\\]*([^"'\\]*)""")
    for path in sorted(bp.glob("*.*")):
        if path.suffix not in (".css", ".js", ".html"):
            continue
        text = path.read_text()
        assert not selector.search(text), path.name
        for classes in token.findall(text):
            assert "seg" not in classes.split(), path.name
    assert ".bp-seg {" in (bp / "band-plan.css").read_text()
    assert 'class="bp-seg"' in (bp / "view.js").read_text()


def test_the_nudge_buttons_are_common_and_radio_and_bench_use_them():
    web = REPO / "src" / "oasis"
    common = (web / "web" / "css" / "common.css").read_text()
    assert ".nudge {" in common and ".nudge[disabled]" in common
    rx = (web / "plugins" / "receiver" / "web" / "panel" / "panel.html").read_text()
    assert rx.count('class="nudge') >= 6                                # every - / + in SIGINT is the common nudge
    radio = (web / "plugins" / "cat" / "web" / "panel" / "panel.html").read_text()
    assert radio.count('class="nudge') >= 14                            # and in RADIO
    rx_css = (web / "plugins" / "receiver" / "web" / "panel" / "panel.css").read_text()
    assert not re.search(r"^\s*\.nudge[\s:{\[]", rx_css, re.M)          # RADIO overrides it under its panel, never redefines it
    bench = (web / "plugins" / "bench" / "web" / "panel" / "panel.js").read_text()
    assert 'class="nudge bench-stepbtn"' in bench and "rx-nudge" not in bench
