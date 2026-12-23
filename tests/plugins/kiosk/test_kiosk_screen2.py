"""The second screen (plugins/kiosk/screen2.py): which output, the labwc rule, the connectors."""
from oasis.common import screen
from oasis.plugins.kiosk import screen2 as S

RC = '<?xml version="1.0"?>\n<openbox_config xmlns="http://openbox.org/3.4/rc">\n' \
     '\t<touch deviceName="QDtech MPI7003" mapToOutput="HDMI-A-1" mouseEmulation="yes"/>\n</openbox_config>\n'


def out(name, x, y, enabled=True):
    return {"name": name, "enabled": enabled, "position": {"x": x, "y": y}}


def test_the_second_screen_is_the_first_enabled_output_not_the_kiosks():
    assert S.second_output([out("HDMI-A-1", 0, 0), out("HDMI-A-2", 1024, 0)]) == "HDMI-A-2"     # .46
    assert S.second_output([out("DSI-1", 0, 0), out("HDMI-A-1", 800, 0)]) == "HDMI-A-1"         # .31
    assert S.second_output([out("HDMI-A-1", 0, 0), out("DSI-1", 1920, 0)]) == "HDMI-A-1"        # .28 booted with HDMI
    assert S.second_output([out("HDMI-A-2", 0, 0), out("HDMI-A-1", 1024, 0, enabled=False)]) is None
    assert S.second_output([out("HDMI-A-1", 0, 0)]) is None
    assert S.second_output([]) is None


def test_a_built_in_panel_is_the_kiosks_wherever_the_desktop_put_it():
    assert S.kiosk_output([out("HDMI-A-1", 0, 0), out("DSI-1", 1920, 0)]) == "DSI-1"
    assert S.kiosk_output([out("HDMI-A-1", 0, 0), out("DSI-1", 1920, 0, enabled=False)]) == "HDMI-A-1"
    assert S.kiosk_output([out("HDMI-A-2", 1024, 0), out("HDMI-A-1", 0, 0)]) == "HDMI-A-1"


def test_the_rule_moves_our_window_to_that_output():
    r = S.rule("HDMI-A-2")
    assert f'identifier="{S.CLASS}"' in r and '<action name="MoveToOutput" output="HDMI-A-2"/>' in r
    assert r.lstrip().startswith(S.BEGIN) and r.rstrip().endswith(S.END)


def test_the_rule_goes_in_once_replaced_never_doubled_and_the_operators_lines_stay():
    once = S.with_rule(RC, "HDMI-A-2")
    again = S.with_rule(once, "HDMI-A-1")
    assert once.count(S.BEGIN) == 1 and again.count(S.BEGIN) == 1
    assert 'output="HDMI-A-1"' in again and 'output="HDMI-A-2"' not in again
    assert "mapToOutput" in again and again.rstrip().endswith("</openbox_config>")
    assert S.without_rule(again) == RC


def test_no_rc_xml_yet_gets_a_whole_one():
    text = S.with_rule("", "HDMI-A-2")
    assert text.startswith('<?xml version="1.0"?>') and S.BEGIN in text and text.rstrip().endswith("</openbox_config>")


def test_connectors_read_from_sysfs(tmp_path):
    for name, status in (("card1-HDMI-A-1", "connected"), ("card1-HDMI-A-2", "disconnected"),
                         ("card1-DSI-1", "connected"), ("card1-Writeback-1", "unknown")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "status").write_text(status + "\n")
    assert S.connected(tmp_path) == ["DSI-1", "HDMI-A-1"]
    assert S.connected(tmp_path / "none") == []


def test_chromium_is_the_kiosks_without_autoplay_on_its_own_profile():
    a = S.argv("/home/op")
    assert a[0] == "chromium" and "--kiosk" in a and f"--class={S.CLASS}" in a
    assert "--user-data-dir=/home/op/.cache/oasis-screen2" in a and a[-1] == S.URL
    assert not any(f.startswith("--autoplay-policy") for f in a)
    assert set(a) >= {f for f in screen.FLAGS if not f.startswith("--autoplay-policy")}
    assert S.URL == "http://localhost:8083/?listen"


def _eld(root, card, version, name):
    d = root / f"card{card}"
    d.mkdir(parents=True)
    (d / "eld#0").write_text(f"monitor_name\t\t{name}\nconnection_type\t\tHDMI\neld_version\t\t{version}\n")


def _device(card, *profiles):
    return {"id": 60 + card, "info": {"props": {"media.class": "Audio/Device", "api.alsa.card": card},
                                      "params": {"EnumProfile": [{"name": n} for n in profiles]}}}


def test_a_monitor_is_heard_by_its_valid_eld(tmp_path):
    # .28, 2026-10-29: the LG on card 0, nothing on card 1.
    _eld(tmp_path, 0, "[0x2] CEA-861D or below", "LG TV RVU")
    _eld(tmp_path, 1, "[0x0] reserved", "")
    assert S.monitors_heard(tmp_path) == {0}
    assert S.monitors_heard(tmp_path / "none") == set()


def test_a_card_with_a_monitor_and_no_output_profile_is_silent():
    # .28 booted with nothing on HDMI-0: off and pro-audio only; after a re-probe, hdmi-stereo.
    stale = [_device(0, "off", "pro-audio"), _device(1, "off", "pro-audio"), {"id": 35, "info": {"props": {}}}]
    assert S.silent_cards(stale, {0}) == [0]
    assert S.silent_cards([_device(0, "off", "output:hdmi-stereo", "pro-audio")], {0}) == []
    assert S.silent_cards(stale, set()) == []                     # no monitor: nothing to hear
