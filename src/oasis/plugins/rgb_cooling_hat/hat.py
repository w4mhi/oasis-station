"""The Yahboom RGB Cooling HAT on the 40-pin I2C bus (i2c-1), ported from old
oasis's features/rgb-cooling-hat (in use on its pi3-aprs node):

  - the fan and RGB controller at 0x0d: reg 0x08 the fan (0x00 off, 0x01 on: on
    or off, no speed); reg 0x00 selects the LED (0..2, 0xff all), regs
    0x01/0x02/0x03 its R, G, B (writing them stops the boot-time breathing)
  - an SSD1306 OLED, 128x32, at 0x3c: two lines, CPU % · temperature · RAM,
    then host:ip, as old oasis showed (the maintainer's choice)

smbus and Pillow are the system Python's (python3-smbus, python3-pil), imported
only by the daemon: what is here imports with neither, so it is tested anywhere.
"""
import socket
import time

I2C_BUS = 1
HAT_ADDR = 0x0d
OLED_ADDR = 0x3c
FAN_REG = 0x08
LED_ALL = 0xff
OLED_W, OLED_H = 128, 32
BRIGHTNESS = 25                     # %: these LEDs have no brightness register, so colours are scaled
HOT_C = 68.0                        # thermal LEDs: blue below fan_on, amber to here, red above
COLOURS = {"cool": (0, 0, 255), "warm": (255, 110, 0), "hot": (255, 0, 0), "fan_on": (255, 110, 0),
           "fan_off": (0, 0, 255), "off": (0, 0, 0)}
INIT = (0xAE, 0xD5, 0x80, 0xA8, 0x1F, 0xD3, 0x00, 0x40, 0x8D, 0x14, 0x20, 0x00, 0xA1, 0xC8, 0xDA, 0x02,
        0x81, 0x8F, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0x2E, 0xAF)


def fan_decision(temp, fan_on, on_c, off_c):
    """The fan's state from the temperature, with hysteresis: on from on_c, off
    at off_c, held in between; a known state on the first pass (None)."""
    if temp >= on_c:
        return True
    if temp <= off_c:
        return False
    return bool(fan_on)


def leds(mode, temp, fan, on_c):
    """The LEDs' colour for a mode: thermal (by temperature), fan (amber while it
    runs), off. Scaled to BRIGHTNESS."""
    if mode == "off":
        colour = COLOURS["off"]
    elif mode == "fan":
        colour = COLOURS["fan_on" if fan else "fan_off"]
    else:
        colour = COLOURS["cool" if temp < on_c else "warm" if temp < HOT_C else "hot"]
    return tuple(int(round(c * BRIGHTNESS / 100)) for c in colour)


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
    """The OLED's two lines, as old oasis drew them."""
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


class Hat:
    """The HAT on an smbus.SMBus: the fan, the LEDs, the OLED (when it answers)."""

    def __init__(self, bus):
        self.bus = bus
        self.oled = True
        try:
            for cmd in INIT:
                bus.write_byte_data(OLED_ADDR, 0x00, cmd)
        except OSError:
            self.oled = False                       # fan and LEDs still work without the panel

    def fan(self, on):
        self.bus.write_byte_data(HAT_ADDR, FAN_REG, 0x01 if on else 0x00)

    def colour(self, rgb):
        for reg, value in ((0x00, LED_ALL), (0x01, rgb[0]), (0x02, rgb[1]), (0x03, rgb[2])):
            self.bus.write_byte_data(HAT_ADDR, reg, value & 0xff)
            time.sleep(0.005)

    def show(self, image):
        if not self.oled:
            return
        for cmd in (0x21, 0, OLED_W - 1, 0x22, 0, OLED_H // 8 - 1):
            self.bus.write_byte_data(OLED_ADDR, 0x00, cmd)
        buf = frame(image)
        for i in range(0, len(buf), 16):
            self.bus.write_i2c_block_data(OLED_ADDR, 0x40, buf[i:i + 16])
