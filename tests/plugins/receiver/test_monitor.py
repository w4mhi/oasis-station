"""plugins/receiver/monitor.py: MONITOR's channels, their level now and their last seconds."""
import pytest

pytest.importorskip("numpy")

import numpy as np  # noqa: E402

from oasis.plugins.radio import dsp  # noqa: E402
from oasis.plugins.receiver import monitor  # noqa: E402

RATE, N, CENTER = 2_400_000, 4096, 462_637_500
CH1, CH3 = 462_562_500, 462_612_500


def spec(on=None, seed=0):
    rng = np.random.default_rng(seed)
    n = N * 4
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)).astype(np.complex64) * 0.01
    if on:
        t = np.arange(n) / RATE
        x = x + (0.02 * np.exp(2j * np.pi * (on - CENTER) * t)).astype(np.complex64)   # a strong carrier
    return dsp.spectrum(x, np.hanning(N).astype(np.float32), navg=4)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_channels_are_both_banks_each_frequency_once():
    banks = {"stored": [{"f": CH1, "mode": "NFM"}], "presets": [{"f": CH1, "mode": "NFM"}, {"f": 98_100_000, "mode": "WFM"}]}
    assert monitor.channels_from(banks) == [(CH1, 12_500), (98_100_000, 180_000)]


def test_a_second_on_the_air_is_kept_and_a_spike_is_not():
    clock = Clock()
    m = monitor.Monitor(clock=clock)
    m.set_channels([(CH1, 12_500), (CH3, 12_500), (CENTER + 5_000_000, 12_500)])
    on, quiet = spec(on=CH1), spec()
    for i in range(20):                     # second 1000: CH1 the whole second
        clock.t = 1000 + i / 20
        m.feed(on, CENTER, RATE, 9.0)
    for i in range(20):                     # second 1001: CH3 one block only
        clock.t = 1001 + i / 20
        m.feed(spec(on=CH3, seed=i) if i == 0 else quiet, CENTER, RATE, 9.0)
    clock.t = 1002.0
    m.feed(quiet, CENTER, RATE, 9.0)
    secs = m.seconds()
    assert [s for s, _ in secs] == [1000, 1001]
    assert CH1 in secs[0][1] and secs[0][1][CH1] > 20 and secs[1][1] == {}
    assert set(m.levels()) == {CH1, CH3}                                    # the third is outside the window
    assert m.seconds(since=1000) == [[1001, {}]]


def test_the_history_keeps_three_minutes():
    clock = Clock()
    m = monitor.Monitor(clock=clock)
    m.set_channels([(CH1, 12_500)])
    quiet = spec()
    for s in range(200):
        clock.t = 1000 + s
        m.feed(quiet, CENTER, RATE, 0.0)
    secs = m.seconds()
    assert len(secs) == monitor.HISTORY_S and all(on == {} for _, on in secs)   # 0 %: the noise never counts


def test_eoc_distinguishes_fm_bandwidths_and_preserves_monitor_history():
    clock = Clock()
    mon = monitor.Monitor(clock=clock)
    mon.set_channels([(CH1, 12_500)])
    fm = [(CH1, "NFM"), (CH1, "WFM")]
    mon.feed(spec(on=CH1), CENTER, RATE, 3, fm)
    values = mon.levels(fm=True)
    narrow, wide = f"{CH1}NFM", f"{CH1}WFM"
    assert values[narrow] > values[wide] + 5
    assert mon.levels() == {CH1: values[narrow]}
    clock.t += 1
    mon.feed(spec(), CENTER, RATE, 3, [(CH3, "NFM")])
    assert set(mon.levels(fm=True)) == {f"{CH3}NFM"}
    assert set(mon.seconds(fm=True)[0][1]) == {narrow, wide}
    assert set(mon.seconds()[0][1]) == {CH1}
