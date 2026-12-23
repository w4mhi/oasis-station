"""Shared incident journal. A stale screen must never modify a different incident."""
import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request, send_from_directory

from oasis.common import features, layout, maps, paths
from oasis.plugins.aprs import broadcast
from oasis.plugins.aprs.graywolf_api import GraywolfError
from oasis.server import access
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("eoc", __name__)


@bp.get("/eoc", strict_slashes=False)
def console():
    return send_from_directory(features.folder("eoc") / "web", "index.html")


def connect():
    folder = paths.data_dir() / "eoc"
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "eoc.db", timeout=10)
    db.execute("PRAGMA synchronous=FULL")
    db.execute("""CREATE TABLE IF NOT EXISTS event (
        seq INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, at REAL NOT NULL,
        author TEXT NOT NULL, body TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS sync (start INTEGER PRIMARY KEY, cursor TEXT)")
    return db


def revision(db):
    return db.execute("SELECT coalesce(max(seq),0) FROM event").fetchone()[0]


@bp.get("/api/eoc")
def read():
    since = request.args.get("since", 0, type=int)
    with closing(connect()) as db:
        db.execute("BEGIN")
        seq = revision(db)
        start = active(db)
        after = since if start <= since <= seq else 0
        rows = db.execute("SELECT seq,at,author,body FROM event WHERE seq>=? AND seq>? ORDER BY seq",
                          (start, after))
        events = [dict(json.loads(body), seq=n, at=at, author=author) for n, at, author, body in rows]
    return jsonify(ok=True, now=time.time(), start=start, seq=seq, events=events,
                   aprs=enabled(), traffic="stations_heard" in layout.capabilities())


@bp.get("/api/eoc/watch")
def pending_watches():
    """Wall needs only the active incident's outstanding watches."""
    with closing(connect()) as db:
        db.execute("BEGIN")
        start = active(db)
        seq = revision(db)
        rows = db.execute("""SELECT seq,at,author,json_extract(body,'$.text')
            FROM event WHERE seq>? AND json_extract(body,'$.kind')='watch'
            AND seq NOT IN (SELECT json_extract(body,'$.ref') FROM event
                            WHERE seq>? AND json_extract(body,'$.kind')='ack')
            ORDER BY seq""", (start, start))
        watches = [dict(seq=n, at=at, author=author, text=text) for n, at, author, text in rows]
    return jsonify(ok=True, start=start, seq=seq, watches=watches)


def zone_ids(name):
    """Use Maps' allowlist and the same stable polygon keys as the console."""
    try:
        path = maps.overlay(name)
        if not path:
            return set()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["type"] != "FeatureCollection":
            return set()
        ids = set()
        for feature in data["features"]:
            geometry = feature.get("geometry") or {}
            if geometry.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            coords = geometry["coordinates"]
            polygons = [coords] if geometry["type"] == "Polygon" else coords
            if (feature.get("type") != "Feature" or not isinstance(polygons, list) or not polygons
                    or not all(isinstance(poly, list) and poly and all(valid_ring(r) for r in poly)
                               for poly in polygons)):
                return set()
            props = feature.get("properties") or {}
            for value in (props.get("zone"), feature.get("id"), props.get("id"), props.get("name")):
                if isinstance(value, float) and value.is_integer():
                    value = int(value)
                if type(value) is int and abs(value) <= 2**53 - 1 or isinstance(value, str) and value.strip():
                    key = str(value).strip()
                    break
            else:
                continue
            if key in ids:
                return set()
            ids.add(key)
        return ids
    except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError, RuntimeError):
        return set()


def valid_ring(ring):
    return (isinstance(ring, list) and len(ring) >= 4 and ring[0] == ring[-1]
            and all(isinstance(p, list) and len(p) >= 2
                    and all(type(n) in (int, float) and -bound <= n <= bound
                            for n, bound in zip(p, (180, 90))) for p in ring))


def map_change(db, event, now):
    kind = event["kind"]
    key = event["text"].upper()
    overlay = None
    teams, assigned = set(), set()
    place = None
    for row in journal(db, active(db)):
        name = row["text"].upper()
        match row["kind"]:
            case "team":
                teams.add(name)
            case "remove_team":
                teams.discard(name)
                assigned.discard(name)
            case "overlay":
                overlay = row["text"]
            case "assign":
                assigned.add(name)
            case "free":
                assigned.discard(name)
            case "place" | "remove" if name == key:
                place = row if row["kind"] == "place" else None
            case "move" if name == key and place:
                place["seq"] = row["seq"]
    if kind == "overlay":
        return (not assigned or overlay == event["text"]) and bool(zone_ids(event["text"]))
    if kind == "assign":
        return key in teams and overlay == event["overlay"] and event["zone"] in zone_ids(overlay)
    if not place or place["seq"] != event["ref"]:
        return False
    deadline = place.get("until")
    if "duration" in place:
        deadline = place["at"] + place["duration"]
    return deadline is None or deadline > now


