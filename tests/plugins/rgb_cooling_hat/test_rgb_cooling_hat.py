"""The RGB Cooling HAT (plugins/rgb_cooling_hat): the fan's hysteresis, the
LEDs, the OLED's lines and frame, its settings, and an install that retires old
oasis's daemon."""
import pytest

from oasis.common import db, features
from oasis.plugins.rgb_cooling_hat import hat, install, settings
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def test_the_fan_turns_on_off_and_holds_between():
    assert hat.fan_decision(61, None, 60, 50) is True
    assert hat.fan_decision(55, True, 60, 50) is True            # held in the dead band
    assert hat.fan_decision(55, False, 60, 50) is False
    assert hat.fan_decision(55, None, 60, 50) is False           # a known state on the first pass
    assert hat.fan_decision(50, True, 60, 50) is False


def test_the_leds_by_mode_scaled():
    assert hat.leds("off", 70, True, 60) == (0, 0, 0)
    assert hat.leds("thermal", 40, False, 60) == (0, 0, 64)      # blue at 25 %
    assert hat.leds("thermal", 62, True, 60) == (64, 28, 0)      # amber
    assert hat.leds("thermal", 70, True, 60) == (64, 0, 0)       # red
    assert hat.leds("fan", 40, True, 60) == (64, 28, 0)


def test_the_oled_lines_and_frame():
    assert hat.lines(12, 51.4, 37, "pi4oasis", "192.0.2.31") == ("CPU 12%  51C  RAM 37%", "pi4oasis:192.0.2.31")
    assert hat.lines(0, None, 0, "h", None)[0].endswith("RAM 0%") and "no address" in hat.lines(0, None, 0, "h", None)[1]

    class Img:
        def load(self):
            return {(x, y): 1 if (x, y) == (3, 9) else 0 for x in range(hat.OLED_W) for y in range(hat.OLED_H)}
    buf = hat.frame(Img())
    assert len(buf) == hat.OLED_W * hat.OLED_H // 8 and buf[hat.OLED_W + 3] == 0b10 and sum(buf) == 2


def test_the_hat_writes_the_registers_old_oasis_used():
    class Bus:
        def __init__(self):
            self.writes = []

        def write_byte_data(self, addr, reg, value):
            self.writes.append((addr, reg, value))
    bus = Bus()
    board = hat.Hat(bus)
    bus.writes.clear()
    board.fan(True)
    board.colour((1, 2, 3))
    assert bus.writes == [(0x0d, 0x08, 1), (0x0d, 0x00, 0xff), (0x0d, 0x01, 1), (0x0d, 0x02, 2), (0x0d, 0x03, 3)]


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.record_installed(conn, "rgb_cooling_hat", "2.0.0")
    conn.close()
    return tmp_path


def test_settings_keep_the_fan_off_below_on(station):
    assert settings.load() == settings.DEFAULTS
    assert settings.save({"fan_on": 65, "leds": "fan"}) == {"fan_on": 65.0, "fan_off": 50.0, "leds": "fan"}
    for bad in ({"fan_off": 70}, {"fan_on": 120}, {"leds": "disco"}, {"fan_on": True}):
        with pytest.raises(ValueError):
            settings.save(bad)
    c = create_app().test_client()
    r = c.put("/api/rgb_cooling_hat/settings", json={"fan_off": 99}, headers=H)
    assert r.status_code == 400 and "below its on temperature" in r.get_json()["error"]
    assert c.get("/api/rgb_cooling_hat/settings").get_json()["settings"]["fan_on"] == 65.0


def test_install_retires_old_oasis_daemon_and_turns_i2c_on(station):
    lines = []
    steps = features.install_job({"feature": "rgb_cooling_hat", "dry_run": True, "user": "op"}, lines.append)
    assert all(s.get("ok", True) for s in steps), steps
    text = "\n".join(lines)
    assert "systemctl disable --now rgb-cooling-hat.service" in text and "remove /opt/rgb-cooling-hat" in text
    assert "usermod -aG i2c op" in text and "oasis-rgb-fan.service" in text
    assert install.i2c_on("dtparam=i2c_arm=on\n") and not install.i2c_on("#dtparam=i2c_arm=on\n")
    out, changed = install.add_block("[all]\n")
    assert changed and install.add_block(out) == (out, False)
    assert install.remove_block(out)[0].strip() == "[all]"
