"""OASIS AUTO: down fast while samples clip, up slowly while the input is quiet."""
from oasis.plugins.radio import autogain as A


def test_it_starts_where_fm_broadcast_was_clean():
    assert A.AutoGain(0, 60).gain == 40
    assert A.AutoGain(0, 30).gain == 30                     # inside the radio's reach


def test_clipping_steps_down_at_most_every_half_second():
    ag = A.AutoGain(0, 60)
    assert ag.step(1.0, 0.0, 0.0) == 37
    assert ag.step(1.0, 0.0, 0.2) is None                   # the last step not yet felt
    assert ag.step(1.0, 0.0, 0.5) == 34
    assert ag.step(0.05, -0.5, 0.6) is None                 # a stray peak is no overload


def test_it_never_goes_under_its_floor():
    ag = A.AutoGain(0, 60, start=2)
    assert ag.step(5.0, 0.0, 0.0) == 0
    assert ag.step(5.0, 0.0, 1.0) is None


def test_a_quiet_input_climbs_one_db_per_quiet_spell():
    ag = A.AutoGain(0, 60)
    assert ag.step(0.0, -20.0, 0.0) is None                  # the quiet spell starts
    assert ag.step(0.0, -20.0, 19.0) is None
    assert ag.step(0.0, -20.0, 20.0) == 41
    assert ag.step(0.0, -20.0, 30.0) is None                 # a whole new spell first
    assert ag.step(0.0, -20.0, 40.0) == 42


def test_a_busy_input_holds_and_resets_the_spell():
    ag = A.AutoGain(0, 60)
    ag.step(0.0, -20.0, 0.0)
    assert ag.step(0.0, -8.0, 15.0) is None                  # loud but clean: stays
    assert ag.step(0.0, -20.0, 25.0) is None                 # the spell starts again
    assert ag.step(0.0, -20.0, 44.0) is None
    assert ag.step(0.0, -20.0, 45.0) == 41


def test_it_never_climbs_past_its_ceiling():
    ag = A.AutoGain(0, 60, start=60)
    ag.step(0.0, -40.0, 0.0)
    assert ag.step(0.0, -40.0, 100.0) is None
    assert ag.gain == 60


def test_no_reading_no_step():
    assert A.AutoGain(0, 60).step(None, None, 0.0) is None
