"""Channel admission uses the live receiver and never tunes it."""
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.radio.engine import BLOCK_SAMPLES, Engine
from oasis.plugins.receiver.channel_audio import Channels, MAX_LISTENERS, catalogue


def test_catalogue():
    state = (100000000, 1200000, 100200000, "WFM")
    banks = {"stored": [dict(f=100000000, label="A", mode="NFM")],
             "presets": [dict(f=100000000, label="duplicate", mode="NFM"),
                         dict(f=100050000, label="B", mode="NFM"),
                         dict(f=100550000, label="partial", mode="WFM"),
                         dict(f=100100000, label="digital", mode="DMR")]}
    rows = catalogue(state, banks, [100300000, 101000000])
    assert [row["source"] for row in rows.values()] == ["stored", "presets", "scan", "dial"]
    assert rows[100000000, "NFM"]["label"] == "A"
    assert not catalogue(None, banks, [100300000])


def test_listeners_share_taps_and_admission_is_bounded():
    engine = Engine()
    engine._process(bytes(2 * BLOCK_SAMPLES), 0)
    dial = engine.tuned_hz
    keys = [(dial - n * 25000, "NFM") for n in range(4)]
    srv = SimpleNamespace(engine=engine, banks={}, stopping=False,
                          scan={"kept": [hz for hz, mode in keys]})
    pool = Channels(srv)
    try:
        with pytest.raises(ValueError):
            pool.subscribe((dial, "DMR"))
        for key in keys[:3]:
            pool.subscribe(key)
        with pytest.raises(OverflowError):
            pool.subscribe(keys[3])
        for n in range(MAX_LISTENERS - 3):
            pool.subscribe(keys[1])
        with pytest.raises(OverflowError):
            pool.subscribe(keys[1])
        assert len(engine._wide) == 3
        assert engine.tuned_hz == dial
        engine._process(bytes(2 * BLOCK_SAMPLES), 1)
        frames = [sub.get(timeout=2) for sub in pool.active[keys[1]].listeners]
        assert frames[0] is not None and all(frame[1] is frames[0][1] for frame in frames)
    finally:
        for key, channel in list(pool.active.items()):
            for sub in list(channel.listeners):
                pool.unsubscribe(key, sub)
        assert not engine._wide
        engine.stop()


def test_squelch_opens_on_first_busy_block_even_if_dial_spectrum_is_quiet():
    from oasis.plugins.receiver.channel_audio import Channel

    rate = 1_200_000
    channel = Channel(None, (100_000_000, rate), (100_150_000, "NFM"))
    engine = SimpleNamespace(squelch_db=10, spectrum=np.full(4096, -90.0))
    rng = np.random.default_rng(2)
    noise = (rng.normal(size=BLOCK_SAMPLES) + 1j * rng.normal(size=BLOCK_SAMPLES)) * 0.005
    quiet = noise.astype(np.complex64)
    for _ in range(12):
        channel.process(quiet, engine)
    assert not channel.gate.open
    t = np.arange(BLOCK_SAMPLES) / rate
    carrier = 0.3 * np.exp(2j * np.pi * 150_000 * t + 3j * np.sin(2 * np.pi * 1000 * t))
    audio = channel.process((quiet + carrier).astype(np.complex64), engine)
    assert np.std(audio[500:1000]) > 0.05
    for _ in range(12):
        channel.process(quiet, engine)
    assert not channel.gate.open
