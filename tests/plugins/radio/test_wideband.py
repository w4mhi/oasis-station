"""Wideband taps cannot move or back up the primary dial."""
import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.radio.engine import BLOCK_SAMPLES, Engine


def test_wideband_bounded_and_stale_source_rejected():
    engine = Engine()
    raw = np.full(BLOCK_SAMPLES * 2, 130, dtype=np.uint8)
    assert engine.wideband_state() is None
    engine._process(raw, 0)
    state = engine.wideband_state()
    tap = engine.subscribe_wideband(*state[:2])
    primary = engine.subscribe()
    for n in range(5):
        engine._process(raw, n + 1)
    assert len(tap) == 3 and tap.dropped == 2
    assert len(primary) == 5
    assert tap.get().size == BLOCK_SAMPLES
    assert engine.wideband_state() == state
    engine.set_window(state[0] + state[1])
    assert not engine.wideband_active(tap)
    engine._process(raw, 6, object())
    assert engine.wideband_state() is None
    engine._process(raw, 7)
    assert engine.subscribe_wideband(*state[:2]) is None
    assert not engine.wideband_active(tap)
    assert len(tap) == 2
    engine.stop()
