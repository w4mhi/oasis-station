"""DIAG's saved report: the evidence as one text file, before a reboot loses
the journal (Pi OS keeps it in RAM). Everything in it is what DIAG shows, read
the same way and masked the same way. English: it is what leaves the station.
"""
import json
import time
from datetime import datetime

from oasis.common import diag, safety
from oasis.server import api_diag
from oasis.server.api_station import _open

RULE = "=" * 78
FILE_LINES = 400                # of one host file


def disk_limits():
    """{"warn", "stop"} in percent: safety's own thresholds for the disk, or None each."""
    conn = _open()
    if conn is None:
        return {"warn": None, "stop": None}
    try:
        t = safety.thresholds(conn)
    finally:
        conn.close()
    return {"warn": t["warn"].get("disk_pct"), "stop": t["soft"].get("disk_pct")}


def _when(unix):
    return "-" if unix is None else datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M:%S")


def _size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _head(title):
    return ["", RULE, title, RULE]


def _services(rows):
    out = _head("SERVICES: who holds each")
    for r in rows:
        gates = "  ".join(f"{g}={a}" for g, a in r["gates"])
        out.append(f"{r['key']:<28} {r['verdict']:<16} held by {r['owner']}")
        out.append(f"    gates  {gates}")
        for u in r["units"]:
            out.append(f"    unit   {u['unit']}  {u['active'] or 'unknown'}"
                       + (f" ({u['sub']})" if u.get("sub") else "")
                       + (f"  result {u['result']}" if u.get("result") not in (None, "success") else "")
                       + (f"  since {_when(u['since'])}" if u.get("since") else ""))
        if r.get("ladder") and r["ladder"].get("attempts"):
            out.append(f"    retry  attempt {r['ladder']['attempts']}")
        if r.get("stopped"):
            out.append(f"    stopped by {r['stopped']['by']} at {r['stopped']['at']}")
    return out


def _journals(facts):
    out = _head("JOURNALS: this boot, every unit of every service")
    for fact in facts:
        if not fact["units"]:
            continue
        lines, restricted = api_diag.journal(fact["units"])
        out += ["", f"--- {fact['key']}: {', '.join(fact['units'])}"]
        if restricted:
            out.append("    (the operator may not read the system journal: only its own lines)")
        out += [f"{_when(ln['t'])} {ln['unit']}: {ln['msg']}" for ln in lines] or ["    (no lines)"]
    return out


def _events(boot):
    out = _head("OASIS EVENTS: this boot, from state.db")
    conn = _open()
    if conn is None:
        return out + ["(no data directory)"]
    try:
        rows = conn.execute("SELECT at, level, topic, source, data FROM event ORDER BY id DESC LIMIT 5000").fetchall()
    finally:
        conn.close()
    kept = []
    for at, level, topic, source, data in rows:
        try:
            if boot is not None and datetime.fromisoformat(at).timestamp() < boot:
                break
        except ValueError:
            continue
        try:
            doc = diag.mask_value("", json.loads(data))
        except ValueError:
            doc = {}
        kept.append(f"{at} {level:<7} {topic:<28} {source or '-':<14} {json.dumps(doc, sort_keys=True)}")
    return out + (kept[::-1] or ["(none)"])


def _settings(facts, shown):
    out = _head("SETTINGS: from OASIS, and on the host")
    for fact in facts:
        handed = api_diag.handed(fact)
        would = api_diag.would_write(fact)
        files = api_diag.host_files(fact, shown, would)
        if not handed and not files:
            continue
        out += ["", f"--- {fact['key']}"]
        for sec in handed:
            out.append(f"  [{sec.get('name') or sec.get('title')}]")
            out += [f"    {k} = {v}" for k, v in sec["rows"]]
        if would and would.get("refused"):
            out.append(f"  OASIS would not write its files now: {would['refused']}")
        for f in files:
            word = "differs" if f.get("generated") == "differs" else f["state"] or "-"
            out.append(f"  {f['path']}  [{word}]  {f['owner'] or '-'}  {_when(f['mtime'])}  read by {f['unit']}")
            if f["state"] in ("missing", "unreadable"):
                continue
            text, cut = api_diag._read(f["path"])
            if text is None:
                continue
            if f.get("generated") == "differs":
                body = [f"    {mark or ' '} {line}" for mark, line in diag.against(text, would["files"][f["path"]])]
            else:
                body = [f"      {diag.mask_line(line)}" for line in text.splitlines()]
            out += body[:FILE_LINES] + (["      (cut)"] if cut or len(body) > FILE_LINES else [])
    return out


def _verify(doc):
    out = _head("VERIFY: the tree and the grants")
    if not doc:
        return out + ["(VERIFY has not been run)"]
    tree, grants = doc["tree"], doc["grants"]
    out.append(f"run {_when(doc['at'])}, version {doc['version']}, took {doc['took_s']} s")
    if not tree["available"]:
        out.append("tree: no MANIFEST.json here (a development checkout)")
    else:
        c = tree["counts"]
        out.append(f"tree: {tree['files']} files; {c['missing']} missing, {c['altered']} altered, {c['extra']} not in the release")
        for kind in ("missing", "altered", "extra"):
            out += [f"  {kind:<8} {f['path']}  {_when(f['mtime'])}" for f in tree[kind]]
    if not grants["available"]:
        out.append("grants: sudo could not be asked")
    out.append(f"grants: {grants['units']} units and {grants['helpers']} helpers granted; "
               f"{grants['missing_n']} not granted, {len(grants['older'])} older copies")
    out += [f"  not granted  {c}" for c in grants["missing"]] + [f"  older copy   {p}" for p in grants["older"]]
    return out