def valid_point(data):
    return all(type(data.get(k)) in (int, float) and -limit <= data[k] <= limit
               for k, limit in (("lat", 90), ("lon", 180)))


def valid(data):
    kind = data.get("kind")
    text = data.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        return False
    if kind in ("follow", "unfollow"):
        return (set(data) == {"kind", "text"} and text.isascii()
                and bool(re.fullmatch(r"(?=[A-Z0-9]{3,6}(?:-|$))[A-Z0-9]{1,3}[0-9][A-Z]{1,4}(?:-(?:[1-9]|1[0-5]))?", text)))
    if kind in ("link", "unlink", "direct"):
        call = data.get("call")
        if not isinstance(call, str) or not re.fullmatch(
                r"(?=[A-Z0-9]{3,6}-)[A-Z0-9]{1,3}[0-9][A-Z]{1,4}-(?:[1-9]|1[0-5])", call):
            return False
        if call.startswith(("BLN", "NWS", "ALL", "QST")):
            return False
        if kind == "direct":
            return (set(data) == {"kind", "text", "team", "call"}
                    and isinstance(data["team"], str) and len(text) <= 67
                    and text.isascii() and text.isprintable() and not set(text) & set("{}|~"))
        return set(data) == {"kind", "text", "call"} and len(text) <= 40
    if kind == "overlay":
        return set(data) == {"kind", "text"} and len(text) <= 255
    if kind == "assign":
        return (set(data) == {"kind", "text", "overlay", "zone"} and len(text) <= 40
                and all(isinstance(data[k], str) and data[k].strip() for k in ("overlay", "zone")))
    if kind in ("move", "remove"):
        fields = {"kind", "text", "ref"}
        if kind == "move":
            fields.update(("lat", "lon"))
        return (set(data) == fields and type(data["ref"]) is int and data["ref"] > 0
                and (kind == "remove" or valid_point(data)))
    allowed = {"kind", "text"}
    if kind == "place":
        if "duration" in data:
            if type(data["duration"]) is not int or data["duration"] not in (3600, 14400):
                return False
            allowed.add("duration")
        elif "until" in data:
            if type(data["until"]) is not int or not 0 < data["until"] <= 253402300799:
                return False
            allowed.add("until")
    if kind in ("team", "place"):
        allowed.update(("type", "lat", "lon"))
    if kind == "ack":
        allowed.add("ref")
    if data.keys() - allowed:
        return False
    if kind == "start":
        return len(text) <= 80
    if kind in ("note", "watch", "message"):
        return True
    if kind == "ack":
        return type(data.get("ref")) is int and 0 < data["ref"] < 2**63
    if kind in ("team", "place"):
        if len(text) > 40 or data.get("type") not in ("team", "icp", "staging", "shelter", "aid", "roadblock", "flood", "fire"):
            return False
        if (kind == "team") != (data["type"] == "team"):
            return False
        if kind == "team" and "lat" not in data and "lon" not in data:
            return True
        return valid_point(data)
    return kind in ("route", "site", "free", "voice", "remove_team") and len(text) <= 40


