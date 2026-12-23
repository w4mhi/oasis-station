"""The package boundary: what src/oasis may import, and what nothing may import."""
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PACKAGE = REPO / "src" / "oasis"

# Third-party top-level modules the package declares (pyproject dependencies)
# or that come with them. Anything else is an undeclared dependency.
DECLARED = {"flask", "werkzeug", "gunicorn", "jinja2", "markupsafe",
            "waitress"}                     # run-portable's server (bundle.json "portable"), never a station's

# Generic names that must never be importable as top-level modules: old oasis
# loaded the same file twice under two names this way.
FORBIDDEN_BARE = {"common", "services", "scripts", "hardware", "plugins", "server", "web"}


def _imports(path):
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name
        elif isinstance(node, ast.ImportFrom):
            yield node, node.module or ""


def _python_files(root):
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def test_package_imports_are_absolute_and_declared():
    problems = []
    for path in _python_files(PACKAGE):
        for node, name in _imports(path):
            where = f"{path.relative_to(REPO)}:{node.lineno}"
            if isinstance(node, ast.ImportFrom) and node.level:
                problems.append(f"{where} relative import")
                continue
            top = name.split(".")[0]
            if top == "oasis" or top in sys.stdlib_module_names or top in DECLARED:
                continue
            if top in _system_python(path):
                continue
            problems.append(f"{where} imports undeclared module {name!r}")
    assert not problems, "\n".join(problems)


def _system_python(path):
    """The modules a plugin's own files may import because its manifest names
    them under "system_python": installed by apt for the system Python, which
    runs that plugin's daemon (the receiver's numpy). Only inside that plugin."""
    import json
    parts = path.relative_to(PACKAGE).parts
    if len(parts) < 3 or parts[0] != "plugins":
        return set()
    manifest = PACKAGE / "plugins" / parts[1] / "manifest.json"
    return set(json.loads(manifest.read_text()).get("system_python", {})) if manifest.is_file() else set()


def test_a_system_python_module_never_reaches_the_web_server():
    # A plugin's routes run inside gunicorn, on the venv, which has none of
    # them: old oasis's server failed to start over one numpy import.
    import json
    for manifest in sorted((PACKAGE / "plugins").glob("*/manifest.json")):
        m = json.loads(manifest.read_text())
        if not m.get("system_python") or not m.get("routes"):
            continue
        module = m["routes"].split(":")[0]
        code = (f"import sys; sys.modules.update({{n: None for n in {sorted(m['system_python'])!r}}}); "
                f"import {module}")
        import subprocess
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        assert r.returncode == 0, f"{module} imports a system_python module: {r.stderr[-400:]}"


def test_core_never_imports_a_feature_and_a_plugin_only_what_it_needs():
    from oasis.common import graph
    problems = []
    for path in _python_files(PACKAGE):
        parts = path.relative_to(PACKAGE).parts
        own = parts[1] if parts[0] in ("plugins", "countries") and len(parts) > 2 else None
        allowed = ({own, *graph.closure(own), *(f for o in graph.options_of(own) for f in graph.closure(o))}
                   if own else set())
        for node, name in _imports(path):
            bits = name.split(".")
            if len(bits) > 2 and bits[0] == "oasis" and bits[1] in ("plugins", "countries") and bits[2] not in allowed:
                problems.append(f"{path.relative_to(REPO)}:{node.lineno} imports {name!r}")
    assert not problems, "\n".join(problems)


def test_no_bare_generic_imports_anywhere():
    problems = []
    for root in (REPO / "src", REPO / "tests", REPO / "tools-dev"):
        for path in _python_files(root):
            for node, name in _imports(path):
                if name.split(".")[0] in FORBIDDEN_BARE:
                    problems.append(f"{path.relative_to(REPO)}:{node.lineno} imports {name!r}")
    assert not problems, "\n".join(problems)


def test_scripts_are_not_a_package():
    scripts = REPO / "src" / "scripts"
    assert not (scripts / "__init__.py").exists(), "src/scripts must never be importable"


def test_every_plugin_file_is_tracked():
    # .gitignore once listed MANIFEST.json (the release manifest at the root);
    # git on macOS matches case-insensitively, so it silently ignored every
    # plugin's manifest.json and a plugin shipped without one.
    import subprocess
    tracked = set(subprocess.run(["git", "-C", str(REPO), "ls-files", "src/oasis/plugins"],
                                 capture_output=True, text=True, check=True).stdout.split())
    for manifest in sorted((PACKAGE / "plugins").glob("*/manifest.json")):
        rel = manifest.relative_to(REPO).as_posix()
        assert rel in tracked, f"{rel} is not committed"
