"""The kiosk plugin's installer: one autostart, never two, and its block only."""
from oasis.plugins.kiosk import install as K


def test_the_launcher_waits_for_the_server_and_lets_jenny_speak():
    text = K.launcher()
    assert "api/version" in text and text.rstrip().endswith(f"{K.URL} >> \"$LOG\" 2>&1")
    assert "--kiosk" in text and "--autoplay-policy=no-user-gesture-required" in text


def test_the_block_is_added_once_and_replaced_not_doubled():
    mine = "/usr/bin/lwrespawn /usr/bin/pcmanfm-pi &\n"
    once = K.with_block(mine, "/usr/local/bin/oasis-kiosk &")
    twice = K.with_block(once, "/usr/local/bin/oasis-kiosk &")
    assert once == twice
    assert once.startswith(mine) and once.count(K.BEGIN) == 1


def test_removing_leaves_the_operators_lines():
    mine = "/usr/bin/kanshi &\n"
    assert K.without_block(K.with_block(mine, "/usr/local/bin/oasis-kiosk &")) == mine
    assert K.with_block("", "x") == f"{K.BEGIN}\nx\n{K.END}\n"


def test_the_launcher_sets_the_speaker_to_full_before_chromium():
    text = K.launcher()
    vol = text.index("wpctl set-volume @DEFAULT_AUDIO_SINK@ 1.0")
    assert vol < text.index("exec chromium")
    assert "|| true" in text.splitlines()[[i for i, l in enumerate(text.splitlines()) if "wpctl" in l][0]]


def test_the_launcher_keeps_chromiums_output_and_what_it_started_with():
    text = K.launcher()
    assert 'LOG="$HOME/.cache/oasis-kiosk.log"' in text and '>> "$LOG" 2>&1' in text
    assert "session=$XDG_SESSION_TYPE wayland=$WAYLAND_DISPLAY" in text
    assert "/proc/uptime" in text and text.count("$(up)") == 3               # seconds since boot: they never jump


def test_each_look_for_the_server_gives_up_after_three_seconds():
    assert "curl -fs -m 3 " in K.launcher()


def test_remove_takes_the_second_screens_rule_away_and_keeps_the_operators(tmp_path):
    from oasis.plugins.kiosk import screen2
    rc = tmp_path / ".config" / "labwc" / "rc.xml"
    rc.parent.mkdir(parents=True)
    mine = '<?xml version="1.0"?>\n<openbox_config xmlns="http://openbox.org/3.4/rc">\n</openbox_config>\n'
    rc.write_text(screen2.with_rule(mine, "HDMI-A-2"))
    K.strip_screen2_rule(tmp_path)
    assert rc.read_text() == mine
    K.strip_screen2_rule(tmp_path / "nobody")                      # no file: nothing to do


RC = '<?xml version="1.0"?>\n<openbox_config xmlns="http://openbox.org/3.4/rc">\n' \
     '\t<touch deviceName="QDtech MPI7003" mapToOutput="DSI-1"/>\n</openbox_config>\n'


def _place(tmp_path, panel, rc=None):
    """Runs the launcher's placement with a fake /sys/class/drm and $HOME."""
    import subprocess
    drm = tmp_path / "drm"
    for name, status in (("card1-HDMI-A-1", "connected"), ("card1-DSI-1", "connected" if panel else "disconnected")):
        (drm / name).mkdir(parents=True, exist_ok=True)
        (drm / name / "status").write_text(status + "\n")
    home = tmp_path / "home"
    path = home / ".config" / "labwc" / "rc.xml"
    if rc is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rc)
    script = 'up() { echo x; }\nLOG="$HOME/log"\n' + K.SCREEN.placement().replace("/sys/class/drm", str(drm))
    subprocess.run(["sh", "-c", script], env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, check=True)
    return path


def test_a_built_in_panel_gets_the_kiosks_window_rule_and_the_operators_lines_stay(tmp_path):
    path = _place(tmp_path, panel=True, rc=RC)
    text = path.read_text()
    assert text.count(K.SCREEN.rc_begin) == 1 and 'identifier="oasis-kiosk"' in text
    assert '<action name="MoveToOutput" output="DSI-1"/>' in text and "mapToOutput" in text
    assert text.rstrip().endswith("</openbox_config>")
    assert path.read_text() == _place(tmp_path, panel=True).read_text()             # again: not doubled
    assert K.SCREEN.without_rule(text) == RC


def test_no_panel_no_rule_and_an_old_one_goes(tmp_path):
    assert not _place(tmp_path, panel=False).exists()                                # nothing written
    assert _place(tmp_path, panel=True).read_text().count("MoveToOutput") == 1      # a whole rc.xml
    assert "MoveToOutput" not in _place(tmp_path, panel=False).read_text()


def test_chromium_carries_the_class_the_rule_names_on_its_own_profile():
    assert 'exec chromium --class=oasis-kiosk --user-data-dir="$HOME/.cache/oasis-kiosk" ' in K.launcher()
