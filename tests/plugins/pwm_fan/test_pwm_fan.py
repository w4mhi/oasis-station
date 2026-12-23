"""PWM Cooling (plugins/pwm_fan): where the fan is, its preset, the pins it
refuses, and its config.txt block."""
import pytest

from oasis.common import db, features
from oasis.plugins.pwm_fan import install, settings
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def test_the_block_for_each_way_a_fan_is_wired():
    out, changed = install.add_block("[all]\n", "pi5", "quiet")
    assert changed and "[pi5]\ndtparam=fan_temp0=50000\n" in out and out.rstrip().endswith(install.END)
    assert install.add_block(out, "pi5", "quiet") == (out, False)
    out, changed = install.add_block(out, 18, "max")
    assert changed and "dtoverlay=pwm-fan,fan_gpio_18,fan_temp0=35000," in out and out.count(install.BEGIN) == 1
    out = install.add_block(out, 22, "cool")[0]
    assert "dtoverlay=pwm-gpio-fan,fan_gpio=22,fan_temp0=35000," in out
    assert install.remove_block(out)[0].strip() == "[all]"


def test_where_by_the_model(tmp_path):
    model = tmp_path / "model"
    model.write_text("Raspberry Pi 5 Model B Rev 1.0\x00")
    assert settings.pi5(str(model))
    model.write_text("Raspberry Pi 4 Model B Rev 1.4\x00")
    assert not settings.pi5(str(model)) and not settings.pi5(str(tmp_path / "none"))
    assert settings.defaults(True)["where"] == "pi5" and settings.defaults(False)["where"] is None
    assert settings.clean({"where": 18}, on_pi5=False)["where"] == 18
    for bad in ({"where": "pi5"}, {"where": 1}, {"where": 28}, {"where": True}, {"preset": "loud"}):
        with pytest.raises(ValueError):
            settings.clean(bad, on_pi5=False)


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "pi5", lambda model_path=None: False)
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.record_installed(conn, "pwm_fan", "2.0.0")
    db.record_installed(conn, "drapi", "2.0.0")
    conn.close()
    return tmp_path


def test_a_pi_4_needs_a_pin_and_a_held_one_is_refused(station, monkeypatch):
    queued = []
    monkeypatch.setattr("oasis.plugins.pwm_fan.routes.jobs.submit", lambda kind, p: queued.append((kind, p)) or "j1")
    assert settings.missing() == ["pwm_fan.ready.where"]
    c = create_app().test_client()
    d = c.get("/api/pwm_fan/settings").get_json()
    pins = {p["pin"]: p for p in d["pins"]}
    assert d["pi5"] is False and pins[12]["held_by"] == ["drapi"] and pins[18]["hardware"] and not pins[22]["held_by"]
    r = c.put("/api/pwm_fan/settings", json={"where": 18}, headers=H)
    assert r.status_code == 400 and "GPIO 18 is held by drapi" in r.get_json()["error"]
    r = c.put("/api/pwm_fan/settings", json={"where": 22, "preset": "cool"}, headers=H)
    assert r.get_json()["job"] == "j1" and queued[0][1]["feature"] == "pwm_fan"
    assert settings.missing() == []


def test_install_with_no_pin_writes_nothing(station):
    lines = []
    steps = features.install_job({"feature": "pwm_fan", "dry_run": True, "user": "op"}, lines.append)
    assert all(s.get("ok", True) for s in steps), steps
    assert "no fan pin chosen yet" in str(steps)
    assert not any("write /boot/firmware/config.txt" in line for line in lines)


def test_setup_refuses_a_board_on_the_pin_the_fan_is_set_on(tmp_path, monkeypatch):
    # The other order: the fan first, then a board whose pin it is (GPIO 12 and 23 key a DRAWS radio).
    from oasis.common import jobs
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr(settings, "pi5", lambda model_path=None: False)
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.set_station_settings(conn, {"callsign": "N0CALL", "grid": "FN31"})
    db.record_installed(conn, "pwm_fan", "2.0.0")
    c = create_app().test_client()
    plan = lambda **q: c.post("/api/setup/queue", json={"install": ["draws"], "remove": [], **q}, headers=H).get_json()  # noqa: E731
    assert plan()["pins"] == []                                          # no pin chosen yet
    settings.save({"where": 23})
    assert [(p["id"], p["pin"]) for p in plan()["pins"]] == [("draws", 23)]
    assert plan(remove=["pwm_fan"])["pins"] == []                        # the fan goes first
    r = c.post("/api/setup/queue/run", json={"install": ["draws"], "remove": []}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "setup.pin_taken" and "GPIO 23" in r.get_json()["error"]
    r = c.post("/api/setup/features", json={"feature": "draws", "selected": True}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "setup.pin_taken"
    assert jobs.pending("install_feature") == []
    settings.save({"where": 22})
    assert plan()["pins"] == []
    conn.close()
