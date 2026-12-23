"""install's progress (cli/progress.py): a counted step says where it is, a
line every 10 % off a terminal and one line redrawn on one; a waiting step
says it is still running once it has taken a while, never for a quick one."""
import io
import time

from oasis.cli import progress
from oasis.cli.install import Installer


class Tty(io.StringIO):
    def isatty(self):
        return True


def test_off_a_terminal_a_count_writes_a_line_every_ten_percent():
    out = io.StringIO()
    shown = progress.Count("copying", 100, out=out, tty=False)
    for _ in range(100):
        shown.add()
    shown.finish()
    lines = out.getvalue().splitlines()
    assert lines[0] == "  copying: 1% (1 of 100)" and lines[-1] == "  copying: 100% (100 of 100)"
    assert len(lines) == 11                                    # the first, then each tenth to 100 %


def test_on_a_terminal_one_line_is_redrawn_with_the_megabytes():
    out, now = Tty(), [0.0]
    shown = progress.Count("copying", 3, size=3 << 20, out=out, clock=lambda: now[0])
    for _ in range(3):
        now[0] += 1
        shown.add(1 << 20)
    shown.finish()
    text = out.getvalue()
    assert "\r" in text and text.endswith("\n") and text.count("\n") == 1
    assert "copying: 100% (3 of 3 MB, 3 of 3)" in text


def test_a_quick_wait_says_nothing_a_long_one_says_it_still_runs():
    out = io.StringIO()
    with progress.Waiting("pip", out=out, after_s=5):
        pass
    assert out.getvalue() == ""
    out = io.StringIO()
    with progress.Waiting("apt-get", out=out, after_s=0.05, every_s=0.05):
        time.sleep(0.18)
    assert "apt-get: still running" in out.getvalue()


def test_each_step_is_numbered_as_it_starts_and_ends(tmp_path):
    said = []
    inst = Installer(tmp_path, tmp_path, dry_run=True, answer=False, out=said.append)
    inst.clean([("preflight", "preflight")])
    assert "\n== [1/1] preflight" in said
    assert any(line.startswith("   [1/1] preflight: ") for line in said)
