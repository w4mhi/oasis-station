"""rmsgw-aci: the hourly listing, only while online; the sysop record only when it changed."""
import importlib.machinery
import importlib.util
from pathlib import Path

HELPER = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "rmsgw" / "rmsgw-aci"


def helper():
    loader = importlib.machinery.SourceFileLoader("rmsgw_aci", str(HELPER))
    spec = importlib.util.spec_from_loader("rmsgw_aci", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


FILLED = ("<sysops><sysop><Callsign>N0CALL</Callsign><SysopName>Op</SysopName><Email>op@example.org</Email>"
          "<Country>Nowhere</Country></sysop></sysops>")


class Runner:
    def __init__(self, rc=None):
        self.calls, self.rc = [], rc or {}

    def __call__(self, argv):
        self.calls.append(argv[-1] if argv[0] == "/usr/bin/python3" else argv[0])
        return self.rc.get(self.calls[-1], 0)


def aci(tmp_path, run, online=True):
    sysop = tmp_path / "sysop.xml"
    if not sysop.exists():
        sysop.write_text(FILLED)
    return helper().main(run=run, online=lambda: online, sysop=str(sysop), stamp=str(tmp_path / "state" / "sysop.sha256"))


def test_offline_nothing_is_sent_and_it_is_not_a_failure(tmp_path):
    run = Runner()
    assert aci(tmp_path, run, online=False) == 0 and run.calls == []
    assert aci(tmp_path, run, online=None) == 0 and run.calls == []


def test_a_new_sysop_record_goes_first_then_only_the_channel(tmp_path):
    run = Runner()
    assert aci(tmp_path, run) == 0
    assert run.calls == ["/etc/rmsgw/updatesysop.py", "/usr/local/bin/rmsgw_aci"]
    run.calls.clear()
    assert aci(tmp_path, run) == 0 and run.calls == ["/usr/local/bin/rmsgw_aci"]
    (tmp_path / "sysop.xml").write_text(FILLED.replace("Op<", "Op2<"))
    run.calls.clear()
    aci(tmp_path, run)
    assert run.calls[0] == "/etc/rmsgw/updatesysop.py"


def test_a_refused_sysop_update_is_tried_again_and_the_channel_still_goes(tmp_path):
    run = Runner({"/etc/rmsgw/updatesysop.py": 1, "/usr/local/bin/rmsgw_aci": 3})
    assert aci(tmp_path, run) == 3
    run.calls.clear()
    aci(tmp_path, run)
    assert run.calls == ["/etc/rmsgw/updatesysop.py", "/usr/local/bin/rmsgw_aci"]


def test_a_sysop_record_not_filled_in_is_never_sent(tmp_path):
    # .46, 2026-10-08: the first pass sent an empty record, and Winlink replaced the sysop's with it.
    (tmp_path / "sysop.xml").write_text("<sysops><sysop><Callsign>N0CALL</Callsign><SysopName></SysopName>"
                                        "<Email>op@example.org</Email><Country>X</Country></sysop></sysops>")
    run = Runner()
    assert aci(tmp_path, run) == 0 and run.calls == ["/usr/local/bin/rmsgw_aci"]
