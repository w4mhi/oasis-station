"""plugins/radio/levels.py: a channel's level over the noise, from the spectrum."""
import pytest

pytest.importorskip("numpy")

import numpy as np  # noqa: E402

from oasis.plugins.radio import dsp, levels  # noqa: E402

RATE, N = 2_400_000, 4096
CENTER = 462_637_500
NFM = levels.BANDWIDTH["NFM"]


def spectrum(tone_hz=None, over_db=20.0, seed=1):
    rng = np.random.default_rng(seed)
    n = N * 4
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)).astype(np.complex64) * 0.01
    if tone_hz is not None:
        # A carrier whose power across one NFM channel stands over_db over the noise in it.
        noise_in_channel = 0.01 ** 2 * 2 * NFM / RATE
        amp = np.sqrt(noise_in_channel * 10 ** (over_db / 10))
        t = np.arange(n) / RATE
        x = x + (amp * np.exp(2j * np.pi * (tone_hz - CENTER) * t)).astype(np.complex64)
    return dsp.spectrum(x, np.hanning(N).astype(np.float32), navg=4)


def over_at(spec, hz):
    k = levels.bins_for(NFM, RATE, N)
    return levels.over(levels.channel_db(spec, CENTER, RATE, hz, NFM), levels.floor_db(spec, k))


GMRS = [462_550_000 + 25_000 * i for i in range(8)]


def test_pure_noise_reads_near_zero_on_every_channel():
    spec = spectrum()
    assert all(over_at(spec, hz) < 2.0 for hz in GMRS)           # one frame: the noise wanders a dB or so


def test_a_station_stands_over_the_noise_and_its_neighbours_do_not():
    spec = spectrum(tone_hz=GMRS[3], over_db=20.0)
    assert 12.0 <= over_at(spec, GMRS[3]) <= 26.0
    assert over_at(spec, GMRS[1]) < 1.0 and over_at(spec, GMRS[6]) < 1.0


def test_outside_the_window_is_unknown():
    assert levels.channel_db(spectrum(), CENTER, RATE, CENTER + 2_000_000, NFM) is None
    assert levels.over(None, -80.0) is None
