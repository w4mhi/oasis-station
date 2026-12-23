"""CORE's APRS Position row (plugins/aprs/history.py): GrayWolf's position log."""
from oasis.common import status
from oasis.plugins.aprs import history


def row(tmp_path, unit="ACTIVE", wanted=True, db=True, enabled=None):
    path = tmp_path / "graywolf-history.db"
    if db:
        path.write_bytes(b"SQLite format 3\x00")
    return history.core_row(unit_state=lambda u: unit, wanted=lambda: wanted, path=str(path), version=lambda: "0.14.14",
                            enabled=lambda: enabled)


def test_the_log_read_is_active(tmp_path):
    assert row(tmp_path) == {"state": "ACTIVE", "engine": "GRAYWOLF", "service": "aprs", "version": "0.14.14"}
    assert row(tmp_path, enabled=True)["state"] == "ACTIVE"


def test_the_log_turned_off_in_graywolf_is_amber_though_its_file_stays(tmp_path):
    # .46, 2026-10-11: GET /api/position-log -> {"enabled": true, "db_path": "/var/lib/graywolf/graywolf-history.db"}
    assert row(tmp_path, enabled=False) == {"state": "POS DB OFF", "engine": "GRAYWOLF", "service": "aprs"}


def test_graywolf_is_asked_once_a_minute(monkeypatch):
    monkeypatch.setattr(history, "_asked", {"at": None, "enabled": None})
    asked, clock = [], [1000.0]
    ask = lambda: asked.append(1) or False                        # noqa: E731
    now = lambda: clock[0]                                          # noqa: E731
    assert history.log_enabled(ask, now) is False and len(asked) == 1
    clock[0] += history.CHECK_S - 1
    assert history.log_enabled(ask, now) is False and len(asked) == 1
    clock[0] += 1
    history.log_enabled(ask, now)
    assert len(asked) == 2


def test_no_login_says_nothing(monkeypatch):
    from oasis.plugins.aprs import broadcast
    monkeypatch.setattr(broadcast, "client", lambda: None)
    assert history._ask() is None


def test_graywolf_running_without_its_log_is_amber(tmp_path):
    assert row(tmp_path, db=False)["state"] == "NO DATABASE"


def test_graywolf_down_is_red_unless_the_operator_stopped_it(tmp_path):
    assert row(tmp_path, unit="STOPPED")["state"] == "STOPPED"
    assert row(tmp_path, unit=None)["state"] == "STOPPED"            # systemd cannot be asked
    assert row(tmp_path, unit="STOPPED", wanted=False)["state"] == "OFF"


def test_core_takes_the_row_from_the_installed_plugin(monkeypatch):
    monkeypatch.setattr(history, "core_row", lambda: {"state": "ACTIVE", "engine": "GRAYWOLF"})
    assert status.core(set())["aprs"] == {"state": "NOT INSTALLED"}
    assert status.core({"aprs", "traffic"})["aprs"]["state"] == "ACTIVE"


def test_a_broken_row_never_takes_the_card_down(monkeypatch):
    def boom():
        raise OSError("gone")
    monkeypatch.setattr(history, "core_row", boom)
    assert status.core({"aprs"})["aprs"]["state"] == "STOPPED"


def test_syslog_says_when_the_position_log_goes_off_and_on_again():
    from oasis.plugins.aprs import flow
    said, answers = [], iter([True, None, False, False, True, None, True])
    f = flow.Flow([], lambda topic, data, level=None: said.append((topic, data["syslog"], level)), start=False,
                  log_enabled=lambda: next(answers))
    for _ in range(7):
        f.watch_log()
    assert said == [("aprs.position_log", "aprs.syslog.pos_db_off", "warning"),
                    ("aprs.position_log", "aprs.syslog.pos_db_on", "info")]


def test_off_at_the_first_look_is_said():
    from oasis.plugins.aprs import flow
    said = []
    f = flow.Flow([], lambda topic, data, level=None: said.append(data["syslog"]), start=False, log_enabled=lambda: False)
    f.watch_log()
    f.watch_log()
    assert said == ["aprs.syslog.pos_db_off"]
