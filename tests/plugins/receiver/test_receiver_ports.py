"""Who may control the receiver daemon (receiver/ports.py): this machine only."""
from oasis.plugins.receiver.ports import is_local


def test_only_this_machine_controls_the_receiver():
    for host in ("127.0.0.1", "127.0.0.5", "::1", "::ffff:127.0.0.1"):
        assert is_local(host), host
    for host in ("192.0.2.31", "10.42.0.5", "::ffff:192.0.2.31", "fe80::1%eth0", "", "nonsense"):
        assert not is_local(host), host
