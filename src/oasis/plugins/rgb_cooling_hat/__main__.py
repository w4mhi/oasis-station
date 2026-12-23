"""oasis-rgb-fan: the RGB Cooling HAT's daemon (the plugin's keep_running), on
the system Python as the operator (in the i2c group). Every REFRESH_S: the fan
by temperature with hysteresis, the LEDs, the OLED's two lines, each failing
on its own and said once. The settings are read again when their file changes. On stop the fan is LEFT ON (a stopped
daemon must never leave a hot Pi with its fan off) and the OLED is blanked.
"""
import os
import signal
import socket
import sys
import time

from oasis.plugins.rgb_cooling_hat import hat, settings

REFRESH_S = 2.0


def main():
    import smbus
    from PIL import Image, ImageDraw, ImageFont
    bus = smbus.SMBus(hat.I2C_BUS)
    board = hat.Hat(bus)
    font = ImageFont.load_default()
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    conf, conf_at, fan = settings.load(), None, None
    before = hat.cpu_times()
    host = socket.gethostname()
    failing = set()

    def part(name, fn):
        """One part of the HAT; a failure said once, and again when it works (a
        HAT with no controller at 0x0d still gets its OLED)."""
        try:
            fn()
            if name in failing:
                failing.discard(name)
                print(f"oasis-rgb-fan: {name}: working again", file=sys.stderr, flush=True)
            return True
        except OSError as exc:              # absent, or a wedged bus (old oasis: under-voltage at boot)
            if name not in failing:
                failing.add(name)
                print(f"oasis-rgb-fan: {name}: {exc}", file=sys.stderr, flush=True)
            return False

    while not stopping:
        try:
            at = os.stat(settings.path()).st_mtime
        except OSError:
            at = None
        if at != conf_at:
            conf, conf_at = settings.load(), at
        temp = hat.cpu_temp()
        want = hat.fan_decision(temp if temp is not None else conf["fan_on"], fan, conf["fan_on"], conf["fan_off"])

        def controller():
            if want != fan:
                board.fan(want)
            board.colour(hat.leds(conf["leds"], temp or 0.0, want, conf["fan_on"]))
        fan = want if part(f"fan and LEDs at {hat.HAT_ADDR:#04x}", controller) else None
        after = hat.cpu_times()
        top, bottom = hat.lines(hat.cpu_percent(before, after), temp, hat.ram_percent(), host, hat.address())
        before = after
        image = Image.new("1", (hat.OLED_W, hat.OLED_H), 0)
        draw = ImageDraw.Draw(image)
        draw.text((0, 2), top, font=font, fill=1)
        draw.text((0, 18), bottom, font=font, fill=1)
        part(f"OLED at {hat.OLED_ADDR:#04x}", lambda: board.show(image))
        time.sleep(REFRESH_S)
    try:
        board.fan(True)
        board.show(Image.new("1", (hat.OLED_W, hat.OLED_H), 0))
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
