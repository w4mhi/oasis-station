"""The SSTV decoder (plugins/satellites/sstv.py) against SSTV audio made here:
a test picture sent in each mode, with noise and a transmitter whose clock is
a little off, decoded back."""
import zlib

import pytest

np = pytest.importorskip("numpy")
from oasis.plugins.satellites import sstv  # noqa: E402


def picture(w, h):
    """Colour bars over a grey ramp: easy to compare, hard to fake."""
    img = np.zeros((h, w, 3), np.float64)
    bars = np.array([[235, 235, 235], [235, 235, 40], [40, 235, 235], [40, 235, 40],
                     [235, 40, 235], [235, 40, 40], [40, 40, 235], [30, 30, 30]], np.float64)
    top = h // 2
    img[:top] = bars[(np.arange(w) * 8 // w)][None, :, :]
    img[top:] = np.linspace(20, 235, w)[None, :, None]
    return img


def ycc(img):
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return y, (r - y) / 1.402 + 128, (b - y) / 1.772 + 128


def tone(v):
    return 1500 + np.clip(v, 0, 255) / 255 * 800


def segments(mode, img):
    """(Hz, ms) for the VIS and the picture."""
    out = [(1900, 300), (1200, 10), (1900, 300), (1200, 30)]
    code = mode["vis"]
    bits = [(code >> n) & 1 for n in range(7)]
    bits.append(sum(bits) % 2)
    out += [(1100 if b else 1300, 30) for b in bits] + [(1200, 30)]
    h, w, _ = img.shape
    y, cr, cb = ycc(img)

    def scan(values, ms):
        return [(tone(v), ms / len(values)) for v in values]
    name = mode["name"]
    if name.startswith("PD"):
        t = (mode["period"] - 22.08) / 4
        for k in range(h // 2):
            a, b = 2 * k, 2 * k + 1
            out += [(1200, 20), (1500, 2.08)] + scan(y[a], t) + scan((cr[a] + cr[b]) / 2, t) \
                + scan((cb[a] + cb[b]) / 2, t) + scan(y[b], t)
    elif name == "Robot36":
        for k in range(h):
            c = cr[k] if k % 2 == 0 else cb[k]
            out += [(1200, 9), (1500, 3)] + scan(y[k], 88) + [(1500 if k % 2 == 0 else 2300, 4.5), (1900, 1.5)] \
                + scan(c[::2], 44)
    elif name == "Martin1":
        for k in range(h):
            out += [(1200, 4.862), (1500, 0.572)] + scan(img[k, :, 1], 146.432) + [(1500, 0.572)] \
                + scan(img[k, :, 2], 146.432) + [(1500, 0.572)] + scan(img[k, :, 0], 146.432) + [(1500, 0.572)]
    elif name == "Scottie1":
        out.append((1200, 9))
        for k in range(h):
            out += [(1500, 1.5)] + scan(img[k, :, 1], 138.24) + [(1500, 1.5)] + scan(img[k, :, 2], 138.24) \
                + [(1200, 9), (1500, 1.5)] + scan(img[k, :, 0], 138.24)
    return out


def audio(segs, rate, clock=1.0, noise=0.0, lead_ms=500, seed=1):
    """FM audio of these segments, phase continuous; clock > 1 sends slow."""
    hz = np.array([1900.0] + [f for f, _ in segs] + [1900.0])
    ms = np.array([lead_ms] + [d for _, d in segs] + [400.0]) * clock
    edges = np.cumsum(ms)
    t = np.arange(int(edges[-1] * rate / 1000)) * 1000 / rate
    f = hz[np.minimum(np.searchsorted(edges, t, side="right"), hz.size - 1)]
    x = 0.5 * np.sin(2 * np.pi * np.cumsum(f) / rate)
    if noise:
        x += np.random.default_rng(seed).normal(0, noise, x.size)
    return x.astype(np.float32)


def mode(name):
    return next(m for m in sstv.MODES.values() if m["name"] == name)


def sent(name, lines):
    m = mode(name)
    img = picture(m["width"], m["height"])[:lines]
    return m, img


@pytest.mark.parametrize("name, lines, rate, within", [
    ("PD120", 40, 48000, 18),        # the ISS's, through the 48 kHz path
    ("PD180", 16, 12000, 18),
    ("Robot36", 24, 12000, 26),      # its colour is half the width: the bars' edges blur by design
    ("Martin1", 10, 12000, 18),
    ("Scottie1", 10, 12000, 18),
])
def test_each_mode_comes_back(name, lines, rate, within):
    m, img = sent(name, lines)
    pics = sstv.decode(audio(segments(m, img), rate, clock=1.0005, noise=0.05), rate)
    assert len(pics) == 1
    p = pics[0]
    assert p["mode"] == name and p["vis"] == m["vis"] and p["lines"] >= lines - 2
    got = p["image"][2:lines - 2, 8:-8].astype(np.float64)
    want = img[2:lines - 2, 8:-8]
    assert np.mean(np.abs(got - want)) < within, np.mean(np.abs(got - want))


def test_a_clock_off_draws_straight():
    """The slant: the bars' edge stays in its column from the first line to the last."""
    m, img = sent("PD120", 60)
    p = sstv.decode(audio(segments(m, img), 12000, clock=1.0008), 12000)[0]
    col = np.argmax(np.abs(np.diff(p["image"][:, :, 2].astype(np.int32), axis=1)) > 60, axis=1)
    rows = col[5:p["lines"] // 2 - 2]                          # the bars are the top half
    assert rows.max() - rows.min() <= 3


def test_live_in_small_pieces_is_the_same_picture():
    m, img = sent("PD120", 20)
    a = audio(segments(m, img), 48000)
    d = sstv.Decoder(48000)
    got = []
    seen = []
    for i in range(0, a.size, 2400):                           # 50 ms at a time, as the engine sends it
        got += d.feed(a[i:i + 2400])
        if d.mode:
            seen.append((d.mode, d.lines))
    got += d.finish()
    assert seen and seen[0][0] == "PD120" and seen[-1][1] >= 18
    whole = sstv.decode(a, 48000)
    diff = np.abs(got[0]["image"][:18].astype(int) - whole[0]["image"][:18].astype(int))
    assert diff.mean() < 0.5 and diff.max() <= 3                # the same, but for float rounding


def test_two_pictures_one_after_the_other_and_noise_alone_is_none():
    m, img = sent("Robot36", 8)
    one = segments(m, img)
    a = np.concatenate([audio(one, 12000, seed=2), audio(one, 12000, seed=3)])
    assert [p["mode"] for p in sstv.decode(a, 12000)] == ["Robot36", "Robot36"]
    hiss = np.random.default_rng(4).normal(0, 0.3, 12000 * 20).astype(np.float32)
    assert sstv.decode(hiss, 12000) == []


def test_a_png_is_a_png():
    img = np.zeros((3, 2, 3), np.uint8)
    img[1, 1] = (10, 20, 30)
    data = sstv.png(img)
    assert data.startswith(b"\x89PNG\r\n\x1a\n") and b"IHDR" in data and data.endswith(b"IEND\xaeB`\x82")
    raw = zlib.decompress(data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8])
    assert len(raw) == 3 * (1 + 2 * 3) and raw[7 + 1 + 3:7 + 1 + 6] == bytes((10, 20, 30))
