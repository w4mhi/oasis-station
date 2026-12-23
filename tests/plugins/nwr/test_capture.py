"""The weather watch's DSP (plugins/nwr/capture.py): the channel powers from
the decoder's own IQ, the channel followed, and audio that still carries the
SAME header. numpy: runs where the daemon's system Python is (skipped on the
project venv)."""
import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.nwr import capture as C  # noqa: E402

from . import same_gen  # noqa: E402

HEADER = "ZCZC-WXR-RWT-053033+0015-2751535-KSEW/NWS-"
RATE = C.RATES["rtl"]
LO = C.BAND_CENTRE_HZ - RATE // 4
WX5, WX6 = 162_450_000, 162_500_000


def band(seed=1):
    """WX5 carrying the burst, WX6 a quieter carrier, and noise."""
    audio = same_gen.afsk(HEADER, RATE)
    rng = np.random.default_rng(seed)
    iq = same_gen.fm(audio, RATE, WX5 - LO) + same_gen.fm(np.zeros(audio.size), RATE, WX6 - LO, amplitude=0.08)
    return (iq + 0.01 * (rng.standard_normal(audio.size) + 1j * rng.standard_normal(audio.size))).astype(np.complex64)


def run(watch, iq, block=RATE // 10):
    pcm = b""
    for i in range(0, iq.size - block + 1, block):
        pcm += watch.process(iq[i:i + block], i / RATE)
    return pcm


def test_no_channel_is_on_the_tuner():
    assert all(abs(hz - LO) > 100_000 for _, hz in C.CHANNELS)
    assert all(abs(hz - LO) < RATE / 2 - C.HALF_WIDTH_HZ for _, hz in C.CHANNELS)


def test_the_strongest_channel_is_followed_and_its_audio_carries_the_header():
    w = C.Watch("rtl")
    pcm = run(w, band())
    assert w.channel == WX5 and w.margin > 15
    assert HEADER.encode() in same_gen.decode(pcm, C.AUDIO_HZ)


def test_a_pin_is_followed_even_when_another_is_stronger():
    w = C.Watch("rtl", pin=WX6)
    run(w, band())
    assert w.channel == WX6
    w.set_pin(None)
    assert w.channel == WX6                       # auto stays where it is until another stands well above


def test_the_margin_is_none_until_measured_and_weak_on_an_empty_band():
    w = C.Watch("rtl")
    assert w.margin is None and w.process(np.zeros(RATE // 10, np.complex64), 0.0) == b""
    rng = np.random.default_rng(2)
    noise = (rng.standard_normal(RATE * 2) + 1j * rng.standard_normal(RATE * 2)).astype(np.complex64) * 0.05
    run(w, noise)
    assert w.margin is not None and w.margin < C.WEAK_DB


def test_auto_moves_only_after_another_stood_above_for_switch_s():
    f = C.Follow()
    loud = {WX5: -10.0, WX6: -30.0}
    assert f.update(loud, 0) == WX5
    flipped = {WX5: -30.0, WX6: -10.0}
    assert f.update(flipped, 1) == WX5
    assert f.update(flipped, 1 + C.SWITCH_S - 1) == WX5
    assert f.update(loud, 1 + C.SWITCH_S - 0.5) == WX5           # it came back: the clock restarts
    assert f.update(flipped, 100) == WX5
    assert f.update(flipped, 100 + C.SWITCH_S) == WX6
