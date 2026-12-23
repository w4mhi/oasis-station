"""DIAG's reading of a service (common/diag.py): the gates in the reconciler's
order, the verdict and who holds it; secrets masked; the journal's lines and
the first error; a host file's state."""
from oasis.common import diag

SVC = {"id": "adsb", "installed": True, "feeder": {"device": "rtl-1", "port": "rx"}, "present": True, "running": True,
       "transmits": False, "units": ["dump1090-fa.service"], "measures": True, "flowing": True}
UP = {"dump1090-fa.service": "active"}


def read(states=UP, **changes):
    return diag.explain(dict(SVC, **changes), states)


def answers(out):
    return dict(out["gates"])


def test_a_running_service_passes_every_gate_it_is_asked():
    out = read()
    assert (out["verdict"], out["owner"], out["held"]) == ("running", "running", None)
    assert answers(out) == {"installed": "yes", "connected": "yes", "present": "yes", "operator": "yes", "safety": "yes",
                            "with": "skip", "human": "skip", "units": "yes", "data": "yes"}


def test_nothing_to_run_is_not_a_fault():
    assert read(installed=False)["owner"] == "nothing"
    assert (read(feeder=None)["verdict"], read(feeder=None)["owner"]) == ("no_device", "nothing")
    # Its device is connected but gone: the hardware's business, never DIAG's.
    out = read(present=False, states={"dump1090-fa.service": "failed"})
    assert (out["verdict"], out["owner"], out["held"]) == ("absent", "nothing", "present")
    assert answers(out)["units"] == "off"                   # never reached


def test_the_first_no_holds_it_and_the_rest_are_not_reached():
    out = read(running=False, states={"dump1090-fa.service": "inactive"})
    assert (out["verdict"], out["owner"], out["held"]) == ("stopped", "operator", "operator")
    assert [a for _, a in out["gates"]] == ["yes", "yes", "yes", "no", "off", "off", "off", "off", "off"]


def test_safety_and_the_operator_write_the_same_intent_and_are_told_apart():
    out = read(running=False, stopped_by="safety", states={"dump1090-fa.service": "inactive"})
    assert (out["verdict"], out["owner"]) == ("safety", "system")
    assert answers(out)["operator"] == "yes"
    # Safety holds the station: a service that is down is not started, and that is why.
    assert read(holds=True, states={"dump1090-fa.service": "failed"})["verdict"] == "safety"
    assert read(holds=True)["verdict"] == "running"         # one still up is left running


def test_a_transmitting_service_nobody_started_is_paused():
    tx = dict(transmits=True, units=["pat.service"], measures=False)
    assert read({"pat.service": "inactive"}, **tx)["verdict"] == "paused"
    assert read({"pat.service": "active"}, started=True, **tx)["verdict"] == "running"
    for free in ({"unattended": True}, {"via": "feed"}, {"runs_alone": True}):
        assert answers(read({"pat.service": "active"}, **tx, **free))["human"] == "skip", free


def test_a_unit_down_is_the_services_own():
    out = read({"dump1090-fa.service": "failed"})
    assert (out["verdict"], out["owner"], out["held"]) == ("down", "service", "units")
    assert answers(out)["data"] == "off"


def test_silent_is_the_services_own_and_an_unknown_flow_holds_nothing():
    assert (read(flowing=False)["verdict"], read(flowing=False)["owner"]) == ("silent", "service")
    out = read(flowing=None)
    assert out["verdict"] == "running" and answers(out)["data"] == "wait"


def test_what_nobody_can_tell_is_the_systems_never_a_fault():
    assert read(present=None)["verdict"] == "presence_unknown"
    assert read({"dump1090-fa.service": None})["verdict"] == "units_unknown"
    assert read(busy=True)["verdict"] == "busy"
    for change in ({"present": None}, {"busy": True}):
        assert read(**change)["owner"] == "system"


