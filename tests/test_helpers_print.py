"""Every configure helper's --print: it says what it would write and writes
nothing (DIAG reads a host file against it, as the operator, with no sudo)."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[1] / "src" / "oasis" / "plugins"
SDR = ["--device", "rtl-sdr-00000001", "--identity", "00000001", "--port", "rx", "--params", '{"gain": "auto"}',
       "--station", '{"aprs_frequency": 144.39, "callsign": "N0CALL", "grid": "AA00aa"}']
ENV_HELPERS = ["receiver/receiver-configure", "nwr/nwr-configure", "satellites/satellites-configure",
               "aprs/aprs-feed-configure"]


def load(rel):
    path = PLUGINS / rel
    loader = importlib.machinery.SourceFileLoader(path.name.replace("-", "_"), str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def said(capsys):
    return json.loads(capsys.readouterr().out)["files"]


@pytest.mark.parametrize("rel", ENV_HELPERS)
def test_an_env_helper_prints_what_it_writes(rel, tmp_path, capsys):
    env = tmp_path / "env"
    mod = load(rel)
    assert mod.main([*SDR, "--print"], env=str(env)) == 0
    files = said(capsys)
    assert not env.exists() and list(tmp_path.iterdir()) == []
    assert mod.main(SDR, env=str(env)) == 0
    assert files == {str(env): env.read_text()}


def test_a_refusal_prints_no_files(tmp_path, capsys):
    mod = load("receiver/receiver-configure")
    assert mod.main(["--device", "rtl-sdr-x", "--identity", "bad serial!", "--print"], env=str(tmp_path / "env")) == 2
    assert capsys.readouterr().out == ""


def test_adsb_prints_the_file_with_the_dongle_pinned(tmp_path, capsys):
    env = tmp_path / "dump1090-fa"
    env.write_text('RECEIVER_SERIAL=\nRECEIVER_GAIN=60\nNET_OPTIONS=""\n')
    before = env.read_text()
    mod = load("adsb/adsb-configure")
    assert mod.main([*SDR, "--print"], env=str(env)) == 0
    files = said(capsys)
    assert env.read_text() == before and "RECEIVER_SERIAL=00000001\n" in files[str(env)]
    assert mod.main(SDR, env=str(env)) == 0
    assert files[str(env)] == env.read_text()


def test_ax25_prints_axports_and_the_device_record(tmp_path, capsys):
    path, run_dir = tmp_path / "axports", tmp_path / "run"
    argv = ["--device", "draws-0", "--identity", "x", "--station", '{"callsign": "N0CALL"}',
            "--chain", '{"ax25_port": "drw0"}']
    mod = load("ax25/ax25-configure")
    assert mod.main([*argv, "--print"], path=str(path), run_dir=str(run_dir)) == 0
    files = said(capsys)
    assert not path.exists() and not run_dir.exists()
    assert mod.main(argv, path=str(path), run_dir=str(run_dir)) == 0
    assert files == {str(path): path.read_text(), str(run_dir / "drw0.device"): (run_dir / "drw0.device").read_text()}
    assert mod.main(["--device", "x", "--print"], path=str(path), run_dir=str(run_dir)) == 0     # no chain: nothing to write
    assert said(capsys) == {}


def test_rmsgw_prints_its_files_and_runs_nothing(tmp_path, capsys):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({
        "callsign": "N0CALL-10", "password": "secret", "frequency_mhz": 145.03, "power": 50, "height": 10, "gain": 0,
        "direction": 0, "hours": "24/7", "service_code": "PUBLIC", "sysop_name": "", "street1": "", "street2": "",
        "city": "", "state": "", "country": "", "postal_code": "", "email": "", "phones": "", "website": "",
        "comments": ""}))
    ran = []
    mod = load("rmsgw/rmsgw-configure")
    argv = ["--device", "draws-0", "--station", '{"grid": "AA00aa"}', "--chain", '{"ax25_port": "drw0"}', "--print"]
    assert mod.main(argv, root=str(tmp_path), settings_path=str(settings), run=lambda a: ran.append(a) or 0) == 0
    files = said(capsys)
    assert ran == [] and not (tmp_path / "etc").exists()
    assert {Path(p).name for p in files} >= {"gateway.conf", "channels.xml", "banner", "sysop.xml", "oasis-ax25d.conf"}
    assert "N0CALL-10" in files[str(tmp_path / "etc" / "ax25" / "oasis-ax25d.conf")]


def test_cat_prints_its_file_and_writes_it_only_with_the_port_there(tmp_path, capsys):
    mod = load("cat/cat-configure")
    env = tmp_path / "env"
    args = ["--device", "IC-705-12004094", "--identity", "IC-705 12004094", "--port", "cat",
            "--cat", '{"rig": 3085, "baud": 115200, "serial": "8N1", "handshake": "none", "civ": "", "ptt": "cat"}']
    assert mod.main([*args, "--print"], env=str(env)) == 0
    files = said(capsys)
    assert not env.exists()
    assert mod.main(args, env=str(env), exists=lambda p: False) == 3 and not env.exists()   # not plugged in
    assert mod.main(args, env=str(env), exists=lambda p: True) == 0
    assert files == {str(env): env.read_text()}
