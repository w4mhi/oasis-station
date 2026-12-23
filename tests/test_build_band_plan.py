"""tools-dev/build-band-plan: the US plan the US pack ships is built at
development time, and the file shipped is what the committed sources build."""
import importlib.machinery
import importlib.util
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools-dev" / "build-band-plan"
SHIPPED = REPO / "src" / "oasis" / "configuration" / "us" / "band-plans" / "us-fcc.json"


def _script():
    loader = importlib.machinery.SourceFileLoader("build_band_plan", str(SCRIPT))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("build_band_plan", loader))
    loader.exec_module(mod)
    return mod


def _body(plan):
    return {k: v for k, v in plan.items() if k != "built_at"}


def test_the_shipped_plan_is_what_the_committed_sources_build(tmp_path):
    # Edit a source and forget to rebuild, and this fails: run tools-dev/build-band-plan.
    out = tmp_path / "us-fcc.json"
    assert _script().main(["--out", str(out)]) == 0
    assert _body(json.loads(out.read_text())) == _body(json.loads(SHIPPED.read_text()))


def test_a_broken_source_writes_nothing(tmp_path):
    sources = tmp_path / "sources"
    shutil.copytree(REPO / "tools-dev" / "bandplan_build" / "sources", sources)
    (sources / "us-amateur.json").write_text("{")
    out = tmp_path / "us-fcc.json"
    assert _script().main(["--sources", str(sources), "--out", str(out)]) == 2 and not out.exists()


def test_a_fetch_that_fails_writes_nothing_and_the_snapshot_needs_a_fetch(tmp_path):
    out = tmp_path / "us-fcc.json"

    def offline(timeout):
        raise OSError("no network")
    assert _script().main(["--fetch", "--out", str(out)], fetch=offline) == 2 and not out.exists()
    assert _script().main(["--update-snapshot", "--out", str(out)]) == 2
