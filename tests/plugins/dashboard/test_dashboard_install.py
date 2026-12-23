"""The Web Dashboard on the station's own screen: the kiosk's way, its own launcher and block."""
from oasis.plugins.dashboard import install as D
from oasis.plugins.kiosk import install as K


def test_it_opens_the_dashboard_full_screen_with_sound():
    text = D.SCREEN.launcher()
    assert text.rstrip().endswith('http://localhost:8083/ >> "$LOG" 2>&1')
    assert "--kiosk" in text and "--autoplay-policy=no-user-gesture-required" in text
    assert 'LOG="$HOME/.cache/oasis-dashboard.log"' in text


def test_its_launcher_and_block_are_not_the_kiosks():
    assert D.SCREEN.launcher_path == "/usr/local/bin/oasis-dashboard" != K.LAUNCHER
    assert D.SCREEN.begin != K.BEGIN and D.SCREEN.end != K.END
    both = K.with_block(D.SCREEN.with_block("", "/usr/local/bin/oasis-dashboard &"), "/usr/local/bin/oasis-kiosk &")
    assert K.without_block(both) == D.SCREEN.with_block("", "/usr/local/bin/oasis-dashboard &")


def test_the_kiosks_markers_are_the_ones_already_on_stations():
    assert K.BEGIN == "# >>> OASIS kiosk (the kiosk plugin; remove the plugin to remove it)"
    assert K.END == "# <<< OASIS kiosk"
