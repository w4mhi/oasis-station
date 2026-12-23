"""The draws plugin: config.txt round-trips byte for byte, the mixer baseline
carries every lesson old oasis paid for, and an install that needs a reboot
says so all the way to SYSLOG."""
import json

from oasis.common import db, features, jobs
from oasis.plugins.draws import install
from oasis.state.core import State

STOCK = """# For more options and information see
dtparam=audio=on
dtoverlay=vc4-kms-v3d

[cm5]
dtoverlay=dwc2,dr_mode=host

[pi5]
dtoverlay=nospi10

[all]
"""


def test_config_txt_round_trips_and_the_block_is_never_conditional():
    added, changed = install.add_block(STOCK)
    assert changed and install.add_block(added) == (added, False)          # idempotent
    block = added[added.index(install.BEGIN):]
    assert block.split("\n")[1:6] == ["[all]", "dtoverlay=", "dtoverlay=draws", "dtoverlay=spi0-1cs", "force_turbo=1"]
    removed, changed = install.remove_block(added)
    assert changed and removed.rstrip("\n") == STOCK.rstrip("\n")            # nothing else touched
    assert install.remove_block(STOCK) == (STOCK, False)


def test_an_older_block_is_replaced_by_the_current_one():
    # .46 had the block without spi0-1cs: SPI0 held GPIO 7 and the PPS never came up.
    old = STOCK + "\n" + "\n".join([install.BEGIN, "[all]", "dtoverlay=", "dtoverlay=draws", "force_turbo=1",
                                     install.END]) + "\n"
    new, changed = install.add_block(old)
    assert changed and new.count(install.BEGIN) == 1 and "dtoverlay=spi0-1cs" in new
    assert new.startswith(STOCK.rstrip("\n"))                              # nothing outside it touched
    assert install.add_block(new) == (new, False)


def test_one_hat_at_a_time():
    assert install.conflicts(STOCK + "dtoverlay=audioinjector-wm8731-audio\n")
    assert not install.conflicts(STOCK + "#dtoverlay=audioinjector-wm8731-audio\n")


def test_the_mixer_baseline_carries_the_lessons():
    script = install.mixer_script()
    # Negative dB after "--", or amixer reads it as an option (PCM stayed 25 dB hot).
    assert "amixer -c draws sset -- 'PCM' '-25.0dB,-25.0dB'" in script
    # The power-on mutes: capture delivers zeros, TX an unmodulated carrier.
    assert "sset -- 'ADCFGA Left Mute' 'off'" in script and "sset -- 'ADCFGA Right Mute' 'off'" in script
    assert "sset -- 'LO DAC' 'on'" in script
    assert "sset -- 'ADC Level' '-9.0dB,-9.0dB'" in script
    # Once: the operator's own levels are what later boots restore.
    assert "[ -e /var/lib/oasis/draws-mixer.applied ] && exit 0" in script
    assert "alsactl store draws" in script and script.startswith("#!/bin/sh")
    assert "set -e" in script                                              # a failed control is never silent


def test_udev_keeps_pipewire_off_and_hands_the_gps_to_gpsd():
    assert 'ATTR{id}=="draws", ENV{ACP_IGNORE}="1"' in install.UDEV_TEXT
    assert 'ENV{SYSTEMD_WANTS}+="oasis-draws-mixer.service"' in install.UDEV_TEXT
    assert 'KERNEL=="ttySC0"' in install.UDEV_TEXT and "gpsdctl@%k.service" in install.UDEV_TEXT
    # The GPS's PPS by the kernel's name for the overlay's node, never by its number.
    assert 'SUBSYSTEM=="pps", ATTR{name}=="pps.-1", SYMLINK+="oasis-draws-pps"' in install.UDEV_TEXT
    assert 'slave.pcm "dsnoop:CARD=draws,DEV=0"' in install.ALSA_TEXT and "type plug" in install.ALSA_TEXT


def test_install_asks_for_a_reboot(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    monkeypatch.setattr(ctx, "apt_install", lambda *p: None)
    monkeypatch.setattr(install, "_card_present", lambda: False)
    install.install(ctx)
    assert ctx.steps[-1]["reboot"] is True and all(s["ok"] for s in ctx.steps)


def test_a_reboot_reaches_syslog(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    jobs.queue_dir().mkdir()
    (jobs.queue_dir() / f"20261001T100000-aaaa{jobs.RESULT_SUFFIX}").write_text(json.dumps(
        {"ok": True, "steps": [{"name": "config.txt", "ok": True, "reboot": True}],
         "job": {"type": "install_feature", "payload": {"feature": "draws"}}}))
    conn = db.connect()
    asked = []
    assert features.record_finished(conn, on_reboot=asked.append) is True
    assert asked == ["draws"]
    st = State(conn)
    result, events = st.call("reboot_needed", {"feature": "draws"}, "oasis-web")
    assert events[0]["topic"] == "state.reboot_needed" and events[0]["level"] == "warning"
    assert events[0]["logged"] is True
    conn.close()
