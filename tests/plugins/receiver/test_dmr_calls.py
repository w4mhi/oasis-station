"""DMR calls from DSD-FME's console (plugins/receiver/dmr_calls.py). The lines are
DSD-FME 587181f's, as .46 printed them on 2026-10-22 (the openSPOT, simplex) and as
its source prints a repeater's; the IDs are made up."""
from oasis.plugins.receiver import dmr_calls as D

GREEN, RED, RESET = "\x1b[32m", "\x1b[31m", "\x1b[0m"


def sync(cc, kind="VC*", slot=None):
    light = {None: "MS/DM MODE/MONO", 1: " [SLOT1]  slot2  ", 2: "  slot1  [SLOT2] "}[slot]
    return f"12:07:20 Sync: +DMR {light} | Color Code={cc:02d} | {kind} "


def call(slot, tg, src, rest="Group Call"):
    return f"{GREEN} SLOT {slot} TGT={tg} SRC={src} {rest} {RESET}"


def feed(tr, lines, t0=0.0, step=0.36):
    done = []
    for i, line in enumerate(lines):
        done += tr.feed(line, t0 + i * step)
    return done


def test_a_simplex_call_is_slot_one_with_its_ids():
    tr = D.Tracker()
    feed(tr, [sync(1, "VLC"), call(1, 91, 3100001), sync(1), call(1, 91, 3100001)])
    now = tr.now()
    assert now[2] is None
    assert (now[1]["tg"], now[1]["src"], now[1]["cc"]) == (91, 3100001, 1)
    assert not now[1]["encrypted"]


def test_the_colour_code_is_what_most_bursts_read():
    tr = D.Tracker()
    feed(tr, [sync(13, "VLC"), call(1, 91, 3100001)] + [sync(1), call(1, 91, 3100001)] * 5)
    assert tr.now()[1]["cc"] == 1                     # DSD-FME's own log said 13: the first


def test_a_call_ends_after_join_s_of_quiet():
    tr = D.Tracker()
    feed(tr, [call(1, 91, 3100001)] * 4)
    assert tr.tick(1.08 + D.ACTIVE_S + 0.1) == []
    assert tr.now()[1] is None                         # idle on the card, not over yet
    done = tr.tick(1.08 + D.JOIN_S + 0.1)
    assert [(c["slot"], c["tg"], c["src"]) for c in done] == [(1, 91, 3100001)]
    assert done[0]["dur"] == 1.1


def test_the_same_call_back_within_join_s_is_one_call():
    tr = D.Tracker()
    feed(tr, [call(1, 91, 3100001)] * 3)
    assert tr.feed(call(1, 91, 3100001), 0.72 + D.JOIN_S - 0.2) == []
    done = tr.tick(10.0)
    assert len(done) == 1 and done[0]["start"] == 0.0


def test_another_source_ends_the_call_before_it():
    tr = D.Tracker()
    feed(tr, [call(1, 91, 3100001)] * 3)
    done = tr.feed(call(1, 91, 3100002), 1.0)
    assert [c["src"] for c in done] == [3100001]
    assert tr.now()[1]["src"] == 3100002


def test_the_terminator_shows_the_slot_idle_at_once():
    tr = D.Tracker()
    feed(tr, [call(1, 91, 3100001), sync(1, "TLC")])
    assert tr.now()[1] is None


def test_a_repeater_carries_two_calls_at_once():
    tr = D.Tracker()
    feed(tr, [sync(3, "VLC", slot=1), call(1, 91, 3100001), sync(3, "VLC", slot=2), call(2, 9, 2260001),
              sync(3, slot=1), call(1, 91, 3100001), sync(3, slot=2), call(2, 9, 2260001)])
    now = tr.now()
    assert (now[1]["tg"], now[2]["tg"]) == (91, 9)
    assert now[1]["cc"] == now[2]["cc"] == 3
    feed(tr, [sync(3, "TLC", slot=2)], t0=3.5)
    assert tr.now()[2] is None and tr.now()[1] is None   # slot 1 quiet past ACTIVE_S too


def test_private_emergency_and_encrypted_are_flags():
    tr = D.Tracker()
    tr.feed(call(1, 3100002, 3100001, f"Private {RED}Emergency {RED}Encrypted Call"), 0.0)
    c = tr.now()[1]
    assert c["private"] and c["emergency"] and c["encrypted"]


def test_noise_and_errors_change_nothing():
    tr = D.Tracker()
    for line in ("Sync: no sync", " SLOT 1 FLCO FEC ERR  (FEC ERR)",
                 " SLOT 1 SB/RC (FEC ERR) E: 2; I:44000000 D: 000; ",
                 "12:33:17 Sync: +DMR MS/DM MODE/MONO | Color Code=XX | VLC  ", "Total audio errors: 0", ""):
        assert tr.feed(line, 0.0) == []
    assert tr.now() == {1: None, 2: None}
