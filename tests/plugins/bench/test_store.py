import pytest

from oasis.plugins.bench import store


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))


GOOD = {"label": "attic", "environment": "roof whip", "serial": "00000001", "model": "V4",
        "freq_hz": 144_390_000, "gain": 37.2, "ppm": 5, "fir": 3, "vol": 0.5,
        "decoder": "direwolf", "per_min": 14, "level": 52}


def test_sweeps_keep_the_newest_twenty():
    ids = [store.save_sweep({"serial": "1", "lo_hz": 1, "hi_hz": 2, "bins": [1.0]}) for _ in range(23)]
    kept = [s["id"] for s in store.sweeps()]
    assert len(kept) == 20 and ids[-1] in kept and ids[0] not in kept
    assert kept == ids[::-1][:20]                       # newest first, by save order
    assert "bins" not in store.sweeps()[0] and store.sweep(ids[-1])["bins"] == [1.0]
    assert store.sweep("../../etc/passwd") is None


def test_relabel_and_delete_a_sweep():
    i = store.save_sweep({"serial": "1", "bins": [1.0]})
    store.relabel(i, "roof")
    assert store.sweeps()[0]["label"] == "roof"
    store.delete_sweep(i)
    assert store.sweeps() == [] and store.sweep(i) is None


def test_records_round_trip_through_export_and_import():
    rec = store.save_record(GOOD)
    assert rec["id"] and rec["at"]
    doc = store.export()
    store.delete_record(rec["id"])
    assert store.records() == []
    assert store.import_(doc) == 1 and store.records()[0]["gain"] == 37.2


def test_a_bad_record_is_refused_and_nothing_is_imported():
    bad = dict(GOOD, gain=34.2)
    with pytest.raises(ValueError, match="gain"):
        store.save_record(bad)
    with pytest.raises(ValueError):
        store.import_({"oasis_bench": 1, "records": [GOOD, bad]})
    assert store.records() == []


def test_a_corrupt_records_file_is_never_overwritten():
    store.records_path().parent.mkdir(parents=True)
    for junk in ("{not json", '{"a": 1}'):
        store.records_path().write_text(junk)
        for call in (lambda: store.save_record(GOOD), lambda: store.delete_record("x"),
                     lambda: store.import_({"oasis_bench": 1, "records": [GOOD]})):
            with pytest.raises(ValueError, match="records"):
                call()
        assert store.records_path().read_text() == junk
        assert store.records() == []


def test_records_are_capped_and_hand_edits_do_not_crash():
    doc = {"oasis_bench": 1, "records": [GOOD] * 500}
    assert store.import_(doc) == 500
    with pytest.raises(ValueError, match="records"):
        store.save_record(GOOD)
    with pytest.raises(ValueError, match="records"):
        store.import_({"oasis_bench": 1, "records": [GOOD]})
    assert len(store.records()) == 500
    store.records_path().write_text('["junk", {"id": "a1"}]')
    assert store.delete_record("a1") is True and store.records() == []


@pytest.mark.parametrize("serial,ok", [("00000001", True), ("rtl-sdr_2", True), ("A" * 32, True),
                                       ("A" * 33, False), ("", False), ("../x", False), ("a b", False)])
def test_a_serial_may_carry_dashes_and_underscores(serial, ok):
    if ok:
        assert store.save_record(dict(GOOD, serial=serial))["serial"] == serial
    else:
        with pytest.raises(ValueError, match="serial"):
            store.save_record(dict(GOOD, serial=serial))


@pytest.mark.parametrize("fir,ok", [(None, True), (0, True), (9, True), (10, False), (-1, False),
                                    ("3", False), (True, False)])
def test_fir_is_off_or_0_to_9(fir, ok):
    if ok:
        assert store.valid_record(dict(GOOD, fir=fir))["fir"] == fir
    else:
        with pytest.raises(ValueError, match="fir"):
            store.valid_record(dict(GOOD, fir=fir))
    without = {k: v for k, v in GOOD.items() if k != "fir"}
    with pytest.raises(ValueError, match="fir"):            # absent is not off: off is an explicit null
        store.valid_record(without)


STEPS = [{"stage": "fir", "value": None, "per_min": 7, "level": 34}, {"stage": "fir", "value": 7, "per_min": 8, "level": 34},
         {"stage": "gain", "value": 37.2, "per_min": 5, "level": 40}, {"stage": "ppm", "value": -3, "per_min": 4, "level": 41}]


def test_a_tune_record_keeps_every_step_through_export_and_import():
    rec = store.save_record(dict(GOOD, steps=STEPS, step_s=120))
    assert rec["steps"] == STEPS and rec["step_s"] == 120
    doc = store.export()
    store.delete_record(rec["id"])
    assert store.import_(doc) == 1 and store.records()[0]["steps"] == STEPS
    assert "steps" not in store.save_record(GOOD)                       # LISTEN's and older records have none


def test_a_bad_step_is_refused():
    for steps, field in ((["x"], "steps"), ([dict(STEPS[0], stage="vol")], "steps"), ([dict(STEPS[2], value=34.2)], "steps"),
                         ([dict(STEPS[0], level=101)], "steps"), ([STEPS[0]] * (store.MAX_STEPS + 1), "steps")):
        with pytest.raises(ValueError, match=field):
            store.save_record(dict(GOOD, steps=steps, step_s=60))
    with pytest.raises(ValueError, match="step_s"):
        store.save_record(dict(GOOD, steps=STEPS))


def test_a_vol_step_is_kept_and_an_off_grid_volume_refused():
    vol = {"stage": "vol", "value": 0.5, "per_min": 9, "level": 25}
    assert store.save_record(dict(GOOD, steps=STEPS + [vol], step_s=60))["steps"][-1] == vol
    with pytest.raises(ValueError, match="steps"):
        store.save_record(dict(GOOD, steps=[dict(vol, value=0.35)], step_s=60))
