"""Information by mail: requests WINLINK writes into Pat's outbox for the
operator to send (the Winlink Inquiry Server, SailDocs), and where each one is.
A press only queues: the operator's CONNECT sends, and APPLY is the operator's
choice. The state is read from Pat's folders each time, never kept; the ledger
(data/winlink/requests.json) holds only which reply was applied. Stdlib only."""
from datetime import datetime, timedelta, timezone

from oasis.common import jsonfile, paths

INQUIRY = "INQUIRY"
SAILDOCS = "query@saildocs.com"
SENT_FOR = timedelta(hours=24)            # SENT with no reply: back to GET after this

# id: to, subject, the body's IDs, what APPLY does (None: read it in Pat;
# "plugin": the installed feature whose manifest "winlink_inquiry" names it),
# how long it stays fresh, about how big the reply is (bytes: the catalog's SIZE),
# marks: a reply titled by its source, not its ID ("INQUIRY - <url>"), and
# every_h: the least time between two that left (the source's own pace; no
# published limit, but asking faster only repeats the same data).
REQUESTS = {
    # Always LIST: the catalog's UPDATE_CAT is a help file, not an update.
    "catalog": {"to": INQUIRY, "subject": "REQUEST", "ids": ["LIST"], "apply": "catalog", "fresh_days": 30,
                "size": 180703, "every_h": 168},
    "keps": {"to": INQUIRY, "subject": "REQUEST", "ids": ["HAM.2KEPS"], "apply": "plugin", "fresh_days": 3,
             "size": 15960, "marks": ["GROUP=AMATEUR"], "every_h": 12},
    # HAMQSL's report through SailDocs, as old oasis asked for it: the XML comes back attached.
    "solar": {"to": SAILDOCS, "subject": "Propagation", "body": "send http://hamqsl.com/solarrss.php",
              "mark": "solarrss.php", "apply": "solar", "fresh_days": 1, "size": 4000, "every_h": 3},
    # Winlink answers NEARBY from the last position reported: one goes first, in the same connect.
    "nearby": {"to": INQUIRY, "subject": "REQUEST", "ids": ["WL2K_NEARBY"], "apply": "nearby", "fresh_days": 1,
               "size": 20000, "position": True, "every_h": 6},
}
ORDER = ["catalog", "keps", "solar", "nearby"]


def ledger_path():
    return paths.data_dir() / "winlink" / "requests.json"


def ledger():
    doc = jsonfile.read_json(str(ledger_path()), default={})
    applied = doc.get("applied") if isinstance(doc, dict) else None
    return {"applied": applied if isinstance(applied, dict) else {}}


def record_applied(req_id, mid, now):
    doc = ledger()
    doc["applied"][req_id] = {"mid": mid, "at": now.isoformat()}
    jsonfile.write_json(str(ledger_path()), doc)


def body_of(req_id):
    req = REQUESTS[req_id]
    return req["body"] if "body" in req else "\r\n".join(req["ids"])


def inquiry_body(ids):
    """A REQUEST of the catalog's IDs, one per line (CHOOSE)."""
    return "\r\n".join(ids)


# ── Pat's messages ─────────────────────────────────────────────────────────────
def when(msg):
    """A message's Date as an aware datetime, or None."""
    try:
        d = datetime.fromisoformat(str(msg.get("Date") or ""))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def addrs(msg, field="To"):
    return [str((a or {}).get("Addr") or "").upper() for a in (msg.get(field) or [])]


def sender(msg):
    return str((msg.get("From") or {}).get("Addr") or "").upper()


def is_to(msg, to):
    """INQUIRY matches INQUIRY@winlink.org too; a full address only itself."""
    want = to.upper()
    return any(a == want if "@" in want else a.split("@")[0] == want for a in addrs(msg))


def body_lines(msg):
    return {line.strip().upper() for line in str(msg.get("Body") or "").splitlines() if line.strip()}


def is_ours(req_id, msg):
    """An outgoing message (out or sent, with its Body) that is this request."""
    req = REQUESTS[req_id]
    if not is_to(msg, req["to"]):
        return False
    if req["to"] == SAILDOCS:
        return req["mark"].upper() in str(msg.get("Body") or "").upper()
    if str(msg.get("Subject") or "").strip().upper() != "REQUEST":
        return False
    lines = body_lines(msg)
    return bool(lines & {i.upper() for i in req["ids"]})


