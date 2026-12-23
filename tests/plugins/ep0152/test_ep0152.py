"""The 52Pi EP-0152 fan HAT (plugins/ep0152): its config.txt block and what it
refuses, the LEDs, the header's gpiochip, the settings, and the boards it
cannot share a station with."""
import pytest

from oasis.common import db, features, graph
from oasis.plugins.drapi import install as drapi
from oasis.plugins.ep0152 import board, install, settings
from oasis.plugins.l76x import install as l76x
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def test_the_block_runs_the_kernels_pwm_fan_on_gpio_14():
    out, changed = board.add_block("[all]\n", "quiet")
    assert changed and "dtoverlay=pwm-gpio-fan,fan_gpio=14,fan_temp0=50000,fan_temp0_hyst=5000,fan_temp0_speed=75," in out
    assert "dtparam=i2c_arm=on" in out
    assert board.add_block(out, "quiet") == (out, False)
    newer, changed = board.add_block(out, "max")
    assert changed and "fan_temp3=65000" in newer and newer.count(board.BEGIN) == 1
    assert board.remove_block(newer)[0].strip() == "[all]"


def test_it_names_what_wants_its_pins():
    assert board.clashes("enable_uart=1\n") == ["uart"]
    assert board.clashes("#enable_uart=1\ndtoverlay=audioinjector-wm8731-audio\n") == ["drapi"]
    assert board.clashes("[all]\n") == []


def test_the_l76x_and_the_drapi_refuse_its_fan():
    text = board.add_block("", "quiet")[0]
    assert drapi.fan_hat(text) and not drapi.fan_hat("dtoverlay=gpio-fan,gpiopin=12,temp=55000\n")
    assert l76x.fan_curve.holds_pin(text, 14)


def test_the_shipped_graph_keeps_them_apart():
    ms = features.manifests()
    for other in ("rgb_cooling_hat", "l76x", "drapi", "draws"):       # the DRAWS: GPIO 19, LED1 and I2S
        assert other in graph.conflicts("ep0152", ms) and "ep0152" in graph.conflicts(other, ms)


def test_the_leds_by_mode():
    assert board.leds("off", 70, True, "quiet") == (False,) * 4
    assert board.leds("fan", 40, True, "quiet") == (True,) * 4
    assert board.leds("fan", 70, None, "quiet") == (False,) * 4
    assert board.leds("thermal", 49, False, "quiet") == (False,) * 4
    assert board.leds("thermal", 50, True, "quiet") == (True, False, False, False)      # one per step reached
    assert board.leds("thermal", 68, True, "quiet") == (True, True, True, False)
    assert board.leds("thermal", 75, True, "quiet") == (True,) * 4
    assert board.leds("thermal", 36, True, "cool") == (True, False, False, False)
    assert board.leds("thermal", None, False, "quiet") == (False,) * 4


def test_the_headers_gpiochip():
    # .79 (Pi 4): gpiochip0 the header's, 1 the firmware's expander
    assert board.header_chip([(0, "pinctrl-bcm2711"), (1, "raspberrypi-exp-gpio")]) == 0
    assert board.header_chip([(0, "pinctrl-bcm2712"), (4, "pinctrl-rp1")]) == 4   # a Pi 5
    assert board.header_chip([(1, "raspberrypi-exp-gpio")]) is None


def test_the_kernels_fan_state(tmp_path):
    dev = tmp_path / "cooling_device0"
    dev.mkdir()
    (dev / "type").write_text("pwm-fan\n")
    (dev / "cur_state").write_text("2\n")
    assert board.kernel_fan(str(tmp_path)) is True
    (dev / "cur_state").write_text("0\n")
    assert board.kernel_fan(str(tmp_path)) is False
    assert board.kernel_fan(str(tmp_path / "none")) is None


def test_the_oled_says_it_is_missing():
    class Bus:
        def write_byte_data(self, addr, reg, value):
            raise OSError(121, "Remote I/O error")
    assert board.Oled(Bus()).ok is False


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.record_installed(conn, "ep0152", "2.0.0")
    conn.close()
    return tmp_path


def test_settings_and_a_new_preset_queues_a_refresh(station, monkeypatch):
    queued = []
    monkeypatch.setattr("oasis.plugins.ep0152.routes.jobs.submit", lambda kind, p: queued.append((kind, p)) or "j1")
    assert settings.load() == settings.DEFAULTS
    for bad in ({"preset": "loud"}, {"leds": "disco"}):
        with pytest.raises(ValueError):
            settings.save(bad)
    settings.path().parent.mkdir(parents=True, exist_ok=True)
    settings.path().write_text('{"fan_on": 60, "fan_off": 50, "leds": "fan"}')       # 2.159's file
    assert settings.load() == {"preset": "quiet", "leds": "fan"}
    c = create_app().test_client()
    r = c.put("/api/ep0152/settings", json={"leds": "off"}, headers=H)
    assert r.get_json()["job"] is None and not queued
    r = c.put("/api/ep0152/settings", json={"preset": "cool"}, headers=H)
    assert r.get_json()["job"] == "j1" and queued[0][0] == "refresh_feature" and queued[0][1]["feature"] == "ep0152"
    r = c.put("/api/ep0152/settings", json={"preset": "loud"}, headers=H)
    assert r.status_code == 400 and "preset" in r.get_json()["error"]


def test_install_writes_the_daemon_and_asks_a_reboot(station):
    lines = []
    steps = features.install_job({"feature": "ep0152", "dry_run": True, "user": "op"}, lines.append)
    assert all(s.get("ok", True) for s in steps), steps
    text = "\n".join(lines)
    assert "usermod -aG i2c,gpio op" in text and "oasis-ep0152.service" in text
    assert "-m oasis.plugins.ep0152" in install.unit("op", "/r", "/d")
