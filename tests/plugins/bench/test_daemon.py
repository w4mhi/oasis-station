import pytest

from oasis.plugins.bench import __main__ as daemon
from oasis.state import client


class FakeBench:
    def __init__(self):
        self.calls = []

    def start(self, args):
        self.calls.append(("start", args)); return {"state": "sweeping"}

    def stop(self):
        self.calls.append(("stop",)); return {"state": "stopped"}

    def set(self, args):
        self.calls.append(("set", args)); return {"state": "listening"}

    def keepalive(self):
        self.calls.append(("keepalive",)); return {"state": "listening"}

    def identify(self, args):
        self.calls.append(("identify", args)); return {"serial": args["serial"], "tuner": "Rafael Micro R820T"}


def test_each_call_reaches_the_bench_and_nothing_else():
    b = FakeBench()
    answer = daemon.answer(b)
    assert answer("bench.start", {"tool": "sweep"}, "oasis-web") == {"state": "sweeping"}
    answer("bench.keepalive", {}, "oasis-web")
    assert answer("bench.identify", {"serial": "V40002"}, "oasis-web")["tuner"] == "Rafael Micro R820T"
    assert [c[0] for c in b.calls] == ["start", "keepalive", "identify"]
    with pytest.raises(client.Refused):
        answer("bench.reboot", {}, "oasis-web")


def test_the_daemon_provides_exactly_the_manifest_calls():
    from oasis.common import features
    assert list(daemon.CALLS) == features.manifest("bench")["publishes"]["calls"]
    assert daemon.TOPIC == features.manifest("bench")["publishes"]["retained"][0]


def test_a_missing_librtlsdr_is_no_dongles(monkeypatch):
    def boom():
        raise OSError("librtlsdr")
    monkeypatch.setattr(daemon.sdr, "enumerate_devices", boom)
    assert daemon._plugged() == []


def test_the_daemon_imports_no_flask():
    import subprocess
    import sys
    code = "import sys; import oasis.plugins.bench.__main__; sys.exit('flask' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


class Raising(FakeBench):
    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def start(self, args):
        raise self.exc


@pytest.mark.parametrize("exc", [client.StateUnavailable("down"), client.StateRefused("state.timeout")])
def test_a_dead_bus_during_a_call_is_a_refusal_not_a_dead_daemon(exc):
    with pytest.raises(client.Refused) as e:
        daemon.answer(Raising(exc))("bench.start", {}, "oasis-web")
    assert e.value.code == "bench.bus_down"


def test_an_unexpected_error_is_logged_and_refused(capsys):
    with pytest.raises(client.Refused) as e:
        daemon.answer(Raising(KeyError("boom")))("bench.start", {}, "oasis-web")
    assert e.value.code == "bench.failed" and "boom" in capsys.readouterr().err


def test_a_refusal_passes_through_unchanged():
    with pytest.raises(client.Refused) as e:
        daemon.answer(Raising(client.Refused("bench.no_free")))("bench.start", {}, "oasis-web")
    assert e.value.code == "bench.no_free"


def test_main_serves_the_audio_and_tells_the_bench(monkeypatch):
    made = {}

    class StopAtOnce:
        def __init__(self, *a, **kw):
            made["bench_kw"] = kw

        def view(self):
            return {}

        def stop(self):
            made["stopped"] = True

    srv = type("Srv", (), {"stopping": False, "shutdown": lambda self: made.setdefault("shutdown", True)})()
    monkeypatch.setattr(daemon.audio, "serve", lambda taps: srv)
    monkeypatch.setattr(daemon.runner, "Bench", StopAtOnce)
    monkeypatch.setattr(daemon, "serve", lambda pub, on_connect, stop: None)
    monkeypatch.setattr(daemon.signal, "signal", lambda *a: None)     # leave pytest's handlers alone
    monkeypatch.setattr(daemon.client, "Publisher", lambda *a, **kw: type("P", (), {"send": lambda *a: None})())
    assert daemon.main() == 0
    assert made["bench_kw"]["audio"] is True and made["bench_kw"]["taps"] is not None
    assert made["stopped"] and made["shutdown"] and srv.stopping
