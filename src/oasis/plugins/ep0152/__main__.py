"""oasis-ep0152: the EP-0152's LEDs and OLED (the plugin's keep_running), on
the system Python as the operator. Every REFRESH_S: the LEDs by the settings'
mode, the OLED's two lines. The fan is the kernel's and is never touched. The
OLED and the LEDs fail on their own: one missing never stops the other, and
each failure is said once. On stop the LEDs go out and the OLED is blanked.
"""
import glob
import os
import signal
import socket
import sys
import time

from oasis.plugins.ep0152 import board, settings

REFRESH_S = 2.0


def say(text):
    print(f"oasis-ep0152: {text}", file=sys.stderr, flush=True)


def open_leds(gpiod):
    """The LED pins requested as outputs, off (libgpiod 2), or (None, why)."""
    from gpiod.line import Direction, Value
    chips = []
    for path in sorted(glob.glob("/dev/gpiochip*")):
        try:
            with gpiod.Chip(path) as chip:
                chips.append((path, chip.get_info().label))
        except OSError:
            continue
    path = board.header_chip(chips)
    if path is None:
        return None, f"no 40-pin header gpiochip among {chips}"
    out = gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE)
    return gpiod.request_lines(path, consumer="oasis-ep0152", config={board.LED_PINS: out}), path


def write_leds(request, lit):
    from gpiod.line import Value
    request.set_values({pin: Value.ACTIVE if on else Value.INACTIVE for pin, on in zip(board.LED_PINS, lit)})


def main():
    import gpiod
    import smbus
    from PIL import Image, ImageDraw, ImageFont
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    oled = board.Oled(smbus.SMBus(board.I2C_BUS))
    if not oled.ok:
        say(f"no OLED at {board.OLED_ADDR:#04x}: the LEDs only")
    try:
        gpio, chip = open_leds(gpiod)
    except OSError as exc:
        gpio, chip = None, str(exc)
    if gpio is None:
        say(f"the LEDs cannot be driven ({chip}): the OLED only")
    font = ImageFont.load_default()
    conf, conf_at = settings.load(), None
    before = board.cpu_times()
    host = socket.gethostname()
    failing = set()

    def part(name, fn):
        try:
            fn()
            if name in failing:
                failing.discard(name)
                say(f"{name}: working again")
        except OSError as exc:
            if name not in failing:
                failing.add(name)
                say(f"{name}: {exc}")

    while not stopping:
        try:
            at = os.stat(settings.path()).st_mtime
        except OSError:
            at = None
        if at != conf_at:
            conf, conf_at = settings.load(), at
        temp = board.cpu_temp()
        if gpio is not None:
            lit = board.leds(conf["leds"], temp, board.kernel_fan(), conf["preset"])
            part("LEDs", lambda: write_leds(gpio, lit))
        after = board.cpu_times()
        top, bottom = board.lines(board.cpu_percent(before, after), temp, board.ram_percent(), host, board.address())
        before = after
        if not oled.ok:
            oled.ok = oled.start()             # plugged in late, or a wedged bus
        if oled.ok:
            image = Image.new("1", (board.OLED_W, board.OLED_H), 0)
            draw = ImageDraw.Draw(image)
            draw.text((0, 2), top, font=font, fill=1)
            draw.text((0, 18), bottom, font=font, fill=1)
            part("OLED", lambda: oled.show(image))
        time.sleep(REFRESH_S)
    try:
        if gpio is not None:
            write_leds(gpio, (False,) * 4)
            gpio.release()
        if oled.ok:
            oled.show(Image.new("1", (board.OLED_W, board.OLED_H), 0))
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
