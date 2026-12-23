"""rmsgw-configure: the gateway's files from its settings and the port it is on."""
import importlib.machinery
import importlib.util
import json
import stat
from pathlib import Path

HELPER = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "rmsgw" / "rmsgw-configure"


def helper():
    loader = importlib.machinery.SourceFileLoader("rmsgw_configure", str(HELPER))
    spec = importlib.util.spec_from_loader("rmsgw_configure", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


SETTINGS = {"callsign": "N0CALL-10", "password": "p<w>&", "frequency_mhz": 145.03, "power": 50, "height": 10,
            "gain": 0, "direction": 0, "hours": "24/7", "service_code": "PUBLIC", "sysop_name": "Op & Co",
            "street1": "", "street2": "", "city": "", "state": "", "country": "", "postal_code": "",
            "email": "n0call@example.org", "phones": "", "website": "", "comments": ""}


def test_gateway_conf_points_at_the_files_that_exist():
    text = helper().gateway_conf("N0CALL-10", "AA00aa")
    assert "GWCALL=N0CALL-10\n" in text and "GRIDSQUARE=AA00aa\n" in text
    assert "CHANNELFILE=/etc/rmsgw/channels.xml\n" in text and "BANNERFILE=/etc/rmsgw/banner\n" in text


def test_the_channel_is_on_the_gateways_port_in_hertz_and_escaped():
    text = helper().channels_xml("drw0", "N0CALL-10", "p<w>&", "AA00aa", 145030000, SETTINGS)
    # .46, 2026-10-08: rmsgw finds the channel by its name (lib/getchan.c); a <port> element and
    # no statuschecker had rmsgw and rmsgw_aci stop silently at the channel file.
    assert '<channel name="drw0" type="ax25" active="yes">' in text and "<port>" not in text
    assert "<statuschecker>/usr/local/bin/rmschanstat $type $name $callsign</statuschecker>" in text
    assert "<frequency>145030000</frequency>" in text
    assert "<basecall>N0CALL</basecall>" in text and "<callsign>N0CALL-10</callsign>" in text
    assert "<password>p&lt;w&gt;&amp;</password>" in text and "<servicecode>PUBLIC</servicecode>" in text


def test_the_sysop_record_is_escaped():
    text = helper().sysop_xml("N0CALL-10", "pw", "AA00aa", SETTINGS)
    assert "<Callsign>N0CALL</Callsign>" in text and "<SysopName>Op &amp; Co</SysopName>" in text


def test_ax25d_refuses_nocall_first_then_runs_rmsgw_as_its_own_user():
    lines = helper().ax25d_conf("N0CALL-10", "drw0").splitlines()
    i = lines.index("[N0CALL-10 VIA drw0]")
    assert lines[i + 1].split() == ["NOCALL", "*", "*", "*", "*", "*", "*", "L"]
    assert lines[i + 2].split() == ["default", "*", "*", "*", "*", "*", "*", "-", "rmsgw", "/usr/local/bin/rmsgw",
                                    "rmsgw", "-P", "%d", "%U"]


def args(port="drw0"):
    return ["--device", "draws-audio", "--port", "left", "--station", json.dumps({"callsign": "N0CALL", "grid": "AA00aa"}),
            "--chain", json.dumps({"ax25_port": port}), "--callsign", "N0CALL-10", "--later-flag", "x"]


def configure(tmp_path, settings, run=lambda argv: 0):
    s = tmp_path / "settings.json"
    s.write_text(json.dumps(settings))
    return helper().main(args(), root=str(tmp_path), settings_path=str(s), run=run, chown=lambda *a: None)


def test_main_writes_every_file_after_axports(tmp_path):
    calls = []
    assert configure(tmp_path, SETTINGS, run=lambda argv: calls.append(argv) or 0) == 0
    assert calls[0][0].endswith("ax25-configure") and calls[0][calls[0].index("--callsign") + 1] == "N0CALL-10"
    etc = tmp_path / "etc"
    assert '<channel name="drw0"' in (etc / "rmsgw" / "channels.xml").read_text()
    assert "N0CALL-10" in (etc / "rmsgw" / "banner").read_text() and "N0CALL Winlink" not in (etc / "rmsgw" / "banner").read_text()
    assert "GRIDSQUARE=AA00aa" in (etc / "rmsgw" / "gateway.conf").read_text()
    assert stat.S_IMODE((etc / "rmsgw" / "channels.xml").stat().st_mode) == 0o640
    assert stat.S_IMODE((etc / "rmsgw" / "sysop.xml").stat().st_mode) == 0o600
    assert "[N0CALL-10 VIA drw0]" in (etc / "ax25" / "oasis-ax25d.conf").read_text()


def test_main_refuses_without_a_gateway_callsign_or_frequency(tmp_path):
    assert configure(tmp_path, dict(SETTINGS, callsign="")) == 2
    assert configure(tmp_path, dict(SETTINGS, callsign="N0CALL/P")) == 2
    assert configure(tmp_path, dict(SETTINGS, callsign="N0CALL")) == 2             # an SSID always
    assert configure(tmp_path, dict(SETTINGS, frequency_mhz=None)) == 2
    assert not (tmp_path / "etc").exists()


def test_main_stops_when_axports_could_not_be_written(tmp_path):
    assert configure(tmp_path, SETTINGS, run=lambda argv: 2) == 2
    assert not (tmp_path / "etc").exists()


def test_no_settings_is_a_refusal(tmp_path):
    h = helper()
    assert h.main(args(), root=str(tmp_path), settings_path=str(tmp_path / "none.json"), run=lambda a: 0) == 2
