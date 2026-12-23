"""A Victron Instant Readout advertisement, decoded. Stdlib only, the AES
imported where it is used: the system Python's python3-pycryptodome (as
Cryptodome), where the reader runs; oasis-web never decrypts.

The manufacturer data (company 0x02E1), as victron-ble reads it (Unlicense,
github.com/keshavdv/victron-ble; THIRD-PARTY-NOTICES.md):

  0..1  prefix          2..3  model id (LE)      4  record type (0x02 battery monitor)
  5..6  AES-CTR IV (LE) 7     the key's first byte (a wrong key shows here)
  8..   the record, AES-128-CTR, the counter little-endian from the IV

The battery-monitor record (a Smart Battery Sense sends one), bits from the LSB:
remaining minutes 16, voltage 16 signed in 10 mV, alarm 16, aux 16, aux mode 2
(2: aux is temperature in 0.01 K), current 22, consumed Ah 20, SoC 10."""
import struct

COMPANY = 0x02E1
BATTERY_MONITOR = 0x02
MODELS = {0xA3A4: "Smart Battery Sense", 0xA3A5: "Smart Battery Sense (Rev2)"}   # victron-ble's names


class WrongKey(ValueError):
    pass


class NotBattery(ValueError):
    pass


def container(data):
    if len(data) < 9:
        raise ValueError("short")
    return {"model": struct.unpack("<H", data[2:4])[0], "type": data[4], "iv": struct.unpack("<H", data[5:7])[0],
            "check": data[7], "body": bytes(data[8:])}


def decrypt(key, iv, body, aes=None):
    """AES-128-CTR, the 128-bit counter little-endian, starting at the IV."""
    if aes is None:
        from Cryptodome.Cipher import AES               # Debian's python3-pycryptodome
        from Cryptodome.Util import Counter
        ctr = Counter.new(128, initial_value=iv, little_endian=True)
        return AES.new(key, AES.MODE_CTR, counter=ctr).decrypt(body)
    return aes(key, iv, body)


def bits(data, start, n):
    value = 0
    for i in range(n):
        pos = start + i
        if pos >> 3 < len(data):
            value |= ((data[pos >> 3] >> (pos & 7)) & 1) << i
    return value


def signed(value, n):
    return value - (1 << n) if value & (1 << (n - 1)) else value


def record(plain):
    """{volts, temp_c} of a battery-monitor record; None where it says no value."""
    volts = signed(bits(plain, 16, 16), 16)
    aux, mode = bits(plain, 48, 16), bits(plain, 64, 2)
    return {"volts": None if volts == 0x7FFF else volts / 100,
            "temp_c": round(aux / 100 - 273.15, 2) if mode == 2 and aux else None}


def reading(data, key_hex, aes=None):
    """{volts, temp_c, model} from one advertisement's manufacturer data, or
    WrongKey / NotBattery / ValueError."""
    key = bytes.fromhex(key_hex)
    c = container(bytes(data))
    if c["type"] != BATTERY_MONITOR:
        raise NotBattery(hex(c["type"]))
    if c["check"] != key[0]:
        raise WrongKey("key")
    out = record(decrypt(key, c["iv"], c["body"], aes))
    out["model"] = MODELS.get(c["model"], f"Victron 0x{c['model']:04X}")
    return out
