import pytest

np = pytest.importorskip("numpy")      # the system Python's python3-numpy; the venv has none

from oasis.plugins.bench import snr   # noqa: E402

RATE = snr.RATE
T = np.arange(4800) / RATE


def pcm(x):
    return np.clip(np.rint(x), -32767, 32767).astype("<i2").tobytes()


def noise(seed=1, amp=3000):
    return np.random.default_rng(seed).normal(0, amp, T.size)


def test_white_noise_reads_about_zero():
    assert snr.Snr()(pcm(noise())) == pytest.approx(0, abs=1.0)


def test_tones_over_the_same_noise_read_well_above():
    tones = 8000 * np.sin(2 * np.pi * 1200 * T) + 8000 * np.sin(2 * np.pi * 2200 * T)
    assert snr.Snr()(pcm(tones + noise())) > 10


def test_a_stronger_carrier_reads_higher():
    s = snr.Snr()
    tone = 8000 * np.sin(2 * np.pi * 1200 * T)
    assert s(pcm(tone + noise(amp=500))) > s(pcm(tone + noise(amp=3000)))


def test_short_or_silent_blocks_have_no_reading():
    assert snr.Snr()(pcm(noise()[:100])) is None
    assert snr.Snr()(bytes(9600)) is None
