"""A feature's CSS overrides the common sheets; it never repeats them (the
maintainer, 2026-10-12: "it will overwrite, but no duplication").

Two things are held:

- a feature's rule does not restate, value for value, a declaration that a core
  rule (css/common.css, layout.css, cards.css) already gives the same elements:
  the same selector, or one ending in it. A grouped rule counts only when every
  selector in it repeats the core;
- nobody keeps a copy of the consoles' parts (common.css, con-*): a feature
  wears the shared class and adds only what is its own.

Read statically: a media or container query is looked through, so a value
restated on purpose inside one is named in ALLOWED with its reason.
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"
CORE = [SRC / "web" / "css" / name for name in ("common.css", "buttons.css", "layout.css", "cards.css")]
SKIP = {"handbook", "vendor", "patui"}

# (sheet, selector, property): a repeat that is not one.
ALLOWED = {
    # Not a repeat of `th`: it is what keeps every head of BENCH's tables the same grey,
    # the A and B heads included (the maintainer, 2026-10-12: chosen for contrast).
    ("plugins/bench/web/panel/panel.css", ".bench .bench-table th", "color"),
}


def _rules(path):
    """[(selectors, {property: value})] of every leaf rule; @layer, @media, @container and @supports are walked through."""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    out = []

    def walk(a, b):
        i = a
        while i < b:
            j = text.find("{", i, b)
            if j < 0:
                return
            depth, e = 0, j
            while e < b:
                depth += {"{": 1, "}": -1}.get(text[e], 0)
                if depth == 0:
                    break
                e += 1
            start = max(text.rfind(";", i, j), text.rfind("}", i, j), i - 1) + 1
            head, body = text[start:j].strip(), text[j + 1:e]
            if head.startswith("@"):
                if re.match(r"@(layer|media|container|supports)", head):
                    walk(j + 1, e)
            elif "{" not in body:
                sels = [re.sub(r"\s+", " ", s.strip()) for s in re.split(r",(?![^()]*\))", head) if s.strip()]
                decl = {m.group(1): re.sub(r"\s+", " ", m.group(2).strip())
                        for m in re.finditer(r"([\w-]+)\s*:\s*([^;{}]+?)\s*(?:;|$)", body)}
                if sels and decl:
                    out.append((sels, decl))
            i = e + 1

    walk(0, len(text))
    return out


def _feature_sheets():
    for path in sorted(SRC.rglob("*.css")):
        if path not in CORE and path.parent != CORE[0].parent and not SKIP & set(path.parts):
            yield path


def _core():
    core = {}
    for path in CORE:
        for sels, decl in _rules(path):
            for sel in sels:
                core.setdefault(sel, {}).update(decl)
    return core


def test_there_are_sheets_and_core_rules_to_compare():
    assert len(list(_feature_sheets())) > 25
    assert len(_core()) > 400


def test_a_feature_does_not_repeat_a_core_declaration():
    core = _core()

    def base(sel):
        found = [c for c in core if c != "body" and (c == sel or sel.endswith(" " + c))]
        return max(found, key=len) if found else None

    repeats = []
    for path in _feature_sheets():
        name = str(path.relative_to(SRC))
        for sels, decl in _rules(path):
            bases = [base(sel) for sel in sels]
            if not all(bases):
                continue
            for prop, value in decl.items():
                if all(core[b].get(prop) == value for b in bases) and (name, ", ".join(sels), prop) not in ALLOWED:
                    repeats.append(f"{name}: `{', '.join(sels)}` repeats {prop}: {value} (core `{bases[0]}`)")
    assert not repeats, "\n".join(repeats)


def test_nobody_copies_the_consoles_parts():
    # con-cell-ctl is left out: "a centred row" is four declarations any sheet may need.
    parts = {sel: decl for sels, decl in _rules(CORE[0]) for sel in sels
             if ".con-" in sel and len(decl) >= 4 and sel != ".con-cell-ctl"}
    assert len(parts) >= 6, sorted(parts)
    copies = []
    for path in _feature_sheets():
        for sels, decl in _rules(path):
            for part, shared in parts.items():
                if all(decl.get(prop) == value for prop, value in shared.items()):
                    copies.append(f"{path.relative_to(SRC)}: `{', '.join(sels)}` is `{part}` again")
    assert not copies, "\n".join(copies)
