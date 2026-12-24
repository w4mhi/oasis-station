"""What an installed feature could be updated to (decided 2026-11-15): a pinned
download the manifest now pins at another version than the ledger recorded, or
a declared Debian package with a newer candidate in the system's apt sources.
Reads only, no root; installing is the operator's press in Setup.

A row: {"feature", "kind": "download" | "package", "name", "from", "to"}; "from"
is None for a download installed before the ledger recorded it.
"""
import getpass
import json
import os
import subprocess
import sys
import time

from oasis.common import codecopy, datasets, db, debs, features, hardware, jobs, paths

POLICY_TIMEOUT_S = 20


def pins(conn):
    """A row for each download of an installed feature that is not the manifest's."""
    known, recorded, out = features.nodes(), db.installed_downloads(conn), []
    for fid in sorted(features.installed(conn)):
        have = recorded.get(fid)
        for name, version in sorted(features.pinned(known[fid]).items()):
            was = None if have is None else have.get(name)
            if was != version:
                out.append({"feature": fid, "kind": "download", "name": name, "from": was, "to": version})
    return out


def declared_packages(installed):
    """{package: [the installed features that declare it]} (manifest "apt")."""
    known, out = features.nodes(), {}
    for fid in sorted(installed):
        for pkg in known.get(fid, {}).get("apt", []):
            out.setdefault(pkg, []).append(fid)
    return out


def parse_policy(text):
    """{package: (installed, candidate)} from `apt-cache policy a b`; "(none)" is None."""
    out, name = {}, None
    for line in text.splitlines():
        if line and not line[0].isspace() and line.rstrip().endswith(":"):
            name = line.rstrip()[:-1]
            out[name] = [None, None]
        elif name and line.strip().startswith(("Installed:", "Candidate:")):
            key, _, value = line.strip().partition(":")
            out[name][0 if key == "Installed" else 1] = None if value.strip() == "(none)" else value.strip()
    return {name: tuple(pair) for name, pair in out.items()}


def policy(packages):
    """apt's own view of these packages; {} when apt is not here or does not answer.
    LC_ALL=C: the two words read are apt's English ones."""
    if not packages:
        return {}
    try:
        r = subprocess.run(["apt-cache", "policy", *sorted(packages)], capture_output=True, text=True,
                           timeout=POLICY_TIMEOUT_S, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return {}
    return parse_policy(r.stdout) if r.returncode == 0 else {}


def packages(installed, policy=policy):
    """A row for each declared package apt would upgrade, under every feature
    that declares it. One not installed is no update: its feature's install brings it."""
    declared, out = declared_packages(installed), []
    for name, (have, candidate) in policy(set(declared)).items():
        if have and candidate and debs.compare_versions(candidate, have) > 0:
            out += [{"feature": fid, "kind": "package", "name": name, "from": have, "to": candidate}
                    for fid in declared.get(name, [])]
    return sorted(out, key=lambda r: (r["feature"], r["name"]))


def by_feature(rows):
    out = {}
    for r in rows:
        out.setdefault(r["feature"], []).append(r)
    return out


def together(feature, rows):
    """The features updated with this one: those sharing an outdated package with
    it, directly or through another (apt replaces the package for all of them)."""
    owners = {}
    for r in rows:
        if r["kind"] == "package":
            owners.setdefault(r["name"], set()).add(r["feature"])
    group, grew = {feature}, True
    while grew:
        grew = False
        for fs in owners.values():
            if fs & group and not fs <= group:
                group |= fs
                grew = True
    return sorted(group - {feature})


def _runs(feature):
    """The services the reconciler counts as this feature's (an option's own are the option's)."""
    return {s for s, p in features.service_providers().items() if p["plugin"] == feature}


def stops_own(feature):
    """True when an update of it has the reconciler stop something: a service with units,
    a unit kept running, or a radio chain it ships."""
    m = features.manifest(feature)
    providers = features.service_providers()
    return bool(m.get("keep_running") or m.get("chain_units")
                or any(providers[s]["units"] for s in _runs(feature)))


def _needing(feature):
    """The services routed on a port whose "with" port runs one of this feature's services
    (a DigiRig's audio with CAT): they wait, stopped, while it is down (services._needs)."""
    mine, out = _runs(feature), set()
    for kind, spec in hardware.kinds().items():
        for port in spec.get("ports", []):
            other = port.get("with")
            need = next((names[0] for p, names, _ in hardware.routes(kind) if p == other), None)
            if need in mine:
                out.update(s for p, names, _ in hardware.routes(kind) if p == port["id"] for s in names)
    return out


def interrupts(feature, installed):
    """The other installed features whose services an update of this one stops or restarts,
    as the reconciler would: chain services (manifest "chain": true) routable onto a chain
    it ships, those that run with a link of its own (APRS on an RT-950), the chain co-tenants of its own services (restarted when it starts again), and
    the services whose port needs one of its services."""
    providers = features.service_providers()
    chained = {s for s, p in providers.items() if p["chain"]}
    chain_kinds = [k for k, spec in hardware.kinds().items() if spec.get("chain")]
    shipped = {s for k in chain_kinds if hardware.kinds()[k]["chain"]["plugin"] == feature
               for _, names, _ in hardware.routes(k) for s in names}
    on_chain = {s for k in chain_kinds for _, names, _ in hardware.routes(k) for s in names}
    together = hardware.cotenants()
    mates = {o for s in _runs(feature) & chained & on_chain for o in together.get(s, ())}
    owners = {providers[s]["plugin"] for s in (shipped | mates) & chained}
    owners |= {providers[s]["plugin"] for s in _needing(feature) if s in providers}
    owners |= {providers[s]["plugin"] for k in chain_kinds for _, names, _ in hardware.routes(k) for s in names
               if s in providers and (hardware.links(k, s) or {}).get("plugin") == feature}
    return sorted(owners & set(installed) - {feature})


CHECK_EVERY_S = 86400


def check_path():
    return paths.data_dir() / "updates.json"


def _sync_needed():
    return sys.platform == "linux" and codecopy.sync_needed(paths.install_root() / "src")


def run_check(now=None, *, is_online, is_metered, state=None, installed=None, submit=jobs.submit,
              job_status=jobs.status, pending=jobs.pending, user=None, log=print, sync_needed=_sync_needed):
    """Queue the daily check_updates job when the last good one is a day old, online,
    unmetered, an installed feature declares a package, and the root copy is current.
    A failure waits as a dataset's does. True when queued; updates.json keeps the record."""
    now = time.time() if now is None else now
    doc = datasets.load_state(check_path()) if state is None else state
    before = json.dumps(doc, sort_keys=True)
    rec = doc.setdefault("check", {})
    datasets.settle(rec, job_status)
    due = now - float(rec.get("last_success") or 0) >= CHECK_EVERY_S and not datasets.waiting(rec, now)
    queued = False
    if (due and not rec.get("job") and is_online is True and is_metered is False and not pending("check_updates")
            and declared_packages(features.installed_now() if installed is None else installed)
            and not sync_needed()):
        rec["last_attempt"] = now
        rec["job"] = submit("check_updates", {"user": user or getpass.getuser()})
        queued = True
        log(f"updates: check queued ({rec['job']})")
    if json.dumps(doc, sort_keys=True) != before:       # the pass runs every 30 minutes: an SD card
        datasets.save_state(doc, check_path())
    return queued