def test_a_chain_is_judged_by_every_unit_and_a_plain_service_by_its_first():
    chain = dict(chain=True, units=["pat.service", "oasis-tnc-draws.service"], measures=False, runs_alone=True)
    states = {"pat.service": "active", "oasis-tnc-draws.service": "failed"}
    assert read(states, **chain)["verdict"] == "down"       # Pat up, direwolf dead, is down
    # It runs with or without a device: one that is connected shows, a missing one holds nothing.
    assert answers(read(states, **chain))["connected"] == "yes"
    assert answers(read(states, feeder=None, **chain))["connected"] == "skip"
    assert read(states, present=False, **chain)["verdict"] == "down"
    assert read(states, units=chain["units"], measures=False)["verdict"] == "running"


def test_what_is_kept_running_is_asked_only_about_its_units():
    base = {"id": "traffic", "base": True, "installed": True, "units": ["a.service", "b.service"]}
    out = diag.explain(base, {"a.service": "active", "b.service": "inactive"})
    assert out["verdict"] == "down"
    assert [a for _, a in out["gates"]] == ["yes", "skip", "skip", "skip", "skip", "skip", "skip", "no", "off"]


def test_an_automatic_service_reads_its_feeders():
    gpsd = {"id": "gpsd", "automatic": True, "installed": True, "units": ["gpsd.service"], "feeders": [{"present": False}]}
    assert diag.explain(gpsd, {"gpsd.service": "inactive"})["verdict"] == "absent"
    gpsd["feeders"] = [{"present": False}, {"present": True}]
    assert diag.explain(gpsd, {"gpsd.service": "active"})["verdict"] == "running"


def test_secrets_are_masked_whatever_the_file_looks_like():
    hidden = diag.MASK
    assert diag.mask_line('  "secure_login_password": "hunter2",') == f'  "secure_login_password": {hidden},'
    assert diag.mask_line("PASSWORD=hunter2") == f"PASSWORD={hidden}"
    assert diag.mask_line("api_key: abc123") == f"api_key: {hidden}"
    assert diag.mask_line("<password>hunter2</password>") == f"<password>{hidden}</password>"
    assert diag.mask_line('<channel password="hunter2" call="N0CALL">') == f'<channel password="{hidden}" call="N0CALL">'
    for plain in ("MYCALL N0CALL", '  "mycall": "N0CALL",', "login: operator", "RECEIVER_GAIN=49.6"):
        assert diag.mask_line(plain) == plain
    doc = diag.mask_value("", {"password": "x", "nested": {"token": "y", "port": 8001}, "empty_password": ""})
    assert doc == {"password": hidden, "nested": {"token": hidden, "port": 8001}, "empty_password": ""}


def entry(unit, msg, t=100.0, prio=6, own=True):
    e = {"__REALTIME_TIMESTAMP": str(int(t * 1e6)), "PRIORITY": str(prio), "MESSAGE": msg}
    e.update({"_SYSTEMD_UNIT": unit} if own else {"_SYSTEMD_UNIT": "init.scope", "UNIT": unit})
    return e


def test_a_journal_line_is_its_units_and_an_error_by_priority_or_by_its_words():
    units = ["tnc.service"]
    line = diag.journal_line(entry("tnc.service", "Could not open audio device: Device or resource busy"), units)
    assert (line["unit"], line["level"], line["suspect"], line["pid1"]) == ("tnc.service", "info", True, False)
    assert diag.journal_line(entry("tnc.service", "Dire Wolf version 1.7"), units)["suspect"] is False
    pid1 = diag.journal_line(entry("tnc.service", "Failed with result 'exit-code'.", prio=4, own=False), units)
    assert (pid1["level"], pid1["pid1"], pid1["suspect"]) == ("warning", True, True)
    assert diag.journal_line(entry("other.service", "x"), units) is None
    # Bytes that are not text arrive as numbers; a password in a line is masked like anywhere.
    assert diag.journal_line(dict(entry("tnc.service", ""), MESSAGE=[104, 105]), units)["msg"] == "hi"
    assert diag.MASK in diag.journal_line(entry("tnc.service", "password=hunter2"), units)["msg"]


