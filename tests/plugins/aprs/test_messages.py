import urllib.error

import pytest

from oasis.plugins.aprs.graywolf_api import Client, GraywolfError


def test_messages_use_defaults_and_never_retry(monkeypatch):
    api = Client("user", "secret")
    calls = []

    def raw(method, path, body=None):
        calls.append((method, path, body))
        if path == "/messages/tactical":
            return [{"callsign": "N0CALL-7"}]
        if path.startswith("/messages?"):
            return {"changes": [], "cursor": "next"}
        if path == "/messages":
            raise urllib.error.HTTPError("", 401, "expired", {}, None)

    monkeypatch.setattr(api, "_raw", raw)
    assert not api.direct_allowed("N0CALL-7")
    assert api.direct_allowed("N0CALL-8")
    assert api.messages("now", "a+b") == ([], "next")
    assert "cursor=a%2Bb" in calls[-1][1]
    assert api.send_message("N0CALL-8", "Report") == {"status": "failed"}
    assert [c for c in calls if c[1] == "/messages"] == [
        ("POST", "/messages", {"to": "N0CALL-8", "text": "Report"})]


def test_no_timeout_replay(monkeypatch):
    api = Client("user", "secret")
    api.authed = True
    calls = []

    def timeout(*args):
        calls.append(args)
        raise TimeoutError()

    monkeypatch.setattr(api, "_raw", timeout)
    with pytest.raises(GraywolfError):
        api.send_message("N0CALL-7", "Report")
    assert len(calls) == 1


def test_notifications_do_not_forward_inbox(monkeypatch):
    import io

    api = Client("user", "secret")
    monkeypatch.setattr(api, "_login", lambda: None)

    def stream(url, timeout):
        assert url.endswith("/api/messages/events")
        return io.BytesIO(b': connected\n\nevent: created\ndata: {"text":"private"}\n\n')

    monkeypatch.setattr(api.opener, "open", stream)
    assert list(api.message_events()) == [True, False, True]


def test_message_source_restates_offline_and_checks_heartbeat(monkeypatch):
    from oasis.plugins.aprs import traffic

    outputs = []
    source = traffic.Source(lambda topic, data: outputs.append((topic, data)), start=False)
    installed = {"eoc.aprs"}

    class Stream:
        def message_events(self):
            yield True
            installed.clear()
            yield False
            pytest.fail("stream continued after option removal")

    monkeypatch.setattr(traffic.features, "installed_now", lambda: installed)
    monkeypatch.setattr(traffic.broadcast, "client", Stream)
    monkeypatch.setattr(traffic.time, "sleep", lambda _: exit_loop())

    def exit_loop():
        raise StopIteration

    with pytest.raises(StopIteration):
        source._messages()
    source.restate()
    assert outputs == [("aprs.messages", {"online": value}) for value in [True, False, False]]
