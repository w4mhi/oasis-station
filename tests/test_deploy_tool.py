"""tools-dev/deploy-to-pi names the units the deployed files need restarted."""
import importlib.machinery
import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "tools-dev" / "deploy-to-pi"
loader = importlib.machinery.SourceFileLoader("deploy_to_pi", str(PATH))
deploy = importlib.util.module_from_spec(importlib.util.spec_from_loader("deploy_to_pi", loader))
loader.exec_module(deploy)


def test_each_file_names_its_own_unit():
    assert deploy.restarts(["src/oasis/state/core.py"]) == (["oasis-state"], [])
    assert deploy.restarts(["src/oasis/hardware/plugins.py"]) == (["oasis-detect"], [])
    assert deploy.restarts(["src/oasis/server/app.py"]) == (["oasis-web"], [])


def test_shared_code_and_the_catalogue_restart_everything_that_imports_them():
    # oasis-safety imports the shared code as well (db, devices, hardware).
    every = ["oasis-web", "oasis-state", "oasis-detect", "oasis-safety"]
    assert deploy.restarts(["src/oasis/common/db.py"])[0] == every
    assert deploy.restarts(["src/oasis/configuration/core/hardware.json"])[0] == every


def test_safety_code_restarts_oasis_safety_alone():
    for path in ("src/oasis/safety/__main__.py", "src/oasis/common/safety.py", "src/oasis/configuration/core/safety.json"):
        assert deploy.restarts([path])[0] == ["oasis-safety"], path


def test_what_is_read_fresh_restarts_nothing():
    assert deploy.restarts([
        "src/oasis/configuration/core/languages/ro.json",
        "src/oasis/configuration/pluto/languages/en.json",
        "src/oasis/web/panels/syslog/panel.js",
        "src/oasis/plugins/pluto/install.py",
    ]) == ([], [])


def test_the_package_list_names_the_sync_and_install_sh_needs_nothing():
    units, notes = deploy.restarts(["pyproject.toml"])
    assert units == [] and len(notes) == 1 and "--sync" in notes[0]
    assert deploy.restarts(["install.sh"]) == ([], [])                 # one line: it runs install.py
    assert deploy.restarts(["backup.sh"]) == ([], [])                  # run when the operator runs it


def test_a_plugins_detection_code_restarts_the_detector():
    manifests = [{"id": "bluetooth", "detect": {"bluetooth": "oasis.plugins.bluetooth.detect:Watcher"},
                  "provides": {"handler": "oasis.plugins.bluetooth.pairing:Pairing"}}]
    found = deploy.detect_modules(manifests)
    assert found == {"src/oasis/plugins/bluetooth/detect.py", "src/oasis/plugins/bluetooth/pairing.py"}
    assert deploy.restarts(["src/oasis/plugins/bluetooth/pairing.py"], found) == (["oasis-detect"], [])
    assert deploy.restarts(["src/oasis/plugins/bluetooth/routes.py"], found) == (["oasis-web"], [])
    assert deploy.restarts(["src/oasis/plugins/bluetooth/web/bluetooth.js"], found) == ([], [])
    assert deploy.restarts(["src/oasis/plugins/bluetooth/manifest.json"], found)[0] == \
        ["oasis-web", "oasis-state", "oasis-detect"]


def test_a_country_packs_pages_need_no_restart_and_its_api_does():
    assert deploy.restarts(["src/oasis/countries/us/web/lookup/lookup.js"]) == ([], [])
    assert deploy.restarts(["src/oasis/countries/us/routes.py"]) == (["oasis-web"], [])
    assert deploy.restarts(["src/oasis/countries/us/install.py"]) == ([], [])


