"""Debian packages for the offline bundle: read an archive's Packages index,
resolve what a group of packages needs, and write a flat apt repository.

The builder (src/scripts/create-oasis-offline) runs on a machine with internet
and no apt (a Mac): everything here is plain Python over the archive's index.
On the station a plugin installs by NAME with apt pointed at the bundled
repository (common/features.py Context.apt_install), so apt takes only what the
box is missing and never downgrades what it has. Handing apt a fixed list of
.deb files (old oasis's way) could do both, and failed on any dependency the
list forgot.

What the closure leaves out: packages every system has (Essential: yes, and
Priority: required). Everything else a package depends on is bundled; apt skips
what is already installed at the same or a newer version.
"""
import hashlib
import re

SKIP_PRIORITY = {"required"}


def parse_packages(text):
    """{name: stanza} from a Packages index. A stanza is {field: value} plus
    "_raw", its original text. When a name appears more than once the last
    stanza wins (an index lists one version per name per architecture)."""
    index = {}
    for block in re.split(r"\n\s*\n", text.strip()):
        fields, key = {}, None
        for line in block.splitlines():
            if line[:1] in (" ", "\t") and key:
                fields[key] += "\n" + line
                continue
            key, _, value = line.partition(":")
            fields[key] = value.strip()
        if "Package" in fields:
            fields["_raw"] = block
            index[fields["Package"]] = fields
    return index


def _provides(index):
    """{virtual name: [package, ...]} from every stanza's Provides."""
    out = {}
    for name, st in index.items():
        for item in st.get("Provides", "").split(","):
            virtual = item.strip().split(" ", 1)[0]
            if virtual:
                out.setdefault(virtual, []).append(name)
    return out


def _clauses(stanza):
    for field in ("Pre-Depends", "Depends"):
        for clause in stanza.get(field, "").split(","):
            alternatives = [a.strip().split(" ", 1)[0].split(":", 1)[0] for a in clause.split("|")]
            alternatives = [a for a in alternatives if a]
            if alternatives:
                yield alternatives


def _skipped(stanza):
    return stanza.get("Essential") == "yes" or stanza.get("Priority") in SKIP_PRIORITY


def resolve(index, wanted):
    """(names, missing): every package the wanted ones need, wanted included,
    minus what every system has. An alternative (a | b) takes the first that the
    index has, real or provided. missing lists names nothing in the index can
    satisfy: the builder refuses to bundle a group with any."""
    provides = _provides(index)
    names, missing, queue = set(), [], list(wanted)
    while queue:
        name = queue.pop()
        if name in names:
            continue
        stanza = index.get(name)
        if stanza is None:
            missing.append(name)
            continue
        names.add(name)
        for alternatives in _clauses(stanza):
            pick = None
            for alt in alternatives:
                if alt in index:
                    pick = alt
                    break
                if alt in provides:
                    pick = provides[alt][0]
                    break
            if pick is None:
                missing.append(" | ".join(alternatives))
            elif not _skipped(index[pick]):
                queue.append(pick)
    return names, sorted(set(missing) - names)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def repo_packages(stanzas):
    """The Packages file of a flat repository holding exactly these stanzas,
    each pointing at its file beside the index (Filename: ./name.deb)."""
    out = []
    for st in stanzas:
        raw = re.sub(r"^Filename: .*$", f"Filename: ./{st['Filename'].rsplit('/', 1)[-1]}",
                     st["_raw"], flags=re.M)
        out.append(raw)
    return "\n\n".join(out) + "\n"


def repo_name(distro):
    """The folder a distribution's repository lives in: debian-trixie-arm64."""
    return f"{distro['id']}-{distro['suite']}-{distro['arch']}"


def _order(c):
    """dpkg's weight of one non-digit character ("" is the end): ~ first, then the
    end, letters, everything else."""
    if c == "~":
        return -1
    if not c:
        return 0
    return ord(c) if c.isalpha() else ord(c) + 256


def _compare_part(a, b):
    """dpkg's verrevcmp over an upstream version or a revision."""
    i = j = 0
    while i < len(a) or j < len(b):
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ac = _order(a[i] if i < len(a) and not a[i].isdigit() else "")
            bc = _order(b[j] if j < len(b) and not b[j].isdigit() else "")
            if ac != bc:
                return ac - bc
            i, j = i + 1, j + 1
        m = re.match(r"\d*", a[i:]).group()
        n = re.match(r"\d*", b[j:]).group()
        if int(m or 0) != int(n or 0):
            return int(m or 0) - int(n or 0)
        i, j = i + len(m), j + len(n)
    return 0


def _split(version):
    epoch, _, rest = version.rpartition(":") if ":" in version else ("0", "", version)
    upstream, _, revision = rest.rpartition("-") if "-" in rest else (rest, "", "")
    return int(epoch or 0), upstream, revision


def compare_versions(a, b):
    """Below, equal or above zero as Debian version a is older than, the same as or
    newer than b (dpkg --compare-versions)."""
    ea, ua, ra = _split(a)
    eb, ub, rb = _split(b)
    return (ea - eb) or _compare_part(ua, ub) or _compare_part(ra, rb)


def overlay(index, over):
    """index with over's packages added, and over's build taken where it is newer:
    what apt picks with both archives in its sources (Raspberry Pi OS)."""
    out = dict(index)
    for name, st in over.items():
        if name not in out or compare_versions(st["Version"], out[name]["Version"]) > 0:
            out[name] = st
    return out
