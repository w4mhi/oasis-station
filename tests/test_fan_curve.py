"""The firmware's PWM fan curve as presets (common/fan_curve.py), checked
against the parameters in the overlays README on .46 (2026-10-11)."""
from oasis.common import fan_curve as F


def test_quiet_is_the_pi5_firmwares_own_curve():
    assert F.params("quiet")[:3] == ["fan_temp0=50000", "fan_temp0_hyst=5000", "fan_temp0_speed=75"]
    assert F.params("quiet")[-3:] == ["fan_temp3=75000", "fan_temp3_hyst=5000", "fan_temp3_speed=250"]


def test_every_preset_climbs():
    for name, steps in F.PRESETS.items():
        temps, speeds = [t for t, _ in steps], [s for _, s in steps]
        assert len(steps) == 4 and temps == sorted(temps) and speeds == sorted(speeds), name
        assert all(0 < s <= 255 for s in speeds) and temps[0] - F.HYST_MC > 0, name


def test_the_three_ways_a_fan_is_wired():
    lines = F.pi5_lines("cool")
    assert lines[0] == "[pi5]" and lines[-1] == "[all]" and "dtparam=fan_temp0=35000" in lines
    assert F.gpio_line(18, "quiet").startswith("dtoverlay=pwm-fan,fan_gpio_18,fan_temp0=50000,")
    assert F.gpio_line(14, "quiet").startswith("dtoverlay=pwm-gpio-fan,fan_gpio=14,fan_temp0=50000,")


def test_a_pin_held_by_a_fan():
    assert F.holds_pin(F.gpio_line(14, "max") + "\n", 14)
    assert F.holds_pin(F.gpio_line(18, "max") + "\n", 18) and not F.holds_pin(F.gpio_line(18, "max"), 1)
    assert F.holds_pin("dtoverlay=gpio-fan,gpiopin=14,temp=60000\n", 14)
    assert not F.holds_pin("#" + F.gpio_line(14, "max") + "\n", 14)
