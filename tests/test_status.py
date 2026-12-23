from oasis.common import sysinfo
from oasis.server.app import create_app

STAT_A = "cpu  100 0 100 800 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0\ncpu1 50 0 50 400 0 0 0 0\n"
STAT_B = "cpu  200 0 200 1000 0 0 0 0\ncpu0 150 0 50 400 0 0 0 0\ncpu1 50 0 150 600 0 0 0 0\n"


def test_cpu_percent_from_two_readings():
    a, b = sysinfo.parse_cpu_times(STAT_A), sysinfo.parse_cpu_times(STAT_B)
    overall, cores = sysinfo.cpu_percent(a, b)
    assert overall == 50.0 and cores == [100.0, 33.3]


def test_first_reading_is_unknown_not_zero():
    assert sysinfo.cpu_percent(None, sysinfo.parse_cpu_times(STAT_A)) == (None, [])


def test_meminfo():
    m = sysinfo.parse_meminfo("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 250 kB\n")
    assert m["pct"] == 75.0 and m["total"] == 1024000


def test_throttle_bits():
    t = sysinfo.parse_throttled("throttled=0x50005\n")
    assert t["now"]["under_voltage"] and t["now"]["throttled"] and not t["now"]["freq_capped"]
    assert t["ever"]["under_voltage"] and t["ever"]["throttled"]
    assert sysinfo.parse_throttled("throttled=0x0")["now_any"] is False
    assert sysinfo.parse_throttled("garbage") is None


def test_top_processes():
    prev = {1: ("gunicorn", 100, 1000), 2: ("bash", 0, 500)}
    cur = {1: ("gunicorn", 300, 1000), 2: ("bash", 0, 500), 3: ("new", 50, 10)}
    rows = sysinfo.top_procs(prev, cur, 2.0, 10000)
    assert rows[0]["name"] == "gunicorn" and rows[0]["mem"] == 10.0
    assert all(r["name"] != "new" for r in rows)   # no earlier reading: no rate


def test_status_document_shape(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    body = create_app().test_client().get("/api/status").get_json()
    assert body["ok"] and "gps" not in body          # GPS has its own stream (gps.fix)
    assert set(body["core"]) == {"flask", "wsgi", "gpsd", "aprs"}
    assert body["core"]["gpsd"]["state"] == "NOT INSTALLED"
    assert body["services"]["webssh"]["state"] == "NOT INSTALLED"
    assert {"cpu_pct", "cpu_cores", "ram", "disk", "throttle", "top_procs", "rtc"} <= set(body["system"])


def test_service_cards_are_declared_in_order():
    from oasis.common import layout
    ids = [c["id"] for c in layout.definition()["service_cards"]]
    # The maintainer's order, 2026-10-12: Web SSH last, the corner an announcement may cover.
    assert ids == ["wlrf", "rmsgw", "gw", "feed", "adsb", "nwr", "webssh"]


def test_the_rtc_as_the_gps_card_shows_it(tmp_path):
    # .46 (Pi 5), 2026-10-01: rpi-rtc, cell 3.08 V, charging off, in step.
    (tmp_path / "name").write_text("rpi-rtc soc@107c000000:rpi_rtc\n")
    (tmp_path / "since_epoch").write_text("1790895425\n")
    (tmp_path / "battery_voltage").write_text("3077774\n")
    (tmp_path / "charging_voltage").write_text("0\n")
    r = sysinfo.rtc(tmp_path, now=lambda: 1790895425.6)
    assert r == {"name": "rpi-rtc soc@107c000000:rpi_rtc", "offset_s": 0, "battery_v": 3.08, "charging": False}
    assert sysinfo.rtc(tmp_path, now=lambda: 1790895383)["offset_s"] == 42
    (tmp_path / "battery_voltage").unlink()                     # a DS3231 reports no cell
    assert sysinfo.rtc(tmp_path, now=lambda: 1790895425)["battery_v"] is None
    assert sysinfo.rtc(tmp_path / "none") is None                # a Pi 4: no RTC


def test_the_kernel_fan_with_its_tachometer(tmp_path):
    # .46 (Pi 5), 2026-10-08: cooling_device0 pwm-fan 1/4, fan1_input 1988 at 54.5 C.
    dev = tmp_path / "cooling_device0"
    dev.mkdir()
    (dev / "type").write_text("pwm-fan\n")
    (dev / "cur_state").write_text("1\n")
    (dev / "max_state").write_text("4\n")
    (tmp_path / "cooling_device1").mkdir()
    (tmp_path / "cooling_device1" / "type").write_text("Processor\n")
    assert sysinfo.fan(tmp_path) == {"state": 1, "max": 4, "rpm": None}       # no tachometer
    hw = dev / "device" / "hwmon" / "hwmon3"
    hw.mkdir(parents=True)
    (hw / "fan1_input").write_text("1988\n")
    assert sysinfo.fan(tmp_path) == {"state": 1, "max": 4, "rpm": 1988}
    assert sysinfo.fan(tmp_path / "none") is None


def test_a_gpio_fan_shows_its_state_never_its_table_rpm(tmp_path):
    # the 52Pi EP-0152: the kernel's gpio-fan, on or off; its hwmon "rpm" is the overlay's speed table
    dev = tmp_path / "cooling_device0"
    (dev / "device" / "hwmon" / "hwmon2").mkdir(parents=True)
    (dev / "type").write_text("gpio-fan\n")
    (dev / "cur_state").write_text("1\n")
    (dev / "max_state").write_text("1\n")
    (dev / "device" / "hwmon" / "hwmon2" / "fan1_input").write_text("5000\n")
    assert sysinfo.fan(tmp_path) == {"state": 1, "max": 1, "rpm": None}


def test_unit_states_ask_systemd_once_for_every_unit(monkeypatch):
    # One process per unit was ~55 every 5 s once CAT had eight slots (.46, 2026-10-22).
    from oasis.common import status
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        out = "Id=gpsd.service\nActiveState=active\n\nId=oasis-cat@3.service\nActiveState=inactive\n\n" \
              "Id=oasis-x.service\nActiveState=activating\n"
        return type("R", (), {"stdout": out, "returncode": 0})()
    monkeypatch.setattr(status.subprocess, "run", run)
    assert status.unit_states(["gpsd", "oasis-cat@3", "oasis-x.service"]) == {
        "gpsd": "ACTIVE", "oasis-cat@3": "STOPPED", "oasis-x.service": "STOPPED"}
    assert len(calls) == 1 and calls[0][:2] == ["systemctl", "show"]
    assert status.unit_states([]) == {} and len(calls) == 1


def test_unit_states_are_unknown_when_systemd_cannot_be_asked(monkeypatch):
    from oasis.common import status

    def run(argv, **kw):
        raise FileNotFoundError("systemctl")
    monkeypatch.setattr(status.subprocess, "run", run)
    assert status.unit_states(["gpsd", "oasis-web"]) == {"gpsd": None, "oasis-web": None}