def test_the_traffic_bus_and_its_sources_restart_for_their_own_code():
    manifests = [{"traffic": {"source": "oasis.plugins.adsb.traffic:Source"}}]
    found = deploy.traffic_modules(manifests)
    assert found == {"src/oasis/plugins/adsb/traffic.py"}
    assert deploy.restarts(["src/oasis/plugins/adsb/traffic.py"], (), found) == (["oasis-traffic-sources"], [])
    assert deploy.restarts(["src/oasis/plugins/traffic/state.py"])[0] == ["oasis-web", "oasis-traffic", "oasis-traffic-sources"]
    assert deploy.restarts(["src/oasis/plugins/traffic/sources.py"])[0] == ["oasis-traffic-sources"]
    assert deploy.restarts(["src/oasis/plugins/traffic/routes.py"])[0] == ["oasis-web"]
    assert deploy.restarts(["src/oasis/plugins/traffic/install.py"])[0] == []
    # nwr's modules are its daemon's, its traffic source's and its routes' (2.59.1 asked for oasis-web alone).
    assert deploy.restarts(["src/oasis/plugins/nwr/__main__.py"])[0] == ["oasis-web", "oasis-traffic-sources", "oasis-nwr"]
    assert deploy.restarts(["src/oasis/plugins/bench/runner.py"])[0] == ["oasis-web", "oasis-bench"]
    assert deploy.restarts(["src/oasis/plugins/aprs/feed.py"])[0] == ["oasis-aprs-feed"]          # 2.70 asked for oasis-web
    assert deploy.restarts(["src/oasis/plugins/aprs/kiss.py"])[0] == ["oasis-aprs-kiss"]
    assert deploy.restarts(["src/oasis/plugins/aprs/tnc.py"])[0] == ["oasis-aprs-kiss"]
    assert deploy.restarts(["src/oasis/state/server.py"])[0] == ["oasis-state", "oasis-traffic"]


def test_receiver_code_restarts_the_daemon_and_the_web_server():
    assert deploy.restarts(["src/oasis/plugins/receiver/daemon.py"])[0] == ["oasis-web", "oasis-receiver"]
    assert deploy.restarts(["src/oasis/plugins/receiver/web/panel/receiver.js"])[0] == []
    assert deploy.restarts(["src/oasis/plugins/receiver/install.py"])[0] == []


def test_the_radio_library_restarts_every_daemon_that_opens_a_radio():
    assert deploy.restarts(["src/oasis/plugins/radio/engine.py"])[0] == [
        "oasis-receiver", "oasis-nwr", "oasis-aprs-feed", "oasis-satellites"]
    assert deploy.restarts(["src/oasis/plugins/radio/web/station-audio.js"])[0] == []


def test_satellites_code_restarts_the_predictor_and_the_listener():
    assert deploy.restarts(["src/oasis/plugins/satellites/predict.py"])[0] == ["oasis-web", "oasis-satpredict", "oasis-satellites"]
    assert deploy.restarts(["src/oasis/plugins/satellites/install.py"])[0] == []



def test_a_new_version_restarts_core_first_and_the_plugins_after_setups_refreshes():
    """.46, 2026-10-21: restarted together, the receiver came up before its refresh rewrote its unit."""
    lines = deploy.restart_lines(["oasis-web", "oasis-state", "oasis-receiver", "oasis-nwr"], new_version=True)
    assert lines[1] == "  1. sudo systemctl restart oasis-web oasis-state"
    assert "READY" in lines[2] and lines[2].endswith("sudo systemctl restart oasis-receiver oasis-nwr")
    assert deploy.restart_lines(["oasis-web", "oasis-receiver"], new_version=False) == [
        "Restart: sudo systemctl restart oasis-web oasis-receiver"]
    assert deploy.restart_lines(["oasis-receiver"], new_version=True) == ["Restart: sudo systemctl restart oasis-receiver"]
    assert deploy.restart_lines([], new_version=True) == []


def test_a_plugins_unit_is_named_only_while_it_runs_on_that_pi():
    """.28 and .31, 2026-10-26: oasis-satellites named where no SDR feeds SATELLITES: "not found", or a failed start."""
    units = ["oasis-web", "oasis-state", "oasis-satpredict", "oasis-satellites"]
    assert deploy.running_only(units, {"oasis-satpredict"}) == (["oasis-web", "oasis-state", "oasis-satpredict"], ["oasis-satellites"])
    assert deploy.running_only(units, set())[0] == ["oasis-web", "oasis-state"]          # core always: Restart=always
    assert deploy.running_only([], set()) == ([], [])
