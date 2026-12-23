"""Direwolf's KISS ports answer this machine only. Direwolf 1.7 listens on every
interface and has no setting for loopback, so any machine on the LAN could key
the radio (against "no unattended transmit"). An nftables table of OASIS's own
refuses them from anywhere but lo; nothing else on the host is touched.

The ports are every KISS port the catalogue can give: a kind's audio `kiss`
plus each channel, or each CAT slot where its chain is per slot. Every
direwolf unit Requires= the guard's unit, so systemd applies the table before
any KISS port can open, and a direwolf whose guard fails does not start.
"""
from oasis.common import hardware

TABLE = "oasis_kiss"
NFT = "/etc/oasis-kiss.nft"
UNIT = "oasis-kiss-guard.service"


def kiss_ports(kinds=None):
    kinds = hardware.kinds() if kinds is None else kinds
    found = set()
    for kind in kinds.values():
        audio = kind.get("audio") or {}
        base = audio.get("kiss")
        if not isinstance(base, int):
            continue
        count = hardware.SLOTS if "{slot}" in str(audio.get("tnc_unit", "")) else int(audio.get("channels") or 1)
        found.update(range(base, base + count))
    return sorted(found)


def ruleset(ports):
    # Declared, then deleted, then built: one file that applies cleanly whether or not the table exists.
    listed = ", ".join(str(p) for p in ports)
    return (f"# Written by OASIS (plugins/ax25/guard.py); edits are lost. Removing the ax25 plugin removes it.\n"
            f"table inet {TABLE}\n"
            f"delete table inet {TABLE}\n"
            f"table inet {TABLE} {{\n"
            f"  chain input {{\n"
            f"    type filter hook input priority filter - 10; policy accept;\n"
            f"    iifname \"lo\" accept\n"
            f"    tcp dport {{ {listed} }} reject with tcp reset\n"
            f"  }}\n"
            f"}}\n")


def unit_text():
    return ("[Unit]\n"
            "Description=OASIS: direwolf's KISS ports answer this machine only\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "RemainAfterExit=yes\n"
            f"ExecStart=/usr/sbin/nft -f {NFT}\n"
            f"ExecStop=/usr/sbin/nft delete table inet {TABLE}\n")