def is_reply(req_id, msg):
    """An inbox message that answers this request: the Inquiry Server's
    "INQUIRY: <ID>" or "INQUIRY - <source>" from SERVICE, or SailDocs' reply
    carrying the report."""
    req = REQUESTS[req_id]
    who = sender(msg)
    subject = str(msg.get("Subject") or "").strip().upper()
    if req["to"] == SAILDOCS:
        files = [str((f or {}).get("Name") or "").lower() for f in (msg.get("Files") or [])]
        return who.endswith("SAILDOCS.COM") and (req["mark"] in files or req["mark"].upper() in subject)
    if who != "SERVICE":
        return False
    if subject.startswith("INQUIRY:"):
        return subject.split(":", 1)[1].strip() in {i.upper() for i in req["ids"]}
    return subject.startswith("INQUIRY -") and any(m in subject for m in req.get("marks", []))


def is_alert(req_id, msg):
    """The Inquiry Server's refusal: "Inquiry Alert Re: <ID>" (NEARBY with no position on file)."""
    subject = str(msg.get("Subject") or "").strip().upper()
    if sender(msg) != "SERVICE" or not subject.startswith("INQUIRY ALERT RE:"):
        return False
    return subject.split(":", 1)[1].strip() in {i.upper() for i in REQUESTS[req_id].get("ids") or []}


def alert_reason(body):
    """The line after "The probable reason was:", or None."""
    lines = [ln.strip() for ln in str(body or "").splitlines()]
    for i, ln in enumerate(lines):
        if ln.lower().startswith("the probable reason was"):
            return next((x for x in lines[i + 1:] if x), None)
    return None


def is_position_report(msg):
    """Pat's own position report (POST /api/posreport), queued before NEARBY."""
    return any(a.split("@")[0] == "QTH" for a in addrs(msg)) or \
        str(msg.get("Subject") or "").upper().startswith("POSITION REPORT")


def newest(msgs):
    dated = [m for m in msgs if when(m)]
    return max(dated, key=when) if dated else None


def state_of(req_id, outs, sents, inbox, applied, now, can_apply=None):
    """{"state": idle | queued | sent | reply | failed, "at": ISO of what OASIS holds or None,
    "fresh": bool, "queued": [MID], "reply": MID or None, "alert": MID or None,
    "next_at": ISO before which another GET is refused, or None}.
    outs and sents carry their Body; can_apply: whether APPLY has somewhere to go."""
    req = REQUESTS[req_id]
    can_apply = bool(req["apply"]) if can_apply is None else can_apply
    queued = [m["MID"] for m in outs if is_ours(req_id, m)]
    last_sent = newest([m for m in sents if is_ours(req_id, m)])
    last_reply = newest([m for m in inbox if is_reply(req_id, m)])
    last_alert = newest([m for m in inbox if is_alert(req_id, m)])
    done = applied.get(req_id) or {}
    out = {"state": "idle", "at": None, "fresh": False, "queued": queued, "reply": None, "alert": None,
           "next_at": None}
    # What OASIS holds: an applied reply's time, or, read in Pat, the last reply's.
    held = datetime.fromisoformat(done["at"]) if can_apply and done.get("at") else \
        (when(last_reply) if last_reply and not can_apply else None)
    if held:
        out["at"], out["fresh"] = held.isoformat(), now - held <= timedelta(days=req["fresh_days"])
    answered = max([when(m) for m in (last_reply, last_alert) if m], default=None)
    if queued:
        out["state"] = "queued"
    elif last_sent and (not answered or answered < when(last_sent)) and now - when(last_sent) <= SENT_FOR:
        out["state"] = "sent"
    elif last_alert and (not last_reply or when(last_reply) < when(last_alert)) and \
            (not last_sent or when(last_alert) >= when(last_sent)):
        out["state"], out["alert"] = "failed", last_alert["MID"]
    elif last_reply and can_apply and done.get("mid") != last_reply["MID"]:
        out["state"], out["reply"] = "reply", last_reply["MID"]
    # The wait counts from what left; a refusal (FAILED) may be asked again at once.
    if last_sent and out["state"] != "failed":
        due = when(last_sent) + timedelta(hours=req["every_h"])
        if due > now:
            out["next_at"] = due.isoformat()
    return out


# ── what goes to Pat ───────────────────────────────────────────────────────────
def rfc3339(now):
    return now.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def multipart(fields, boundary="oasis-request-boundary"):
    """(body bytes, content type) of plain text fields, as Pat's outbox takes them."""
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n')
    parts.append(f"--{boundary}--\r\n")
    return "".join(parts).encode("utf-8"), f"multipart/form-data; boundary={boundary}"


def message(to, subject, body, now):
    return multipart({"to": to, "subject": subject, "body": body, "date": rfc3339(now)})


def position(lat, lon, now):
    """Pat's position report body (its web UI's own fields)."""
    return {"lat": round(float(lat), 4), "lon": round(float(lon), 4), "comment": "", "date": rfc3339(now)}
