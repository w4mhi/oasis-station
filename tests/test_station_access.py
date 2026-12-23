"""Approved devices (common/station_access.py): a request, its code, the master's
answer, and a list that never expires but is deleted on demand."""
from oasis.common import station_access as A


def db(tmp_path):
    return A.connect(tmp_path / "access" / "devices.db")


def test_a_request_keeps_only_the_secrets_hash_and_gives_a_four_digit_code(tmp_path):
    conn = db(tmp_path)
    secret, code = A.ask(conn, "  Dan's   tablet ", "192.168.1.20", "Firefox", now=1000)
    assert len(code) == 4 and code.isdigit()
    assert secret not in str(conn.execute("SELECT * FROM requests").fetchall())
    assert A.pending(conn, now=1001)[0]["name"] == "Dan's tablet"
    assert A.request_of(conn, secret, now=1001) == {"code": code, "state": "pending"}


def test_approval_turns_the_same_secret_into_a_device(tmp_path):
    conn = db(tmp_path)
    secret, _ = A.ask(conn, "Tablet", "192.168.1.20", "x", now=1000)
    rid = A.pending(conn, now=1000)[0]["id"]
    assert A.decide(conn, rid, True, now=1010)["name"] == "Tablet"
    assert A.device(conn, secret)["name"] == "Tablet" and A.pending(conn, now=1010) == []
    assert A.approved(secret, tmp_path / "access" / "devices.db") == "Tablet"
    assert A.approved("other", tmp_path / "access" / "devices.db") is None


def test_a_refusal_is_said_to_the_device_and_gives_nothing(tmp_path):
    conn = db(tmp_path)
    secret, _ = A.ask(conn, "Phone", "", "", now=1000)
    A.decide(conn, A.pending(conn, now=1000)[0]["id"], False, now=1001)
    assert A.request_of(conn, secret, now=1002)["state"] == "refused" and A.device(conn, secret) is None


def test_a_request_waits_ten_minutes_and_a_flood_is_refused(tmp_path):
    conn = db(tmp_path)
    secret, _ = A.ask(conn, "Phone", "", "", now=1000)
    rid = A.pending(conn, now=1000)[0]["id"]
    assert A.decide(conn, rid, True, now=1000 + A.REQUEST_S + 1) is None
    for i in range(A.MAX_PENDING):
        A.ask(conn, f"d{i}", "", "", now=5000)
    assert A.ask(conn, "one more", "", "", now=5000) is None


def test_asking_again_replaces_the_request_with_a_new_code(tmp_path):
    conn = db(tmp_path)
    secret, _ = A.ask(conn, "Phone", "", "", now=1000)
    again, _ = A.ask(conn, "Phone", "", "", secret=secret, now=1001)
    assert again == secret and len(A.pending(conn, now=1001)) == 1


def test_devices_never_expire_and_are_deleted_one_or_all(tmp_path):
    conn = db(tmp_path)
    ids = []
    for name in ("A", "B", "C"):
        s, _ = A.ask(conn, name, "", "", now=1000)
        ids.append(A.decide(conn, A.pending(conn, now=1000)[-1]["id"], True, now=1000)["id"])
    assert [d["name"] for d in A.devices(conn)] == ["A", "B", "C"]
    assert A.delete(conn, ids[0]) == "A"
    assert A.delete(conn) == 2 and A.devices(conn) == []
