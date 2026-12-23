"""The systemd units install writes (and its one NetworkManager file). One owner
per text, so a flag added here reaches every station on its next install. (Old oasis grew a second
writer for its launcher; new flags never reached boxes that had the old one.)
"""

SERVER = "oasis-web.service"
STATE = "oasis-state.service"
DETECT = "oasis-detect.service"
STATE_SOCKET = "/run/oasis/state.sock"
STATE_PORT = 8087
# Units oasis wrote under an older name. install disables and removes them, so
# a renamed unit never leaves its predecessor enabled beside it (two web
# servers on one port at the next boot). webssh.service: old oasis's web
# terminal, failing for ever beside oasis-webssh on port 7681.
RETIRED = ["oasis.service", "webssh.service"]
SYSTEMD_DIR = "/etc/systemd/system"
WEBSSH = "oasis-webssh.service"
INSTALLER_PATH = "oasis-installer.path"
INSTALLER_SERVICE = "oasis-installer.service"
REFRESH_SERVICE = "oasis-refresh.service"
REFRESH_TIMER = "oasis-refresh.timer"
WEBSSH_PORT = 7681
# Wi-Fi power save off for every network the station joins (2 = disable): with it
# on, a Pi's Wi-Fi stalls for seconds. Ours, beside NetworkManager's own files.
WIFI_CONF = "/etc/NetworkManager/conf.d/oasis-wifi-powersave.conf"
WIFI_CONF_TEXT = "[connection]\nwifi.powersave = 2\n"


def server(user, root, venv_python, data_dir, port=8083):
    # Restart=always: one of the two units allowed to restart itself. Nothing in
    # oasis can restart the server that runs it.
    return f"""[Unit]
Description=OASIS web server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
Environment=OASIS_PORT={port}
ExecStart={venv_python} -m gunicorn -c {root}/src/oasis/server/gunicorn_conf.py oasis.wsgi:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def state(user, root, venv_python, data_dir, port=STATE_PORT):
    # Restart=always: an exception to #15 beside safety and the web server.
    # Nothing in oasis can be what restarts the service everything talks to.
    # RuntimeDirectory makes /run/oasis for the socket, owned by the operator.
    return f"""[Unit]
Description=OASIS state service and event bus
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
RuntimeDirectory=oasis
ExecStart={venv_python} -m oasis.state --socket {STATE_SOCKET} --port {port}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def detect(user, root, venv_python, data_dir):
    # Restart=always, as oasis-state. It publishes to oasis-state's socket and
    # reconnects by itself when oasis-state restarts. It also exits by itself
    # when a plugin that detects hardware is installed or removed, and this
    # restarts it with the new set (hardware/plugins.py). OASIS_DATA_DIR: the
    # ledger it reads when it runs without oasis-state.
    return f"""[Unit]
Description=OASIS hardware detector
After={STATE}
Wants={STATE}

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={venv_python} -m oasis.hardware --publish {STATE_SOCKET}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


SAFETY = "oasis-safety.service"


def safety(user, root, venv_python, data_dir):
    # Restart=always: the other exception to #15 beside the web server and
    # oasis-state. Nothing in oasis may be what restarts the safety service.
    # No After/Wants on oasis-state: it does not depend on it (decision 8),
    # and it publishes only when oasis-state is there.
    return f"""[Unit]
Description=OASIS safety service (overload and thermal protection)

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={venv_python} -m oasis.safety --state {STATE_SOCKET}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def installer_path(queue_dir):
    return f"""[Unit]
Description=Watch the OASIS installer queue

[Path]
PathExistsGlob={queue_dir}/*.job.json
Unit={INSTALLER_SERVICE}

[Install]
WantedBy=multi-user.target
"""


def installer_service(copy_src, root, data_dir, python="/usr/bin/python3"):
    # Runs as root (no User=): it installs and removes features. It runs only job
    # types declared in privileges.json and never writes state.db. The code is the
    # root-owned copy (common/codecopy.py) on the system Python, never the
    # operator's tree or venv: -E ignores PYTHON* variables, -s the user's site, -B
    # writes no bytecode; OASIS_INSTALL_ROOT is the tree its units still name.
    return f"""[Unit]
Description=OASIS installer worker (runs queued feature jobs as root)

[Service]
Type=oneshot
WorkingDirectory={copy_src}
Environment=OASIS_DATA_DIR={data_dir}
Environment=OASIS_INSTALL_ROOT={root}
ExecStart={python} -E -s -B -m oasis.cli.worker
"""


def refresh_service(user, root, venv_python, data_dir):
    # The data pass (cli/refresh.py), once per tick of its timer, as the
    # operator; no Restart=: the next tick is the retry.
    return f"""[Unit]
Description=OASIS data pass (refresh what is old while online)
After=network-online.target

[Service]
Type=oneshot
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={venv_python} -m oasis.cli.refresh
"""


def refresh_timer():
    # Every 30 minutes, the first 5 minutes after boot (old oasis's pace:
    # nothing on the DATA card changes faster than the pass that changes it).
    return f"""[Unit]
Description=OASIS data pass every 30 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=30min
Unit={REFRESH_SERVICE}

[Install]
WantedBy=timers.target
"""


WEBSSH_LOGIN = """#!/bin/bash
# OASIS web terminal login: ask for a user, then ssh to localhost (PAM does the
# authentication). Not /bin/login: its vhangup() tears down ttyd's pty, so its
# password prompt never shows.
read -rp 'login: ' u
exec ssh -o StrictHostKeyChecking=accept-new "$u@localhost"
"""


# No Restart=: the reconciler (state/reconciler.py) keeps the web terminal
# running while it is installed (decision 15). Until it existed this unit
# carried Restart=on-failure, so a crashed terminal stayed down until reboot.


def webssh(ttyd, login_script, port=WEBSSH_PORT):
    return f"""[Unit]
Description=OASIS web terminal (ttyd)
After=network.target ssh.service
Wants=ssh.service

[Service]
Type=simple
ExecStart={ttyd} -W -p {port} {login_script}

[Install]
WantedBy=multi-user.target
"""
