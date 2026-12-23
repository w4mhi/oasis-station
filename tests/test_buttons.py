"""The button rules (css/buttons.css, decided 2026-10-01): every .sbtn and
.ctl-btn names exactly one role, and the old colour variants are gone.

    ok      green   commits or starts something
    cancel  red     discards, stops or removes
    close   blue    closes a box and changes nothing
    nav     white   goes somewhere, or changes only what you see
    busy    amber   moves a team on while it works there (SURVEY, 2026-11-06)

Class lists are read as tokens, never as text (a "danger" inside another word
is not a variant). A class list built with ${...} must name a role in every
branch it can take.
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"
ROLES = {"ok", "cancel", "close", "nav", "busy"}
OLD = {"primary", "danger", "info", "warn", "stop", "blue"}
BUTTON = {"sbtn", "ctl-btn"}

# class="...", cls: '...', className = '...'
CLASS_LIST = re.compile(r"""(?:class=\\?"([^"\\]*)\\?"|\bcls:\s*'([^']*)'|className\s*=\s*'([^']*)')""")
STRIP_JS = (re.compile(r"/\*.*?\*/", re.S), re.compile(r"(^|\s)//[^\n]*"))


def _files():
    for path in SRC.rglob("*"):
        if path.suffix in (".html", ".js") and "__pycache__" not in path.parts and "handbook" not in path.parts:
            yield path


def _text(path):
    text = path.read_text()
    if path.suffix == ".html":
        return re.sub(r"<!--.*?-->", "", text, flags=re.S)
    for rx in STRIP_JS:
        text = rx.sub(r"\1" if rx.groups else "", text)
    return text


def _class_lists():
    for path in _files():
        for m in CLASS_LIST.finditer(_text(path)):
            value = next(g for g in m.groups() if g is not None)
            yield path.relative_to(SRC), value


def _branches(value):
    """The token sets a class list can take: one per branch of a ${a ? 'x' : 'y'}."""
    expr = re.search(r"\$\{([^}]*)\}", value)
    if not expr:
        return [set(value.split())]
    base = set(re.sub(r"\$\{[^}]*\}", " ", value).split())
    options = re.findall(r"'([^']*)'", expr.group(1)) or [""]
    return [base | set(o.split()) for o in options]


def test_every_button_names_one_role():
    found, wrong = 0, []
    for path, value in _class_lists():
        for tokens in _branches(value):
            if not tokens & BUTTON:
                continue
            found += 1
            roles = tokens & ROLES
            if len(roles) != 1 or tokens & OLD:
                wrong.append(f"{path}: class {value!r}")
    assert found > 30, found               # the scan is reading the tree
    assert not wrong, "\n".join(wrong)


def test_the_rules_define_each_role_and_one_size():
    css = (SRC / "web" / "css" / "buttons.css").read_text()
    for role in ROLES:
        sel = rf"\.{role}" if role != "cancel" else r":is\(\.cancel, \[data-armed\]\)"   # cancel shares its rule
        assert re.search(rf":is\(\.sbtn, \.ctl-btn\){sel} \{{ color: var\(--", css), role
    rule = re.search(r"\.sbtn, \.ctl-btn \{([^}]*)\}", css).group(1)
    assert "font-size: var(--fs-small)" in rule and "font-family: var(--mono)" in rule
    for old in OLD:
        assert not re.search(rf"\.(sbtn|ctl-btn)\.{old}\b", css), old


def test_no_page_restyles_a_buttons_colour_or_size():
    # One place decides how a button looks. A page may place one (margin,
    # width, flex) but never colour or size it.
    for path in SRC.rglob("*.css"):
        if path.name in ("common.css", "buttons.css"):
            continue
        text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
        for rule in re.finditer(r"([^{}]*\.(?:sbtn|ctl-btn)[^{}]*)\{([^}]*)\}", text):
            props = {p.split(":")[0].strip() for p in rule.group(2).split(";") if ":" in p}
            assert not props & {"color", "border-color", "font-size", "font-family", "background"}, \
                f"{path.relative_to(SRC)}: {rule.group(1).strip()} sets {sorted(props)}"


def test_every_button_word_is_in_capitals():
    # One rule, not each label (the maintainer, 2026-10-23): CLEAR wherever it is.
    css = (SRC / "web" / "css" / "buttons.css").read_text()
    assert ".sbtn, .ctl-btn { text-transform: uppercase; }" in css
    common = (SRC / "web" / "css" / "common.css").read_text()
    assert "@import url('/css/buttons.css') layer(common);" in common
    # Imported into the layer: a wrapper of its own would nest it under common (common.common),
    # where common.css's own rules outrank it whatever their specificity.
    assert "@layer" not in re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_an_armed_button_is_red_whatever_its_role():
    css = (SRC / "web" / "css" / "buttons.css").read_text()
    rules = re.findall(r":is\(\.sbtn, \.ctl-btn\)(\.\w+|:is\(\.cancel, \[data-armed\]\)) \{ color: var\(--(\w+)\)", css)
    order = [sel for sel, _ in rules]
    armed = ":is(.cancel, [data-armed])"
    assert armed in order and dict(rules)[armed] == "red"
    assert order.index(armed) == len(order) - 1      # after .ok .close .nav .busy: it wins