def _storage(doc):
    out = _head("STORAGE: what uses the disk")
    if not doc:
        return out + ["(STORAGE has not been read)"]
    out.append(f"read {_when(doc['at'])}")
    if doc.get("disk"):
        d = doc["disk"]
        out.append(f"disk: {d['pct']} % used, {_size(d['used'])} of {_size(d['total'])}")
    for title, rows in (("the station's own (data/)", doc["own"]), ("beside it", doc["beside"])):
        out.append(f"  {title}")
        for r in rows:
            budget = f"  of {_size(r['budget'])}" if r.get("budget") else ""
            out.append(f"    {_size(r['size']):>10}{budget}  {r['id']}  {r['path']}" + ("  (partly unreadable)" if r["partial"] else ""))
    return out


def _mb(n):
    return "-" if n is None else _size(n)


def _host(doc):
    out = _head("HOST: the machine")
    if not doc:
        return out + ["(could not be read)"]
    b, c, m, s = doc["board"], doc.get("cpu") or {}, doc.get("memory") or {}, doc.get("system") or {}
    out.append(f"board: {b.get('model') or '-'}  revision {b.get('revision') or '-'}  serial {b.get('serial') or '-'}")
    if c:
        out.append(f"cpu: {len(c['cores'])} x {c.get('model') or '-'} {c.get('arch')}  {c.get('min')}-{c.get('max')} MHz"
                   f"  {c.get('governor') or '-'}  now {', '.join(str(k['mhz']) for k in c['cores'])} MHz")
    if m:
        out.append(f"memory: {_mb(m['ram'])} RAM, {_mb(m.get('available'))} available; swap {_mb(m['swap'])}"
                   f" ({m.get('swap_kind') or '-'}), {_mb(m['swap'] - m['swap_free'])} used")
    out.append(f"system: {s.get('os') or '-'}  kernel {s.get('kernel') or '-'}  python {s.get('python') or '-'}"
               f"  firmware {s.get('firmware') or '-'}")
    p = doc.get("power")
    if p:
        f = p.get("flags") or {}
        out.append(f"power: throttled {f.get('raw', '-')}; now {[k for k, v in f.get('now', {}).items() if v] or 'none'},"
                   f" since boot {[k for k, v in f.get('ever', {}).items() if v] or 'none'}")
        out.append("  volts: " + "  ".join(f"{k} {v:.3f}" for k, v in
                                           ([("supply", p["supply_v"])] if p.get("supply_v") else []) + list(p["volts"].items())))
    u = doc.get("usb")
    if u:
        out.append(f"usb: {u['declared_ma']} mA declared from the Pi, of {u.get('budget_ma') or '-'} mA")
        for bus in u["buses"]:
            out.append(f"  bus {bus['bus']} (USB {bus.get('usb') or '-'}, {bus.get('speed') or '-'} Mb/s)")
            out += [f"    {d['port']:<8} {d['vid']}:{d['pid']}  {d.get('maker') or ''} {d.get('product') or ''}  serial {d.get('serial') or '-'}"
                    f"  {d.get('speed') or '-'} Mb/s  {d.get('ma') or 0} mA" + (f"  OASIS {d['kind'] or d['part_of']}" if d["kind"] or d["part_of"] else "")
                    + ("" if d["from_pi"] else "  (hub's supply)") for d in bus["devices"]]
    for card in doc.get("sound") or []:
        out.append(f"sound: card {card['index']} {card['id']} ({card['name']})" + (f"  OASIS {card['kind']}" if card["kind"] else ""))
    bc = doc.get("boot_config")
    if bc:
        out.append(f"{bc['path']}: overlays {', '.join(bc['overlays']) or '-'}; params {', '.join(bc['params']) or '-'}")
    h = doc.get("header")
    if h:
        out.append("header: " + "  ".join(f"{k} {', '.join(v) or '-'}" for k, v in h.items()))
    for d in doc.get("disks") or []:
        out.append(f"disk: {d['name']} {d.get('kind') or '-'} {d.get('model') or ''} {_mb(d.get('size'))}")
        out += [f"  {p['name']} {p.get('fstype') or '-'} {p.get('mount') or '-'} {_mb(p.get('size'))}" for p in d["parts"]]
    for n in doc.get("network") or []:
        out.append(f"net: {n['name']} {n.get('driver') or '-'} {n.get('mac') or '-'} {'up' if n['up'] else 'down'}"
                   f" {n.get('mbps') or '-'} Mb/s {', '.join(n['ipv4']) or '-'}")
    return out


def build(parts, ctx):
    """The report's text. ctx: {"at": datetime, "host", "version", "verify", "storage", "machine"}."""
    boot = api_diag._boot()
    out = [f"OASIS report  {ctx['at'].strftime('%Y-%m-%d %H:%M:%S')}  {ctx['host']}  version {ctx['version']}",
           f"boot {_when(boot)}  up {int((time.time() - boot) // 60) if boot else '-'} min",
           f"parts: {', '.join(parts)}", "Passwords, secrets and tokens are masked."]
    facts = api_diag.facts() if {"services", "journals", "settings"} & set(parts) else []
    shown = api_diag.show(sorted({u for f in facts for u in f["units"]})) if facts else {}
    if "services" in parts:
        conn = _open()
        try:
            out += _services([api_diag._row(f, shown, conn) for f in facts])
        finally:
            if conn is not None:
                conn.close()
    if "journals" in parts:
        out += _journals(facts)
    if "events" in parts:
        out += _events(boot)
    if "settings" in parts:
        out += _settings(facts, shown)
    if "verify" in parts:
        out += _verify(ctx.get("verify"))
    if "storage" in parts:
        out += _storage(ctx.get("storage"))
    if "host" in parts:
        out += _host(ctx.get("machine"))
    return "\n".join(out) + "\n"
