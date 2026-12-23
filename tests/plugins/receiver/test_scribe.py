"""SCRIBE (the receiver.scribe option): where a transmission is cut for Whistle,
the transcript kept on the station, and oasis-scribe. Made-up audio and callsigns."""
import datetime
import json
import threading
import urllib.request

import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.receiver import scribe, scribe_cut, scribe_glossary, scribe_store, scribe_words  # noqa: E402

RATE = 48000


def speech(secs, breath_every=0):
    t = np.arange(int(secs * RATE)) / RATE
    x = (0.3 * np.sin(2 * np.pi * 300 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    if breath_every:
        for k in np.arange(breath_every, secs, breath_every):
            x[int(k * RATE):int((k + 0.5) * RATE)] *= 0.02
    return x


def cut(audio):
    c, out = scribe_cut.Cutter(RATE), []
    blocks = [audio[i:i + RATE // 10] for i in range(0, len(audio), RATE // 10)]
    for b in blocks:
        out += c.feed(b, True)
    for k in range(10):                                        # the squelch shuts: the hang, then the end
        out += c.feed(np.zeros(RATE // 10, np.float32), False, closed_s=(k + 1) * 0.1)
    return [p for kind, p in out if kind == "piece"], [p for kind, p in out if kind == "open"]


# -- the cutting ------------------------------------------------------------------------

def test_a_long_report_is_cut_at_breaths_into_one_transmission():
    pieces, opened = cut(speech(70, 4))
    assert len(opened) == 1 and {p.tx for p in pieces} == {1}
    assert [p.more for p in pieces] == [True] * (len(pieces) - 1) + [False]
    assert all(7 <= len(p.pcm) / RATE <= 9 for p in pieces[:-1]) and not any(p.cut for p in pieces)
    assert pieces[-1].total_s == pytest.approx(70, abs=0.6)


def test_no_pause_cuts_at_10_s_and_hears_the_last_second_again():
    pieces, _ = cut(speech(70))
    assert [round(len(p.pcm) / RATE) for p in pieces[:2]] == [10, 10]
    assert pieces[0].cut and pieces[1].skip_s == scribe_cut.OVERLAP_S
    assert pieces[-1].total_s == pytest.approx(70, abs=0.6)


def test_a_short_one_is_one_piece_with_its_preroll():
    pieces, _ = cut(speech(6))
    assert len(pieces) == 1 and not pieces[0].more and 6 <= len(pieces[0].pcm) / RATE <= 7.2


def repeater(*parts):
    """A repeater's audio: ("talk", s) speech, ("carrier", s) its hiss with nobody
    talking, ("tone", hz, s) a courtesy tone over the hiss."""
    rng, out = np.random.default_rng(7), []
    for part in parts:
        n = int(part[-1] * RATE)
        hiss = (0.08 * rng.standard_normal(n)).astype(np.float32)
        if part[0] == "talk":
            out.append(speech(part[-1]) + hiss)
        elif part[0] == "tone":
            out.append((0.2 * np.sin(2 * np.pi * part[1] * np.arange(n) / RATE)).astype(np.float32) + hiss)
        else:
            out.append(hiss)
    return np.concatenate(out)


def lines(audio, shut_after=False):
    c, out = scribe_cut.Cutter(RATE), []
    for i in range(0, len(audio) - RATE // 10 + 1, RATE // 10):
        out += c.feed(audio[i:i + RATE // 10], True)
    for k in range(10 if shut_after else 0):
        out += c.feed(np.zeros(RATE // 10, np.float32), False, closed_s=(k + 1) * 0.1)
    return out


def test_a_courtesy_tone_ends_the_line_though_the_next_station_keyed_first():
    out = lines(repeater(("talk", 6), ("carrier", 1.5), ("tone", 1102, 0.13), ("carrier", 1.2), ("talk", 5)), True)
    opened = [w for k, w in out if k == "open"]
    ended = [w for k, w in out if k == "piece" and not w.more]
    assert opened == [1, 2] and [p.tx for p in ended] == [1, 2]
    assert len(ended[0].pcm) / RATE < 6.4 + 0.4 + scribe_cut.KEEP_S + 0.05    # the carrier and the tone left out


def test_a_quiet_station_after_the_tone_is_heard_from_its_first_word():
    rng = np.random.default_rng(5)
    quiet = speech(5) * 0.5 + (0.08 * rng.standard_normal(5 * RATE)).astype(np.float32)   # barely over the hiss
    out = lines(np.concatenate([repeater(("talk", 4), ("carrier", 1), ("tone", 1102, 0.13), ("carrier", 1)), quiet]),
                True)
    assert [w for k, w in out if k == "open"] == [1, 2]
    second = [w for k, w in out if k == "piece" and w.tx == 2]
    assert len(second[-1].pcm) / RATE >= 5


def test_a_piece_trimmed_to_nothing_is_no_words_not_a_crash():
    assert len(scribe.to16k(np.zeros(0, np.float32), RATE)) == 0


def test_a_two_note_tone_ends_it_too():
    out = lines(repeater(("talk", 4), ("carrier", 1), ("tone", 1640, 0.1), ("tone", 1220, 0.1), ("carrier", 1),
                         ("talk", 3)))
    assert [w for k, w in out if k == "open"] == [1, 2]


def test_a_vowel_after_a_pause_and_a_tone_inside_speech_cut_nothing():
    out = lines(repeater(("talk", 4), ("carrier", 1), ("tone", 530, 0.2), ("talk", 4),
                         ("tone", 1102, 0.13), ("talk", 4)), True)
    assert [w for k, w in out if k == "open"] == [1]


def test_the_repeaters_tail_after_its_tone_opens_no_line():
    burst = (0.4 * np.random.default_rng(3).standard_normal(int(0.4 * RATE))).astype(np.float32)
    out = lines(np.concatenate([repeater(("talk", 4), ("carrier", 1.5), ("tone", 1102, 0.13), ("carrier", 0.7)), burst]),
                True)
    assert [w for k, w in out if k == "open"] == [1]


def test_words_marked_unsure_and_the_overlap_left_out():
    words = [{"word": "Roger,", "start": 0.0, "end": 0.4, "probability": 0.9},
             {"word": "fife", "start": 0.5, "end": 0.8, "probability": 0.3},
             {"word": "nine.", "start": 0.9, "end": 1.3, "probability": 0.95}]
    assert scribe_cut.marked(words) == "Roger, ~fife~ nine."
    assert scribe_cut.marked(words, skip_s=1.0) == "~fife~ nine."       # "Roger," ended early in the second heard again


# -- the transcript ---------------------------------------------------------------------

LINE = {"id": "2026-10-22-191648-1", "day": "2026-10-22", "t": "19:16:48", "hz": 441.825, "dur": 7.0, "db": 30.1,
        "text": "N0ABC, this is ~W~ for N0CALL still there."}


def test_a_line_is_kept_by_day_and_a_word_corrected_keeps_it_as_heard(tmp_path):
    s = scribe_store.Store(tmp_path)
    s.add(LINE)
    fixed = s.correct(LINE["id"], "Whiskey", word=3)
    assert fixed["text"].split()[3] == "^Whiskey^" and fixed["heard_marked"] == LINE["text"]
    assert s.lines("2026-10-22")[0]["text"] == fixed["text"]
    assert s.correct("2026-10-22-000000-9", "x") is None and s.correct(LINE["id"], "", word=0) is None


def test_a_whole_line_rewritten_is_edited_and_saved_with_its_flags(tmp_path):
    s = scribe_store.Store(tmp_path)
    s.add({**LINE, "db": 12})                                            # weak: under 15 dB
    s.correct(LINE["id"], "N0ABC this is N0CALL, still there.")
    text = scribe_store.saved(s.lines("2026-10-22"))
    assert text.startswith("19:16:48  441.825  7.0 s  +12 dB  [WEAK COPY] [EDITED] N0ABC this is N0CALL")
    assert "as heard: N0ABC, this is W for N0CALL still there." in text


def test_weak_copy_is_how_it_was_heard():
    assert scribe_store.weak({"db": 30, "text": "~a~ ~b~ ~c~ d e"}) is True             # 60 % unsure
    assert scribe_store.weak({"db": 30, "text": "a b c", "heard_marked": "~a~ ~b~ c"}) is True
    assert scribe_store.weak({"db": 30, "text": "a ~b~ c d e"}) is False


def test_old_days_go_and_how_long_is_the_stations_rule(tmp_path):
    s = scribe_store.Store(tmp_path)
    for day in ("2026-09-01", "2026-10-01", "2026-10-22"):
        s.add({**LINE, "id": f"{day}-000000-1", "day": day})
    assert s.prune(30, today=datetime.date(2026, 10, 22)) == ["2026-09-01"]
    assert s.days() == ["2026-10-22", "2026-10-01"]
    assert scribe_store.keep_days(tmp_path) == 30
    scribe_store.set_keep_days(365, tmp_path)
    assert scribe_store.keep_days(tmp_path) == 365
    for bad in (0, 367, True, "30"):
        with pytest.raises(ValueError):
            scribe_store.set_keep_days(bad, tmp_path)


# -- oasis-scribe -----------------------------------------------------------------------

@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    written = []

    def write(x):
        written.append(len(x) / 16000)
        return [{"word": "N0CALL", "start": 0, "end": 0.5, "probability": 0.9},
                {"word": "over.", "start": 0.6, "end": 1.0, "probability": 0.4}]
    st = scribe.Station(store=scribe_store.Store(tmp_path), write=write)
    st.events = []
    st.publish = lambda ev: st.events.append(ev)
    return st, written


def test_off_at_first_kept_over_a_restart_but_a_reboot_stops_it(station, monkeypatch):
    st, _ = station
    assert st.on is False
    st.set_on(True)
    assert scribe.Station(store=st.store).on is True                 # oasis-scribe restarted, the same boot
    monkeypatch.setattr(scribe.sysinfo, "boot_id", lambda: "another-boot")
    assert scribe.Station(store=st.store).on is False                # rebooted: a clean cut


def test_it_writes_in_any_mode_but_dmr(station):
    st, _ = station
    st.set_on(True)
    st.frame({"mode": "NFM", "tuned_hz": 146520000})
    assert st.writing()
    st.frame({"mode": "DMR"})
    assert not st.writing()


def test_pieces_grow_one_line_kept_when_the_transmission_ends(station):
    st, written = station
    when = datetime.datetime(2026, 10, 22, 19, 16, 48)
    p1 = scribe_cut.Piece(np.zeros(RATE * 21, np.float32), RATE, 1, 1, 21.0, True, False, 0.0)
    p2 = scribe_cut.Piece(np.zeros(RATE * 5, np.float32), RATE, 1, 2, 26.0, False, False, 0.0)
    st.written(p1, when, 146520000, 33.0, "NFM")
    st.written(p2, when, 146520000, 33.0, "NFM")
    kinds = [e["kind"] for e in st.events]
    assert kinds == ["piece", "line"]
    line = st.events[-1]["line"]
    assert line["text"] == "N0CALL ~over.~ N0CALL ~over.~" and line["dur"] == 26.0
    assert line["calls"] == [{"call": "N0CALL", "speaker": False}]
    assert st.store.lines("2026-10-22") == [line] and written == pytest.approx([21, 5], abs=0.1)


def test_a_word_is_corrected_while_still_talking_and_the_next_pieces_go_after_it(station):
    # The maintainer, 2026-10-23: with 10 s pieces a word is read, and fixed, before the over ends.
    st, _ = station
    when = datetime.datetime(2026, 10, 23, 19, 16, 48)
    piece = lambda n, more: scribe_cut.Piece(np.zeros(RATE * 8, np.float32), RATE, 1, n, 8.0 * n, more, False, 0.0)  # noqa: E731
    st.written(piece(1, True), when, 146520000, 33.0, "NFM")
    lid = st.events[-1]["line"]["id"]
    assert st.correct(lid, "over the whole line") is None                # the pencil waits for the end
    fixed = st.correct(lid, "over", 1)
    assert fixed["text"] == "N0CALL ^over.^" and st.events[-1] == {"kind": "piece", "line": fixed}
    st.written(piece(2, False), when, 146520000, 33.0, "NFM")
    line = st.store.lines("2026-10-23")[0]
    assert line["text"] == "N0CALL ^over.^ N0CALL ~over.~"
    assert line["heard_marked"] == "N0CALL ~over.~ N0CALL ~over.~" and not line.get("edited")


def test_changes_only_from_loopback_without_a_page(station):
    st, _ = station
    srv = scribe.Server(st, ("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        req = urllib.request.Request(url + "/control", data=json.dumps({"on": True}).encode(), method="POST")
        assert json.load(urllib.request.urlopen(req, timeout=5))["on"] is True
        req = urllib.request.Request(url + "/control", data=json.dumps({"on": False}).encode(), method="POST",
                                     headers={"Origin": "http://evil.example"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 403 and st.on is True
    finally:
        srv.shutdown()



# -- the words (configuration/receiver/scribe-words.json) ---------------------------------

WORDS = scribe_words.load()


def calls(text):
    return [("*" if c["speaker"] else "") + c["call"] for c in scribe_words.callsigns(text, WORDS)]


def test_callsigns_plain_phonetic_or_mixed_the_speaker_first():
    # Lines as Whistle wrote them on .46 (2026-10-22), callsigns made up.
    assert calls("KJ0 ABC, this is W for MHI still there.") == ["*W4MHI", "KJ0ABC"]
    assert calls("This is whiskey for my hotel India. Is anyone there?") == ["*W4MHI"]
    assert calls("N0CALL from N0ABC. You are five by nine here. Over.") == ["*N0ABC", "N0CALL"]
    assert calls("N0ABC, N0CALL. Go ahead.") == ["N0ABC", "N0CALL"]
    assert calls("N0ABC, this is N0CALL, still there?") == ["*N0CALL", "N0ABC"]
    assert calls("This is Kio Zero Alfa Bravo Charlie.") == ["*K0ABC"]          # Kilo, said fast
    # The 2026-10-22 net (calls made up): Whistle's spellings of a fast talker.
    assert calls("Okay, we picked up November 0. Each XR, out there.") == ["N0HXR"]
    assert calls("Dave and K. B. 0, A. B. C. Rich.") == ["KB0ABC"]
    assert calls("November 0, Hotel XVI, out there.") == ["N0H"]
    assert calls("What's he doing? Monsieur Tango, N0ABC. Go ahead.") == ["N0ABC"]
    assert calls("Any other short timers, come now, please, for N0CALL Chicago.") == ["*N0CALL"]
    assert calls("Thanks for checking in. Each of you.") == []
    assert calls("This is N0 age X-ray Romeo.") == ["*N0HXR"]
    assert calls("Age is just a number.") == []
    assert calls("This is Quapek Zero Tangle Alfa Bravo.") == ["*Q0TAB"]
    assert calls("What a tangle of cables.") == []
    assert calls("This is November Zero Kenneth Romeo Mike.") == ["*N0QRM"]
    assert calls("N0ABC Kenneth, good morning.") == ["N0ABC"]           # a name after a whole call
    assert calls("Kenneth, are you there?") == []
    assert calls("kil mic zero Alfa Bravo Charlie") == ["KM0ABC"]
    assert calls("My mic is open.") == []


def test_a_call_written_in_parts_is_written_whole_as_its_pill():
    # .46, 2026-10-23: "KJ0 AB" in the text, KJ0AB on the pill.
    def j(text):
        return scribe_words.joined(text, scribe_words.callsigns(text, WORDS))
    assert j("This is KJ0 AB, over.") == "This is KJ0AB, over."
    assert j("K0 ~ABC~ go ahead") == "~K0ABC~ go ahead"
    assert j("Kilo Mike zero Alfa Bravo Charlie.") == "Kilo Mike zero Alfa Bravo Charlie."
    assert j("Channel 7 is OK.") == "Channel 7 is OK."
    assert calls("with different call sign, K0 XYZ, kilo 0, xray, yankee, zulu.") == ["K0XYZ"]
    assert calls("This is ~november~ zero charlie alpha lima lima.") == ["*N0CALL"]
    assert calls("I can hear you. A test.") == []


def test_a_word_added_to_the_file_is_heard_at_the_next_start(tmp_path):
    f = tmp_path / "w.json"
    f.write_text(json.dumps({"letters": {"kilo": "K"}, "digits": {"zero": "0"}, "speaker": ["this is"]}))
    w = scribe_words.load(f)
    assert scribe_words.callsigns("this is kilo zero bravo bravo.", w) == []          # "bravo" not in the file yet
    f.write_text(json.dumps({"letters": {"kilo": "K", "bravo": "B"}, "digits": {"zero": "0"}, "speaker": ["this is"]}))
    assert scribe_words.callsigns("this is kilo zero bravo bravo.", scribe_words.load(f)) == [{"call": "K0BB", "speaker": True}]


def test_a_broken_file_finds_nothing_and_never_stops_scribe(tmp_path):
    f = tmp_path / "w.json"
    f.write_text("{ not json")
    w = scribe_words.load(f)
    assert w["letters"] == {} and scribe_words.callsigns("N0CALL here", w) == [{"call": "N0CALL", "speaker": False}]
    f.write_text(json.dumps({"letters": {"kilo": "KK", "x": 5}, "digits": {"zero": "O"}}))
    assert scribe_words.load(f)["letters"] == {} and scribe_words.load(f)["digits"] == {}


def test_each_start_keeps_a_copy_when_the_words_changed(tmp_path):
    first = scribe_words.keep(WORDS, tmp_path, now=datetime.datetime(2026, 10, 22, 20, 0, 0))
    assert first and scribe_words.keep(WORDS, tmp_path) is None                    # the same: no new copy
    changed = dict(WORDS, speaker=WORDS["speaker"] + ["here"])
    for k in range(scribe_words.KEPT + 3):
        scribe_words.keep(dict(changed, n=[k]), tmp_path, now=datetime.datetime(2026, 10, 23, 0, 0, k))
    assert len(list(scribe_words.backups(tmp_path).glob("*.json"))) == scribe_words.KEPT


def test_pages_get_the_phonetics_and_the_sound_alikes():
    p = scribe_words.for_pages(WORDS)
    assert {"Papa", "X-ray", "Whiskey", "Zero", "Nine"} <= set(p["phonetics"]) and "Wisky" not in p["phonetics"]
    assert p["heard_as"]["rectangle"] == "Tango"


def listen_through(st, audio, at=None, then=None):
    """oasis-scribe's own listening loop over made-up audio, the squelch open all
    along (a broadcast, or the squelch wide open); then() at `at` seconds."""
    pcm = (audio * 32767).astype("<i2").tobytes()
    st.on, st.mode = True, "NFM"

    class Stream:
        pos = 0

        def read(self, n):
            secs = self.pos / 2 / RATE
            while not st.work.empty():                        # the writer keeps up, as on the station
                st.written(*st.work.get())
            if at is not None and abs(secs - at) < 0.05:
                then()
            with st.lock:
                st.squelch.update(open=True, since=None, peak=30)
            c = pcm[self.pos:self.pos + n]
            self.pos += n
            return c
    st._cut(Stream(), RATE)
    while not st.work.empty():
        st.written(*st.work.get())
    return st.store.lines(datetime.date.today().isoformat())


def test_stop_ends_the_transmission_and_keeps_it(station):
    # .46, 2026-10-22: STOP on an open squelch dropped all that had been written.
    st, written = station
    lines = listen_through(st, speech(40, 7), at=25.0, then=lambda: st.set_on(False))
    assert len(lines) == 1 and not st.growing
    assert lines[0]["dur"] == pytest.approx(25.4, abs=0.6)                # up to STOP, the pre-roll with it
    assert len(written) == 4                                              # three pieces cut at breaths, then the rest


def test_each_over_opens_and_ends_by_its_lines_id_so_pages_never_mix_two(station):
    # .46, 2026-10-23: a finished line set the window back to LISTENING while the next over was heard.
    st, _ = station
    lines = listen_through(st, repeater(("talk", 4), ("carrier", 1), ("tone", 1102, 0.13), ("carrier", 1), ("talk", 4)))
    ev = [(e["kind"], e.get("id") or (e.get("line") or {}).get("id")) for e in st.events
          if e["kind"] in ("open", "end", "line")]
    opened = [i for k, i in ev if k == "open"]
    assert len(opened) == 2 and [i for k, i in ev if k == "end"] == opened
    assert [i for k, i in ev if k == "line"] == opened == [line["id"] for line in lines]
    assert ev.index(("end", opened[0])) < ev.index(("open", opened[1]))
    assert not st.ended and st.hello()["ended"] == [] and st.hello()["heard"] is None


def test_the_cutter_hands_over_what_it_holds():
    c = scribe_cut.Cutter(RATE)
    assert c.end() is None
    c.feed(np.zeros(RATE // 10, np.float32), True)
    last = c.end()
    assert last.more is False and c.end() is None


def test_clear_mid_transmission_leaves_nothing(station):
    st, _ = station
    assert listen_through(st, speech(40, 7), at=25.0, then=st.clear) == [] and not st.growing


def test_clear_deletes_todays_lines_and_the_one_being_heard(station):
    st, _ = station
    today = datetime.date.today().isoformat()
    st.store.add({"id": f"{today}-000000-1", "day": today, "t": "00:00:00", "hz": 1.0, "dur": 1, "db": 30, "text": "N0CALL"})
    st.hearing = ("cutter", 7)
    st.clear()
    assert st.store.lines(today) == [] and st.hello()["lines"] == [] and st.events[-1] == {"kind": "clear"}
    assert ("cutter", 7) in st.dropped


def test_a_lines_x_deletes_it(station):
    st, _ = station
    st.store.add({**LINE})
    st.store.add({**LINE, "id": "2026-10-22-191700-2"})
    assert st.delete(LINE["id"]) is True and st.events[-1] == {"kind": "gone", "id": LINE["id"]}
    assert [ln["id"] for ln in st.store.lines("2026-10-22")] == ["2026-10-22-191700-2"]
    assert st.delete(LINE["id"]) is False


# -- the glossary (data/receiver/scribe-glossary.json; made-up names) -------------------

TERMS = ["Lakeview", "Ridgefield", "Example Valley", "short timers", "Carlton"]


def test_an_unsure_word_that_sounds_like_a_term_is_written_as_it():
    assert scribe_glossary.match("Rigefeld", TERMS) == "Ridgefield"
    assert scribe_glossary.match("Lake few", TERMS) == "Lakeview"
    assert scribe_glossary.match("Karlton", TERMS) == "Carlton"
    assert scribe_glossary.match("Lakeview", TERMS) is None                 # already the word
    assert [scribe_glossary.match(w, TERMS) for w in ("the", "and", "checking", "mobile", "nation")] == [None] * 5


def test_only_unsure_words_change_and_the_heard_word_is_kept_with_them():
    text = "from ~Rigefeld,~ the ~Lake~ ~few~ repeater, Karlton here"
    out = scribe_glossary.applied(text, TERMS)
    assert out == "from =Ridgefield|Rigefeld=, the =Lakeview|Lake_few= repeater, Karlton here"
    assert scribe_store.plain(out) == "from Ridgefield, the Lakeview repeater, Karlton here"
    assert scribe_glossary.as_heard(out) == "from Rigefeld, the Lake few repeater, Karlton here"
    assert scribe_glossary.applied(text, []) == text


def test_the_list_is_kept_clean_and_once(tmp_path):
    assert scribe_glossary.load(tmp_path) == []
    assert scribe_glossary.save(["  Lakeview ", "lakeview", "Example  Valley"], tmp_path) == ["Example Valley", "Lakeview"]
    assert scribe_glossary.add("Carlton", tmp_path) == ["Carlton", "Example Valley", "Lakeview"]
    for bad in ("ab", "x" * 41, "a=b|c", "North_Bend", "<b>", ""):
        with pytest.raises(ValueError):
            scribe_glossary.save([bad], tmp_path)
    assert scribe_glossary.load(tmp_path) == ["Carlton", "Example Valley", "Lakeview"]


def test_save_marks_a_glossary_word_and_keeps_it_as_heard():
    line = dict(LINE, text="N0ABC from =Ridgefield|Rigefeld=, over.", weak=False)
    out = scribe_store.saved([line])
    assert "N0ABC from [glossary: Ridgefield], over." in out and "as heard: N0ABC from Rigefeld, over." in out


def test_a_glossary_word_counts_unsure_for_weak_copy():
    assert scribe_store.unsure_share("=Ridgefield|Rigefeld= ~x~ a b") == 0.5


def test_the_writer_uses_the_glossary_and_reads_it_again_when_it_changes(station, tmp_path):
    st, _ = station
    st.write = lambda x: [{"word": "from", "start": 0, "end": 0.3, "probability": 0.9},
                          {"word": "Rigefeld.", "start": 0.4, "end": 0.9, "probability": 0.3}]
    piece = lambda n: scribe_cut.Piece(np.zeros(RATE * 2, np.float32), RATE, n, 1, 2.0, False, False, 0.0)  # noqa: E731
    when = datetime.datetime(2026, 10, 23, 19, 0, 0)
    st.written(piece(1), when, 441825000, 30.0, "NFM")
    assert st.events[-1]["line"]["text"] == "from ~Rigefeld.~"
    scribe_glossary.save(TERMS, tmp_path)
    st.written(piece(2), when, 441825000, 30.0, "NFM")
    assert st.events[-1]["line"]["text"] == "from =Ridgefield|Rigefeld=."



def test_pieces_left_by_a_stopped_daemon_are_deleted_and_nothing_else(tmp_path):
    # .46, 2026-10-24: two pieces' WAVs were left in /tmp after a STOP mid-piece; SCRIBE keeps no audio.
    (tmp_path / f"{scribe.PIECE_PREFIX}abc.wav").write_bytes(b"RIFF")
    (tmp_path / f"{scribe.PIECE_PREFIX}def.wav").write_bytes(b"RIFF")
    (tmp_path / "tmpother.wav").write_bytes(b"RIFF")
    (tmp_path / f"{scribe.PIECE_PREFIX}notes.txt").write_text("x")
    assert scribe.sweep_pieces(str(tmp_path)) == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{scribe.PIECE_PREFIX}notes.txt", "tmpother.wav"]


def test_a_piece_for_whistle_carries_the_prefix_and_is_gone_after(tmp_path, monkeypatch):
    monkeypatch.setattr(scribe.tempfile, "tempdir", str(tmp_path))
    seen = []

    def run(cmd, **_):
        seen.append(cmd[cmd.index("--audio") + 1])
        raise scribe.subprocess.TimeoutExpired(cmd, 1)
    assert scribe.needle(np.zeros(1600, np.float32), home=str(tmp_path), run=run) == []
    assert seen[0].startswith(str(tmp_path / scribe.PIECE_PREFIX)) and list(tmp_path.iterdir()) == []