@bp.post("/api/eoc/event")
def append():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return fail(400, "eoc.invalid")
    token = body.get("token")
    if not isinstance(token, str) or not 12 <= len(token) <= 80 or type(body.get("seq")) is not int:
        return fail(400, "eoc.invalid")
    event = {k: v for k, v in body.items() if k not in ("seq", "token")}
    if isinstance(event.get("call"), str) and event["call"].isascii():
        event["call"] = event["call"].upper()
    if event.get("kind") in ("follow", "unfollow") and isinstance(event.get("text"), str) and event["text"].isascii():
        event["text"] = event["text"].strip().upper()
    if not valid(event):
        return fail(400, "eoc.invalid")
    event["text"] = event["text"].strip()
    encoded = json.dumps(event, sort_keys=True, allow_nan=False)
    kind = event["kind"]
    if kind in ("link", "direct", "follow") and not enabled():
        return fail(409, "eoc.disabled")
    if kind == "direct":
        with closing(connect()) as db:
            if not db.execute("SELECT 1 FROM event WHERE token=?", (token,)).fetchone():
                if revision(db) != body["seq"] or not matches(db, event):
                    return fail(409, "eoc.conflict")
                try:
                    api = broadcast.client()
                    if api is None or not api.direct_allowed(event["call"]):
                        return fail(503, "eoc.unavailable")
                except (GraywolfError, OSError):
                    return fail(503, "eoc.unavailable")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT seq,body FROM event WHERE token=?", (token,)).fetchone()
        if previous:
            if previous[1] != encoded:
                return fail(409, "eoc.conflict")
            return jsonify(ok=True, seq=previous[0])
        seq = revision(db)
        if seq != body["seq"]:
            return fail(409, "eoc.conflict")
        if not seq and event["kind"] != "start":
            return fail(400, "eoc.invalid")
        now = time.time()
        if "until" in event and event["until"] <= now:
            return fail(400, "eoc.invalid")
        if kind in ("follow", "unfollow"):
            last = db.execute("""SELECT json_extract(body,'$.kind') FROM event WHERE seq>?
                AND json_extract(body,'$.kind') IN ('follow','unfollow')
                AND json_extract(body,'$.text')=? ORDER BY seq DESC LIMIT 1""", (active(db), event["text"])).fetchone()
            if (last is not None and last[0] == "follow") == (kind == "follow"):
                return fail(409, "eoc.following" if kind == "follow" else "eoc.conflict")
        if kind in ("overlay", "assign", "move", "remove") and not map_change(db, event, now):
            return fail(400, "eoc.invalid")
        if kind in ("link", "unlink", "direct") and not matches(db, event):
            return fail(409, "eoc.conflict")
        if kind in ("route", "site", "free", "voice", "remove_team"):
            teams = team_bindings(db)
            key = event["text"].upper()
            if key not in teams:
                return fail(400, "eoc.invalid")
            if kind == "remove_team" and teams[key]:
                # Close the message window in the same transaction, including for in-flight dispatch.
                unlink = dict(kind="unlink", text=event["text"], call=teams[key])
                db.execute("INSERT INTO event(token,at,author,body) VALUES (?,?,?,?)",
                           (str(uuid.uuid4()), now, g.access_device or request.remote_addr, json.dumps(unlink)))
        if event["kind"] == "ack":
            watch = db.execute("""SELECT json_extract(body,'$.text') FROM event WHERE seq=? AND json_extract(body,'$.kind')='watch'
                AND seq>(SELECT max(seq) FROM event WHERE json_extract(body,'$.kind')='start')
                AND NOT EXISTS (SELECT 1 FROM event WHERE json_extract(body,'$.kind')='ack'
                                AND json_extract(body,'$.ref')=?)""", (event["ref"], event["ref"])).fetchone()
            if not watch or watch[0] != event["text"]:
                return fail(409, "eoc.conflict")
        seq = db.execute("INSERT INTO event(token,at,author,body) VALUES (?,?,?,?)",
                         (token, now, g.access_device or request.remote_addr, encoded)).lastrowid
        if kind == "direct":
            start = active(db)
    client.publish("eoc.changed", {"seq": seq})
    if kind == "direct":
        dispatch(api, seq, event, start)
    return jsonify(ok=True, seq=seq)


def enabled():
    return {"eoc.aprs", "aprs"} <= features.installed_now()


def active(db):
    return db.execute("SELECT max(seq) FROM event WHERE json_extract(body,'$.kind')='start'").fetchone()[0] or 0


def journal(db, start):
    for n, at, raw in db.execute("SELECT seq, at, body FROM event WHERE seq>=? ORDER BY seq", (start,)):
        yield dict(json.loads(raw), seq=n, at=at)


def team_bindings(db):
    teams = {}
    for e in journal(db, active(db)):
        name = e["text"].upper()
        if e["kind"] == "team":
            teams.setdefault(name, None)
        elif e["kind"] == "remove_team":
            teams.pop(name, None)
        elif e["kind"] in ("link", "unlink"):
            teams[name] = e["call"] if e["kind"] == "link" else None
    return teams


def matches(db, event):
    teams = team_bindings(db)
    key = event.get("team", event["text"]).upper()
    if event["kind"] == "link":
        return key in teams and not teams[key] and event["call"] not in teams.values()
    return teams.get(key) == event["call"]


def record(db, **data):
    return db.execute("INSERT INTO event(token,at,author,body) VALUES (?,?,?,?)",
                      (str(uuid.uuid4()), time.time(), "APRS", json.dumps(data))).lastrowid


def status(row):
    value = row.get("status")
    if value in ("queued", "tx_submitted", "sent_rf", "sent_is", "awaiting_ack",
                 "acked", "rejected", "timeout", "failed"):
        return value
    return "unknown"


