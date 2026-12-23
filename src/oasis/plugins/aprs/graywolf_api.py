"""Cookie-authenticated GrayWolf management API on loopback."""
import http.client
import urllib.parse
import json
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

BASE = "http://127.0.0.1:8080"
TIMEOUT_S = 4.0


class GraywolfError(Exception):
    pass


class Client:
    def __init__(self, username, password, base=BASE, timeout=TIMEOUT_S):
        self.base, self.username, self.password, self.timeout = base.rstrip("/"), username, password, timeout
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.authed = False

    def _raw(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base}/api{path}", data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        with self.opener.open(req, timeout=self.timeout) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}

    def _login(self):
        try:
            self._raw("POST", "/auth/login", {"username": self.username, "password": self.password})
        except (http.client.HTTPException, OSError, ValueError) as exc:
            raise GraywolfError(f"login: {exc}") from exc
        self.authed = True

    def _call(self, method, path, body=None):
        """Logged in on first use; once more after a 401 (the session expired)."""
        if not self.authed:
            self._login()
        try:
            return self._raw(method, path, body)
        except urllib.error.HTTPError as exc:
            if exc.code != 401:
                raise GraywolfError(f"{method} {path}: HTTP {exc.code}") from exc
        except (http.client.HTTPException, OSError, ValueError) as exc:
            raise GraywolfError(f"{method} {path}: {exc}") from exc
        self.authed = False
        self._login()
        try:
            return self._raw(method, path, body)
        except (http.client.HTTPException, OSError, ValueError) as exc:
            raise GraywolfError(f"{method} {path}: {exc}") from exc

    def reachable(self):
        """GrayWolf answers at all (a 401 is an answer)."""
        try:
            self._raw("GET", "/health")
            return True
        except urllib.error.HTTPError:
            return True
        except (http.client.HTTPException, OSError, ValueError):
            return False

    def accepted(self):
        """These credentials log in now (a fresh session, never a kept one)."""
        self.authed = False
        self.jar.clear()
        try:
            self._login()
            return True
        except GraywolfError:
            return False

    def position_log(self):
        """Whether GrayWolf's persistent position log is on (GET /position-log)."""
        return bool(self._call("GET", "/position-log").get("enabled"))

    def beacons(self):
        data = self._call("GET", "/beacons")
        return data if isinstance(data, list) else data.get("beacons", [])

    def create(self, payload):
        data = self._call("POST", "/beacons", payload)
        bid = data.get("id") or (data.get("beacon") or {}).get("id")
        if not bid:
            raise GraywolfError(f"create: no id in {data!r}")
        return str(bid)

    def update(self, bid, payload):
        self._call("PUT", f"/beacons/{bid}", payload)

    def delete(self, bid):
        self._call("DELETE", f"/beacons/{bid}")

    def send_now(self, bid):
        self._call("POST", f"/beacons/{bid}/send")

    def direct_allowed(self, call):
        groups = self._call("GET", "/messages/tactical")
        if not isinstance(groups, list):
            raise GraywolfError("invalid tactical list")
        return all(isinstance(g, dict) and isinstance(g.get("callsign"), str)
                   and g["callsign"].strip().upper() != call for g in groups)

    def send_message(self, to, text):
        # Never replay a POST, even on session expiry.
        if not self.authed:
            self._login()
        try:
            return self._raw("POST", "/messages", {"to": to, "text": text})
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 401, 403):
                return {"status": "failed"}
            raise GraywolfError("unconfirmed") from exc
        except (http.client.HTTPException, OSError, ValueError) as exc:
            raise GraywolfError("unconfirmed") from exc

    def messages(self, since, cursor):
        query = urllib.parse.urlencode(dict(thread_kind="dm", folder="all", since=since,
                                            cursor=cursor, limit=500))
        data = self._call("GET", "/messages?" + query)
        if not (isinstance(data, dict) and isinstance(data.get("changes"), list)
                and isinstance(data.get("cursor", ""), str)):
            raise GraywolfError("invalid message page")
        return data["changes"], data.get("cursor", "")

    def message_events(self):
        self._login()
        try:
            with self.opener.open(self.base + "/api/messages/events", timeout=45) as stream:
                yield True
                for line in stream:
                    if line.startswith(b"data:"):
                        yield True
                    elif line.startswith(b":"):
                        yield False
        except (http.client.HTTPException, OSError, ValueError) as exc:
            raise GraywolfError("message stream offline") from exc