def test_the_last_run_and_the_first_error_of_the_unit_that_is_down():
    units = ["tnc.service", "pat.service"]
    raw = [entry("tnc.service", "Could not open audio device", t=50),          # an earlier run
           entry("pat.service", "listening", t=60),
           entry("tnc.service", "Dire Wolf version 1.7", t=100),
           entry("tnc.service", "Could not open audio device", t=101),
           entry("tnc.service", "Main process exited, status=1/FAILURE", t=101, prio=4, own=False)]
    lines = [diag.journal_line(e, units) for e in raw]
    last = diag.since_start(lines, {"tnc.service": 100, "pat.service": None})
    assert [ln["t"] for ln in last] == [100.0, 101.0, 101.0]                    # Pat never started: none of its lines
    assert diag.first_error(last, "tnc.service") == 1                           # its own words, before systemd's
    assert diag.first_error([last[0], last[2]], "tnc.service") == 1             # only systemd's: that one
    assert diag.first_error(last[:1], "tnc.service") is None


def test_a_host_files_state():
    assert diag.file_state(None, False, 100) == "missing"
    assert diag.file_state(90, False, 100) == "unreadable"
    assert diag.file_state(90, True, 100) == "as_started"
    assert diag.file_state(100.5, True, 100) == "as_started"                    # written as it started
    assert diag.file_state(200, True, 100) == "changed"
    assert diag.file_state(200, True, None) is None                             # never started: nothing to compare
    assert diag.file_state(90, True, None, unit_file=True, reload_needed=True) == "changed"
    assert diag.file_state(90, True, None, unit_file=True) == "as_started"


def test_followed_is_a_rows_units_or_the_one_named():
    rows = [{"key": "winlink", "units": ["oasis-tnc-draws.service", "pat.service"]}, *diag.core_rows()]
    assert diag.followed(rows, "winlink") == ["oasis-tnc-draws.service", "pat.service"]
    assert diag.followed(rows, "winlink", "pat.service") == ["pat.service"]
    assert diag.followed(rows, "winlink", "sshd.service") is None
    assert diag.followed(rows, "nothing") is None
    assert diag.followed(rows, "core:web") == ["oasis-web.service"]


def test_a_rows_journal_units_are_followed_never_judged():
    """The installer's and the refresh's work is in their .service, the clock floor's in the gps row."""
    core = {r["key"]: r for r in diag.core_rows()}
    assert core["core:installer"]["journal"] == ["oasis-installer.service"]
    assert core["core:refresh"]["journal"] == ["oasis-refresh.service"]
    rows = [{"key": "gpsd", "units": ["gpsd.service"], "journal": ["oasis-clock-floor.service"]}]
    assert diag.followed(rows, "gpsd") == ["gpsd.service", "oasis-clock-floor.service"]
    assert diag.followed(rows, "gpsd", "oasis-clock-floor.service") == ["oasis-clock-floor.service"]
    assert diag.actual({"base": True, "units": ["oasis-installer.path"], "journal": ["oasis-installer.service"]},
                       {"oasis-installer.path": "active", "oasis-installer.service": "inactive"}) == "active"



def test_a_file_against_what_oasis_would_write():
    here = "# kept\nSERIAL=00000001\nGAIN=40\npassword = old\n"
    wanted = "# kept\nSERIAL=00000002\nGAIN=40\npassword = new\nRX=1"
    assert diag.against(here, wanted) == [
        ["", "# kept"], ["-", "SERIAL=00000001"], ["+", "SERIAL=00000002"], ["", "GAIN=40"],
        ["-", f"password = {diag.MASK}"], ["+", f"password = {diag.MASK}"], ["+", "RX=1"]]
    assert diag.differs(here, wanted) and not diag.differs("a\nb\n", "a\nb")      # the last newline is not a difference


def test_a_port_waiting_for_cat_is_the_systems_hold():
    wl = {"needs": {"service": "cat", "up": False}}
    out = read({"dump1090-fa.service": "inactive"}, **wl)
    assert (out["verdict"], out["owner"], out["held"]) == ("waiting", "system", "with")
    assert read(needs={"service": "cat", "up": True})["verdict"] == "running"
    assert read({"dump1090-fa.service": "inactive"}, needs={"service": "cat", "up": None})["verdict"] == "units_unknown"