def dispatch(api, ref, event, start):
    call = event["call"]
    audited = client.publish_once("oasis-web", "aprs.message",
                                  {"by": access.who(), "call": call, "syslog": "aprs.syslog.message"})
    with closing(connect()) as db:
        db.execute("BEGIN")
        changed = db.execute("""SELECT 1 FROM event WHERE seq>? AND json_extract(body,'$.kind')='unlink'
                             AND json_extract(body,'$.call')=?""", (ref, call)).fetchone()
        allowed = audited and enabled() and active(db) == start and not changed and matches(db, event)
    try:
        row = api.send_message(call, event["text"]) if allowed else {"status": "failed"}
    except GraywolfError:
        return
    if not isinstance(row, dict):
        return
    mid = row.get("id")
    if row != {"status": "failed"} and not (
            type(mid) is int and mid > 0 and row.get("direction") == "out"
            and row.get("thread_kind") == "dm" and row.get("peer_call") == call):
        return
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if active(db) != start:
            return
        seq = record(db, kind="delivery", text=call, ref=ref, mid=str(mid) if mid else None, status=status(row))
        # A notification may beat the POST response. Refresh current message snapshots.
        if mid:
            db.execute("DELETE FROM sync WHERE start=?", (start,))
    client.publish("eoc.changed", {"seq": seq})


def reconcile(db, start, changes):
    windows, open_links, sent, seen = [], {}, {}, set()
    for e in journal(db, start):
        kind = e["kind"]
        if kind == "link":
            windows.append(e)
            open_links[e["call"]] = e
        elif kind == "unlink":
            open_links.pop(e["call"])["end"] = e["at"]
        elif kind == "delivery":
            sent[e["mid"]] = e
        elif kind == "reply":
            seen.add(e["mid"])
    for change in changes:
        row = change.get("message") if isinstance(change, dict) else None
        if (not isinstance(row, dict) or row.get("thread_kind") != "dm"
                or type(row.get("id")) is not int or row["id"] <= 0):
            continue
        mid, call = str(row["id"]), row.get("peer_call")
        if row.get("direction") == "out":
            previous = sent.get(mid)
            if previous and previous["text"] == call and previous["status"] != status(row):
                previous["status"] = status(row)
                record(db, kind="delivery", text=call, ref=previous["ref"], mid=mid, status=status(row))
            continue
        if (row.get("direction") != "in" or row.get("kind", "text") != "text" or mid in seen
                or row.get("is_ack") or row.get("is_bulletin") or row.get("from_call") != call
                or row.get("thread_key", call) != call
                or not isinstance(row.get("text"), str)):
            continue
        try:
            at = datetime.fromisoformat(row.get("received_at") or row.get("created_at")).timestamp()
        except (TypeError, ValueError, OverflowError):
            continue
        for link in windows:
            if link["call"] == call and link["at"] <= at < link.get("end", time.time()):
                record(db, kind="reply", text=row["text"], team=link["text"], call=call, mid=mid, received=at)
                seen.add(mid)
                break


@bp.get("/api/eoc/messages")
def messages():
    if not enabled():
        return fail(409, "eoc.disabled")
    with closing(connect()) as db:
        start = active(db)
        if not start:
            return jsonify(ok=True)
        seq = revision(db)
        at, = db.execute("SELECT at FROM event WHERE seq=?", (start,)).fetchone()
        cursor, = db.execute("SELECT cursor FROM sync WHERE start=?", (start,)).fetchone() or ("",)
        since = datetime.fromtimestamp(at, timezone.utc).isoformat()
        try:
            api = broadcast.client()
            if not api:
                return fail(503, "eoc.unavailable")
            for _ in range(10):
                changes, next_cursor = api.messages(since, cursor)
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    current, = db.execute("SELECT cursor FROM sync WHERE start=?", (start,)).fetchone() or ("",)
                    if active(db) != start or revision(db) != seq or current != cursor:
                        return jsonify(ok=True, again=True)
                    reconcile(db, start, changes)
                    db.execute("INSERT OR REPLACE INTO sync VALUES (?,?)", (start, next_cursor or cursor))
                    latest = revision(db)
                if latest != seq:
                    seq = latest
                    client.publish("eoc.changed", {"seq": seq})
                if not changes or not next_cursor or cursor == next_cursor or len(changes) < 500:
                    return jsonify(ok=True)
                cursor = next_cursor
            return jsonify(ok=True, again=True)
        except (GraywolfError, OSError):
            return fail(503, "eoc.unavailable")
