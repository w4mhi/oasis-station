"""The DRA-Pi plugin: its config.txt block, the HAT conflict, the mixer once,
and the chain the ax25 plugin runs for it."""
from oasis.common import hardware
from oasis.plugins.ax25 import install as ax25
from oasis.plugins.ax25 import tnc
from oasis.plugins.draws import install as draws
from oasis.plugins.drapi import install as drapi


def test_the_block_is_added_once_and_removed_exactly():
    base = "[pi5]\ndtoverlay=nospi10\n\n[all]\n"
    text, changed = drapi.add_block(base)
    assert changed and "dtoverlay=audioinjector-wm8731-audio" in text and "dtoverlay=i2s-mmap" in text
    assert drapi.add_block(text) == (text, False)
    back, changed = drapi.remove_block(text)
    assert changed and back.rstrip("\n") == base.rstrip("\n")


def test_never_the_lines_that_took_every_sound_card_down():
    assert not any("audio=off" in line or "noaudio" in line for line in drapi.BLOCK)


def test_one_hat_at_a_time_both_ways():
    assert drapi.conflicts("dtoverlay=draws\n") and not drapi.conflicts("#dtoverlay=draws\n")
    assert draws.conflicts("\n".join(drapi.BLOCK))
    text, _ = draws.add_block("")
    assert drapi.conflicts(text)


def test_the_mixer_applies_once_and_stores():
    script = drapi.mixer_script()
    assert f"[ -e {drapi.STAMP} ] && exit 0" in script
    assert "amixer -c audioinjectorpi sset -- 'Input Mux' 'Mic'" in script
    assert script.index("alsactl store audioinjectorpi") > script.index("'Sidetone'")


def test_the_card_is_kept_off_pipewire_and_shared():
    assert 'ATTR{id}=="audioinjectorpi", ENV{ACP_IGNORE}="1"' in drapi.UDEV_TEXT
    assert 'slave.pcm "dsnoop:CARD=audioinjectorpi,DEV=0"' in drapi.ALSA_TEXT


def test_the_catalogue_runs_the_drapi_chain_on_dra0():
    assert hardware.kinds()["dra-pi"]["plugin"] == "drapi"
    assert hardware.chain("dra-pi", "audio") == {"plugin": "ax25", "units": ["oasis-tnc-drapi", "oasis-drapi-bridge",
                                                                            "oasis-drapi-attach"], "ax25_port": "dra0",
                                                    "files": {"~/.config/direwolf/oasis-drapi.conf": "oasis-tnc-drapi",
                                                              "/etc/ax25/axports": "oasis-drapi-attach",
                                                              "/run/oasis-ax25/dra0.device": "oasis-drapi-attach"}}


def test_direwolf_keys_gpio12_and_lights_the_carrier_led_on_gpio16():
    conf = tnc.build("n0call", 569, "dra-pi")
    assert "ADEVICE drapi_shared_in plughw:audioinjectorpi,0" in conf and "ACHANNELS 1" in conf
    assert "PTT GPIO 581" in conf and "DCD GPIO 585" in conf      # rp1 at 569: BCM 12, BCM 16
    assert "KISSPORT 0\nKISSPORT 8011 0" in conf and "MYCALL N0CALL" in conf     # not direwolf's default 8001 too
    assert "KISSPORT 0" not in tnc.build("n0call", 569)
    assert "DCD" not in tnc.build("n0call", 569)                   # the DRAWS has no LED to drive


def test_the_chain_units_bind_to_the_drapi_tnc_and_free_its_lines():
    unit = ax25.tnc_unit("op", "/home/op", "/r", "dra-pi")
    assert "-m oasis.plugins.ax25.tnc dra-pi" in unit and "oasis-drapi.conf" in unit
    assert 'sed -nE "s/^(PTT|DCD) GPIO //p"' in unit and "\\" not in unit.split("ExecStopPost=")[1].split("\n")[0]
    assert "BindsTo=oasis-tnc-drapi.service" in ax25.drapi_bridge_unit()
    assert "kissattach /run/oasis-ax25/kiss-drapi dra0" in ax25.drapi_attach_unit()
    assert "-m oasis.plugins.ax25.tnc draws-audio" in ax25.tnc_unit("op", "/home/op", "/r")
