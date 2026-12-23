"""The firmware's PWM fan curve, as presets. The Pi 5's fan connector
(dtparam), the pwm-fan overlay (GPIO 12, 13, 18, 19) and the pwm-gpio-fan
overlay (any GPIO, the kernel's software PWM) take the same four steps:
fan_temp<N> (millicelsius), fan_temp<N>_hyst, fan_temp<N>_speed (0-255).
Every step drops back HYST_MC lower."""

HYST_MC = 5000
# [(on at, millicelsius; speed 0-255)] per step
PRESETS = {
    "quiet": [(50000, 75), (60000, 125), (67500, 175), (75000, 250)],     # the Pi 5 firmware's own
    "cool": [(35000, 75), (60000, 125), (67500, 175), (75000, 250)],      # the maintainer's: step 0 at 35 °C
    "max": [(35000, 125), (45000, 175), (55000, 225), (65000, 255)],
}
DEFAULT = "quiet"
HARDWARE_PWM = (12, 13, 18, 19)          # pwm-fan's pins; any other takes pwm-gpio-fan


def params(preset):
    """["fan_temp0=50000", "fan_temp0_hyst=5000", "fan_temp0_speed=75", ...]."""
    out = []
    for n, (temp, speed) in enumerate(PRESETS[preset]):
        out += [f"fan_temp{n}={temp}", f"fan_temp{n}_hyst={HYST_MC}", f"fan_temp{n}_speed={speed}"]
    return out


def pi5_lines(preset):
    """The Pi 5 connector's: dtparams, under [pi5]."""
    return ["[pi5]", *(f"dtparam={p}" for p in params(preset)), "[all]"]


def gpio_line(pin, preset):
    """One overlay line for a fan on a GPIO pin."""
    pin = int(pin)
    if pin in HARDWARE_PWM:
        return ",".join([f"dtoverlay=pwm-fan,fan_gpio_{pin}", *params(preset)])
    return ",".join([f"dtoverlay=pwm-gpio-fan,fan_gpio={pin}", *params(preset)])


def holds_pin(text, pin):
    """Whether config.txt runs a PWM or GPIO fan on this pin (a commented line does not count)."""
    pin = int(pin)
    marks = (f"pwm-fan,fan_gpio_{pin},", f"pwm-gpio-fan,fan_gpio={pin},", f"gpio-fan,gpiopin={pin},")
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("dtoverlay=") and any(s[len("dtoverlay="):].startswith(m) for m in marks):
            return True
    return False
