"""MONITOR's summary for the kiosk (receiver/summary.py): MAIN's columns, the calls, the view."""
from oasis.plugins.receiver import summary as S


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def run(sm, clock, seconds, db, is_open, step=0.1):
    for _ in range(int(round(seconds / step))):
        sm.feed(db, is_open)
        clock.t += step


def test_a_column_keeps_its_strongest_level_and_a_quiet_one_is_none():
    clock = Clock(1_000_000.0)                       # on a column's start
    sm = S.Summary(clock)
    run(sm, clock, 3.9, 12.0, False)
    clock.t = 1_000_004.0
    sm.feed(18.0, False)                              # the next column starts: the first closes at 12
    clock.t += S.COLUMN_S * 2                         # the receiver skipped a column
    sm.feed(None, False)
    cols = sm.view({})["cols"]
    assert cols[0] == 12.0 and cols[1] == 18.0 and cols[2] is None


def test_only_the_last_columns_are_kept():
    clock = Clock()
    sm = S.Summary(clock)
    run(sm, clock, S.COLUMN_S * (S.COLUMNS + 10), 5.0, False, step=1.0)
    assert len(sm.view({})["cols"]) == S.COLUMNS


def test_a_call_is_an_opening_held_a_second_and_a_blip_is_not():
    clock = Clock()
    sm = S.Summary(clock)
    run(sm, clock, 0.4, 20.0, True)                   # a blip
    run(sm, clock, 2, 1.0, False)
    run(sm, clock, 3, 20.0, True)                     # a call
    run(sm, clock, 1, 1.0, False)
    v = sm.view({})
    assert v["calls"] == 1 and abs(v["last_call"] - (clock.t - 1)) <= 1


def test_calls_older_than_thirty_minutes_drop_out_and_one_open_now_counts():
    clock = Clock()
    sm = S.Summary(clock)
    run(sm, clock, 2, 20.0, True)
    run(sm, clock, 1, 1.0, False)
    clock.t += S.CALLS_S
    assert sm.view({})["calls"] == 0
    run(sm, clock, 2, 20.0, True)                     # still talking
    v = sm.view({})
    assert v["calls"] == 1 and v["last_call"] == int(clock.t - 0.1)


def test_the_view_carries_the_dial_from_the_engine():
    v = S.Summary(Clock()).view({"tuned_hz": 146520000, "mode": "NFM", "squelch_open": True, "squelch_db": 6.0,
                                 "source": "pluto", "serial": None})
    assert (v["hz"], v["mode"], v["open"], v["sql_db"], v["source"]) == (146520000, "NFM", True, 6.0, "pluto")


def test_the_view_carries_rds_only_while_it_decodes_and_only_what_the_card_shows():
    sm = S.Summary(clock=lambda: 1000.0)
    rds = {"state": "decoding", "ps": "NEWS 949", "pty": 3, "rt": "News at the top of the hour", "pi": "1234", "af": [94.9]}
    assert sm.view({"rds": rds})["rds"] == {"state": "decoding", "pty": 3, "rt": "News at the top of the hour", "from_hz": None}
    assert sm.view({"rds": {"state": "searching"}})["rds"] is None
    assert sm.view({})["rds"] is None


def test_publishing_sends_the_view_and_waits_while_the_station_is_down():
    sent = []

    class Pub:
        connected = False

        def due(self):
            return True

        def connect(self):
            self.connected = len(sent) >= 0 and bool(calls)
            calls.append(1)
            return self.connected

        def send(self, topic, data):
            sent.append((topic, data))
            return True

    class Eng:
        def status(self):
            return {"tuned_hz": 1, "mode": "NFM"}

    calls, rounds = [], iter([False, False, True])
    S.publish_forever(S.Summary(Clock()), Eng(), lambda: next(rounds), publisher=Pub(), every=0)
    assert calls == [1, 1] and [t for t, _ in sent] == [S.LEVEL_TOPIC, S.TOPIC]


def test_the_level_is_the_strongest_since_the_last_read_and_the_squelch_now():
    sm = S.Summary(Clock())
    assert sm.level() == {"db": None, "open": False}
    sm.feed(12.0, False)
    sm.feed(21.46, True)
    sm.feed(8.0, True)
    assert sm.level() == {"db": 21.5, "open": True}
    assert sm.level()["db"] is None                   # read: nothing since


def test_the_summary_goes_every_column_and_the_level_every_quarter_second():
    sent = []

    class Pub:
        connected = True

        def send(self, topic, data):
            sent.append(topic)
            return True

    class Eng:
        def status(self):
            return {}

    per = round(S.COLUMN_S / S.LEVEL_S)
    rounds = iter([False] * (per * 2) + [True])
    S.publish_forever(S.Summary(Clock()), Eng(), lambda: next(rounds), publisher=Pub(), every=0)
    assert sent.count(S.LEVEL_TOPIC) == per * 2 and sent.count(S.TOPIC) == 2 and S.LEVEL_S == 0.25
