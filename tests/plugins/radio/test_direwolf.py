"""radio/direwolf.py: the receive-only decoder's argv and the lines it prints."""
from oasis.plugins.radio import direwolf


def test_dcd_is_asked_for_only_by_who_wants_it():
    assert "-d" not in direwolf.argv("c.conf")                    # satellites: as before
    argv = direwolf.argv("c.conf", dcd=True)
    assert argv[argv.index("-d") + 1] == "o" and argv[-1] == "-"


def test_dcd_lines():
    assert direwolf.parse("DCD 0 = 1") == direwolf.Dcd(True)
    assert direwolf.parse("DCD 0 = 0\n") == direwolf.Dcd(False)


def test_a_heard_line_says_how_many_decoders_got_it():
    ev = direwolf.parse("N0CALL-15 audio level = 54(14/14)    |||||_|__")
    assert ev == direwolf.Level(54, 14, 14, 6, 9)


def test_a_heard_line_with_one_decoder_has_no_count():
    ev = direwolf.parse("N0CALL-9 audio level = 46(6/6)   [NONE]")
    assert (ev.level, ev.decoders, ev.of) == (46, None, None)


def test_the_stats_line_is_not_a_dcd_or_a_level():
    ev = direwolf.parse("ADEVICE0: Sample rate approx. 48.0 k, 0 errors, receive audio level CH0 33")
    assert isinstance(ev, direwolf.Stat)
