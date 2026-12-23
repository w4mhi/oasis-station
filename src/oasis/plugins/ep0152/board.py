"""The 52Pi EP-0152 fan HAT (wiki.52pi.com EP-0152): its fan on GPIO 14 (BCM,
speed by PWM), its four LEDs on GPIO 19, 13, 6 and 5, and an SSD1306 OLED,
128x32, at 0x3c on i2c-1. The fan is the kernel's (pwm-gpio-fan: software PWM
on the curve of a preset, common/fan_curve.py), so it runs whether OASIS does
or not; the daemon drives the LEDs and the OLED.

GPIO 14 is the UART's transmit line: the L76X cannot share the header, and a
serial console on the UART would drive the fan. GPIO 5 is the DRA-Pi's status
LED.

What is here imports with neither smbus, Pillow nor gpiod, so it is tested anywhere.
"""
import socket

from oasis.common import fan_curve

FAN_PIN = 14
LED_PINS = (19, 13, 6, 5)               # LED1..LED4
I2C_BUS = 1
OLED_ADDR = 0x3c
OLED_W, OLED_H = 128, 32
INIT = (0xAE, 0xD5, 0x80, 0xA8, 0x1F, 0xD3, 0x00, 0x40, 0x8D, 0x14, 0x20, 0x00, 0xA1, 0xC8, 0xDA, 0x02,
        0x81, 0x8F, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0x2E, 0xAF)
HEADER_CHIPS = ("pinctrl-rp1", "pinctrl-bcm2711", "pinctrl-bcm2835")   # the 40-pin header's gpiochip: Pi 5, Pi 4, Pi 3

CONFIG = "/boot/firmware/config.txt"
BEGIN = "# --- OASIS 52Pi EP-0152 fan HAT (plugins/ep0152/install.py) ---"
END = "# --- end OASIS 52Pi EP-0152 fan HAT ---"
UART = "enable_uart=1"
DRAPI = "dtoverlay=audioinjector-wm8731-audio"


def block(preset):
    return ["[all]", "dtparam=i2c_arm=on", fan_curve.gpio_line(FAN_PIN, preset)]


def add_block(text, preset):
    """(text, changed): our block, once and current."""
    lines = text.split("\n")
    want = block(preset)
    if BEGIN in lines and END in lines:
        if lines[lines.index(BEGIN) + 1:lines.index(END)] == want:
            return text, False
        text, _ = remove_block(text)
    return text.rstrip("\n") + "\n\n" + "\n".join([BEGIN, *want, END]) + "\n", True


def remove_block(text):
    """(text, changed): our block and only our block taken out."""
    lines = text.split("\n")
    if BEGIN not in lines:
        return text, False
    start, end = lines.index(BEGIN), lines.index(END)
    del lines[start:end + 1]
    while 0 < start < len(lines) and lines[start - 1] == "" and lines[start] == "":
        del lines[start]
    return "\n".join(lines), True


def clashes(text):
    """What in config.txt wants this HAT's pins (a commented line does not count):
    the UART (GPIO 14: the L76X, a serial console), the DRA-Pi (GPIO 5)."""
    live = {line.strip() for line in text.splitlines()}
    return [name for line, name in ((UART, "uart"), (DRAPI, "drapi")) if line in live]


def leds(mode, temp, fan, preset):
    """The four LEDs (LED1..LED4) for a mode: thermal (one per step of the
    preset's curve reached), fan (all while it runs), off."""
    if mode == "fan":
        return (bool(fan),) * 4
    if mode == "off" or temp is None:
        return (False,) * 4
    return tuple(temp * 1000 >= on for on, _ in fan_curve.PRESETS[preset])


def header_chip(chips):
    """The 40-pin header's gpiochip from [(path or number, label)], or None."""
    for want in HEADER_CHIPS:
        for number, label in chips:
            if label == want:
                return number
    return None


def kernel_fan(base="/sys/class/thermal"):
    """Whether the kernel's fan runs now (None: no such fan)."""
    import glob
    for dev in sorted(glob.glob(f"{base}/cooling_device*")):
        try:
            with open(f"{dev}/type") as f:
                if f.read().strip() not in ("pwm-fan", "gpio-fan"):
                    continue
            with open(f"{dev}/cur_state") as f:
                return int(f.read()) > 0
        except (OSError, ValueError):
            return None
    return None


def cpu_temp(path="/sys/class/thermal/thermal_zone0/temp"):
    try:
        with open(path) as f:
            return int(f.read()) / 1000.0
    except (OSError, ValueError):
        return None


def cpu_times(path="/proc/stat"):
    with open(path) as f:
        parts = [int(x) for x in f.readline().split()[1:]]
    return sum(parts), parts[3] + (parts[4] if len(parts) > 4 else 0)


def cpu_percent(before, after):
    total, idle = after[0] - before[0], after[1] - before[1]
    return round(100 * (total - idle) / total) if total > 0 else 0


def ram_percent(path="/proc/meminfo"):
    info = {}
    with open(path) as f:
        for line in f:
            k, _, v = line.partition(":")
            info[k] = int(v.split()[0])
    total = info.get("MemTotal") or 1
    return round(100 * (total - info.get("MemAvailable", total)) / total)


def address():
    """The address others reach this station at (the default route's), or None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))           # no packet: picks the route only
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def lines(cpu, temp, ram, host, ip):
    """The OLED's two lines, as the RGB Cooling HAT's."""
    t = f"{temp:.0f}C" if temp is not None else "--C"
    return f"CPU {cpu}%  {t}  RAM {ram}%", f"{host}:{ip or 'no address'}"


def frame(image):
    """A 128x32 mode-'1' image as the SSD1306's pages (8 rows a byte, LSB on top)."""
    px = image.load()
    buf = []
    for page in range(OLED_H // 8):
        for x in range(OLED_W):
            buf.append(sum(1 << bit for bit in range(8) if px[x, page * 8 + bit]))
    return buf


class Oled:
    """The SSD1306 on an smbus.SMBus; ok is False when it did not answer."""

    def __init__(self, bus):
        self.bus = bus
        self.ok = self.start()

    def start(self):
        try:
            for cmd in INIT:
                self.bus.write_byte_data(OLED_ADDR, 0x00, cmd)
            return True
        except OSError:
            return False

    def show(self, image):
        for cmd in (0x21, 0, OLED_W - 1, 0x22, 0, OLED_H // 8 - 1):
            self.bus.write_byte_data(OLED_ADDR, 0x00, cmd)
        buf = frame(image)
        for i in range(0, len(buf), 16):
            self.bus.write_i2c_block_data(OLED_ADDR, 0x40, buf[i:i + 16])
