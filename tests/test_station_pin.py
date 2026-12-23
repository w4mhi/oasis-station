"""The station's master PIN: the oasis-pin helper (a root copy, run here as a
file) and install's PIN step. Station access, 2026-10-22."""
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path

from oasis.cli import install as I
from oasis.common import paths, privileges, station_pin

HELPER = Path(str(paths.package_files())) / "cli" / "oasis-pin"


def helper():
    loader = importlib.machinery.SourceFileLoader("oasis_pin", str(HELPER))
    spec = importlib.util.spec_from_loader("oasis_pin", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod.SCRYPT = {"n": 2 ** 4, "r": 8, "p": 1}          # fast in tests; the record carries its own
    return mod


def files(tmp_path):
    return {"pin_file": str(tmp_path / "etc" / "pin"), "tries_file": str(tmp_path / "lib" / "pin-tries")}


def run(h, argv, tmp_path, stdin="", root=True):
    return h.main(argv, stdin=io.StringIO(stdin), root=root, **files(tmp_path))


def test_set_keeps_only_a_hash_root_only(tmp_path, capsys):
    h = helper()
    assert run(h, ["--set", "--stdin"], tmp_path, "246813\n") == 0
    pin_file = Path(files(tmp_path)["pin_file"])
    text = pin_file.read_text()
    assert "246813" not in text and json.loads(text)["scheme"] == "scrypt"
    assert oct(pin_file.stat().st_mode)[-3:] == "600"
    assert run(h, ["--status"], tmp_path) == 0 and capsys.readouterr().out.endswith("set\n")


def test_check_says_ok_wrong_and_unset(tmp_path, capsys):
    h = helper()
    assert run(h, ["--check"], tmp_path, "246813\n") == 4                 # unset
    run(h, ["--set", "--stdin"], tmp_path, "246813\n")
    assert run(h, ["--check"], tmp_path, "246813\n") == 0
    assert run(h, ["--check"], tmp_path, "135792\n") == 1
    assert capsys.readouterr().out.splitlines()[-2:] == ["ok", "wrong"]


def test_wrong_tries_wait_doubling_never_a_lockout(tmp_path):
    h = helper()
    f = files(tmp_path)
    h.put("246813", **f)
    states = [h.check("000000", **f, now=1000)[0] for _ in range(h.FREE_TRIES)]
    assert states == ["wrong"] * h.FREE_TRIES
    assert h.check("246813", **f, now=1001) == ("wait", 60)               # even the right one waits
    assert h.check("246813", **f, now=1061) == ("ok", 0)                  # then it opens, and the count resets
    assert [h.wait_after(n) for n in (4, 5, 6, 7, 30)] == [0, 60, 120, 240, h.MAX_WAIT_S]


def test_the_pin_is_never_an_argument(tmp_path, capsys):
    h = helper()
    for argv in (["--set", "246813"], ["--pin=246813"], ["--check", "--pin", "x"], ["--set", "--value=1"]):
        assert run(h, argv, tmp_path) == 2
    assert "never typed on a command line" in capsys.readouterr().err
    assert not Path(files(tmp_path)["pin_file"]).exists()


def test_a_bad_pin_or_no_root_changes_nothing(tmp_path):
    h = helper()
    assert run(h, ["--set", "--stdin"], tmp_path, "1234\n") == 2           # too short
    assert run(h, ["--set", "--stdin"], tmp_path, "12345a\n") == 2
    assert run(h, ["--set", "--stdin"], tmp_path, "246813\n", root=False) == 2
    assert not Path(files(tmp_path)["pin_file"]).exists()


def test_reset_replaces_it(tmp_path):
    h = helper()
    run(h, ["--set", "--stdin"], tmp_path, "246813\n")
    assert run(h, ["--reset", "--stdin"], tmp_path, "975310\n") == 0
    assert run(h, ["--check"], tmp_path, "246813\n") == 1
    assert run(h, ["--check"], tmp_path, "975310\n") == 0


def test_the_operator_may_only_check():
    text = privileges.sudoers_text("op")
    path = str(privileges.helper_path("pin"))
    assert f"{path} --check" in text and f"{path} --set" not in text and f"{path} *" not in text


# -- install's step ------------------------------------------------------------------

def installer(tmp_path, monkeypatch, pin_set=False, stdin="", tty=False, pin_stdin=False):
    monkeypatch.setattr(station_pin, "PIN_FILE", tmp_path / "pin")
    if pin_set:
        (tmp_path / "pin").write_text("{}")
    monkeypatch.setattr(I.station_pin, "is_set", lambda: (tmp_path / "pin").exists())
    fake = io.StringIO(stdin)
    fake.isatty = lambda: tty
    monkeypatch.setattr(I.sys, "stdin", fake)
    lines, calls = [], []
    inst = I.Installer(tmp_path, tmp_path, out=lines.append, pin_stdin=pin_stdin)
    inst.run = lambda *argv, **kw: calls.append((argv, kw))
    return inst, lines, calls


def test_install_keeps_a_pin_already_set(tmp_path, monkeypatch):
    inst, _, calls = installer(tmp_path, monkeypatch, pin_set=True)
    assert inst.station_pin() == "set (kept)" and calls == []


def test_install_hands_the_pin_on_stdin_never_in_argv(tmp_path, monkeypatch):
    inst, lines, calls = installer(tmp_path, monkeypatch, stdin="246813\n", pin_stdin=True)
    inst.station_pin()
    (argv, kw), = calls
    assert argv[1:] == ("--set", "--stdin") and kw["input"] == "246813\n" and kw["root"]
    assert not any("246813" in line for line in lines)


def test_install_asks_twice_on_the_terminal(tmp_path, monkeypatch):
    inst, _, calls = installer(tmp_path, monkeypatch, tty=True)
    answers = iter(["24681", "24681", "246813", "246813"])                 # too short, then right
    monkeypatch.setattr(I.getpass, "getpass", lambda prompt="": next(answers))
    inst.station_pin()
    assert calls[0][1]["input"] == "246813\n"


def test_install_with_no_terminal_leaves_it_unset_and_says_so(tmp_path, monkeypatch):
    inst, lines, calls = installer(tmp_path, monkeypatch)
    assert inst.station_pin().startswith("not set") and calls == []
    assert any("sudo oasis-pin --set" in line for line in lines)


def test_install_refuses_a_pin_on_its_command_line(capsys):
    assert I.main(["--clean", "--pin=246813"]) == 2
    assert "246813" not in capsys.readouterr().out


def test_the_helper_is_executable():
    assert os.access(HELPER, os.X_OK)
