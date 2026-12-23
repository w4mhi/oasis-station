"""The bench plugin as a node: what it needs, installs and promises."""
import re
from pathlib import Path

from oasis.common import features, graph
from oasis.plugins.bench import install

BENCH = Path(features.folder("bench"))


def test_it_needs_an_sdr_and_brings_its_decoder():
    m = features.manifest("bench")
    assert m["needs"] == ["sdr", "radio"] and set(m["apt"]) == {"rtl-sdr", "direwolf"}   # radio: the Pluto's DSP, CALIBRATE
    assert m["panels"] == ["bench"] and m["keep_running"] == ["oasis-bench"]
    assert m["publishes"] == {"retained": ["bench.run"],
                              "calls": ["bench.identify", "bench.keepalive", "bench.set", "bench.start", "bench.stop"]}
    assert graph.problems() == []


def test_the_unit_runs_the_daemon_on_the_system_python():
    text = install.unit("oasis", "/opt/oasis", "/opt/oasis/data")
    assert "ExecStart=/usr/bin/python3 -m oasis.plugins.bench" in text
    assert "RuntimeDirectory=oasis-bench" in text and "Restart=" not in text


def test_the_bench_contains_no_way_to_stop_a_service():
    for path in BENCH.rglob("*.py"):
        code = re.sub(r'"""[\s\S]*?"""|#.*', "", path.read_text())
        if path.name == "install.py":
            continue                                  # its own unit, on remove only
        assert "systemctl" not in code and "set_intent" not in code, path.name


def test_the_browser_may_open_the_bench_audio_port():
    assert features.manifest("bench")["connect_ports"] == [8093]
