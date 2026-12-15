import hashlib
import hmac
import json

import httpx

from repofix.relay import github_body, parse_sse, relay
from repofix.webhooks import verify_signature

SECRET = "whsec_test"
RAW = b'{"action":"labeled","issue":{"title":"Prices over \xe2\x82\xb9 1,000","url":"https://api.github.com/x/y"}}'
SIG = "sha256=" + hmac.new(SECRET.encode(), RAW, hashlib.sha256).hexdigest()


def _smee_data():
    return {"body": json.loads(RAW), "x-github-event": "issues", "x-github-delivery": "d-42",
            "x-hub-signature-256": SIG, "content-type": "application/json", "timestamp": 1}


def test_parse_sse_events():
    lines = ["event: ready", "data: {}", "", ": keep-alive", "", "data: line one", "data: line two", "",
             "event: ping", "data: x", ""]
    assert list(parse_sse(lines)) == [("ready", "{}"), ("message", "line one\nline two"), ("ping", "x")]


def test_relay_body_matches_github_bytes():
    body = github_body(_smee_data()["body"])
    assert body == RAW
    assert verify_signature(SECRET, body, SIG)


def test_relay_forwards_headers():
    stream = "event: ready\ndata: {}\n\n" + f"data: {json.dumps(_smee_data())}\n\n" + "event: ping\ndata: {}\n\n"
    received = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "smee.io":
            return httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})
        received.append(request)
        return httpx.Response(202, json={"status": "queued"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    count = relay("https://smee.io/abc", "http://127.0.0.1:8000/webhook", client=client, stop=lambda: True,
                  sleep=lambda s: None)
    assert count == 1 and len(received) == 1
    req = received[0]
    assert req.content == RAW
    assert req.headers["x-github-event"] == "issues" and req.headers["x-github-delivery"] == "d-42"
    assert req.headers["x-hub-signature-256"] == SIG and req.headers["content-type"] == "application/json"


def test_relay_reconnects_after_error():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, text="event: ready\ndata: {}\n\n")

    stops = iter([False, True])
    waits = []
    relay("https://smee.io/abc", "http://127.0.0.1:8000/webhook",
          client=httpx.Client(transport=httpx.MockTransport(handler)), stop=lambda: next(stops), sleep=waits.append)
    assert calls["n"] == 2 and waits == [1]


def test_relay_backs_off_on_http_error_status():
    # review I2: a 404/5xx from smee is a failure, not an empty stream to reconnect to at once
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, text="unavailable")

    stops = iter([False, False, True])
    waits = []
    relay("https://smee.io/abc", "http://127.0.0.1:8000/webhook",
          client=httpx.Client(transport=httpx.MockTransport(handler)), stop=lambda: next(stops), sleep=waits.append)
    assert calls["n"] == 3 and waits == [1, 2]


def test_relay_pauses_after_stream_ends_normally():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="event: ready\ndata: {}\n\n")

    stops = iter([False, True])
    waits = []
    relay("https://smee.io/abc", "http://127.0.0.1:8000/webhook",
          client=httpx.Client(transport=httpx.MockTransport(handler)), stop=lambda: next(stops), sleep=waits.append)
    assert waits == [1]
