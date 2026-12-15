"""Forward GitHub webhooks from a smee.io channel to the local server.

smee.io delivers each webhook as a server-sent event whose data is JSON: the parsed body plus the
request headers (lower-case keys). GitHub signs its compact UTF-8 JSON, so the body is re-encoded the
same way; the local server still checks the signature and rejects anything that does not match.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Iterator

import httpx

FORWARD_HEADERS = ["x-github-event", "x-github-delivery", "x-hub-signature-256"]


def parse_sse(lines: Iterable[str]) -> Iterator[tuple[str, str]]:
    """Yield (event, data) for each server-sent event; the event name defaults to "message"."""
    event, data = "", []
    for line in lines:
        line = line.rstrip("\r")
        if not line:
            if data:
                yield event or "message", "\n".join(data)
            event, data = "", []
        elif line.startswith(":"):
            continue
        else:
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                event = value
            elif field == "data":
                data.append(value)
    if data:
        yield event or "message", "\n".join(data)


def github_body(body: object) -> bytes:
    """The bytes GitHub sent: compact JSON, UTF-8, no ASCII escaping."""
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def _forward(client: httpx.Client, target: str, data: dict) -> bool:
    headers = {k: str(data[k]) for k in FORWARD_HEADERS if k in data}
    headers["content-type"] = "application/json"
    try:
        resp = client.post(target, content=github_body(data["body"]), headers=headers, timeout=30)
    except httpx.HTTPError as e:
        print(f"relay: could not reach {target}: {type(e).__name__}")
        return False
    print(f"relay: {headers.get('x-github-event', '?')} {headers.get('x-github-delivery', '?')} -> "
          f"{resp.status_code}")
    return True


def relay(smee_url: str, target: str, client: httpx.Client | None = None,
          stop: Callable[[], bool] = lambda: False, sleep: Callable[[float], None] = time.sleep) -> int:
    """Forward events until stop() is true; reconnect with backoff (1, 2, 4 … 30 s) when the stream drops."""
    client = client or httpx.Client(timeout=httpx.Timeout(30, read=None))
    forwarded, failures = 0, 0
    while True:
        try:
            with client.stream("GET", smee_url, headers={"Accept": "text/event-stream"}) as resp:
                if resp.status_code != 200:
                    raise httpx.HTTPStatusError(f"smee answered {resp.status_code}", request=resp.request,
                                                response=resp)
                failures = 0
                for event, raw in parse_sse(resp.iter_lines()):
                    if event != "message":
                        continue
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(data, dict) and "body" in data and _forward(client, target, data):
                        forwarded += 1
        except httpx.HTTPError as e:
            failures += 1
            print(f"relay: stream error: {e if isinstance(e, httpx.HTTPStatusError) else type(e).__name__}")
        if stop():
            return forwarded
        sleep(min(30, 2 ** (failures - 1)) if failures else 1)
