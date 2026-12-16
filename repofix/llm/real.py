"""Real models through LiteLLM, with a response cache and rate-limit retries."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from dataclasses import asdict
from pathlib import Path

from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential, wait_none

from repofix.llm.types import LLMResponse, QuotaExhausted, ToolCall, Usage  # noqa: F401 (re-export)

# Use LiteLLM's bundled model price map instead of downloading it on import.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
import litellm  # noqa: E402

litellm.suppress_debug_info = True  # no "Give Feedback / Get Help" banner on every provider error


class ResponseCache:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def get(self, key: str) -> LLMResponse | None:
        row = self._db.execute("SELECT value FROM responses WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        data = json.loads(row[0])
        return LLMResponse(
            data["content"], [ToolCall(**tc) for tc in data["tool_calls"]], Usage(**data["usage"])
        )

    def put(self, key: str, response: LLMResponse) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO responses (key, value) VALUES (?, ?)", (key, json.dumps(asdict(response)))
        )
        self._db.commit()


class LiteLLMClient:
    def __init__(
        self,
        model_id: str,
        litellm_model: str,
        cache_path: Path,
        max_retries: int = 5,
        wait_seconds: float = 4,
    ):
        self.name = model_id
        self.litellm_model = litellm_model
        self.cache = ResponseCache(cache_path)
        self.max_retries = max_retries
        self.wait_seconds = wait_seconds

    def _key(self, messages: list[dict], tools: list[dict] | None) -> str:
        blob = json.dumps([self.litellm_model, messages, tools], sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        key = self._key(messages, tools)
        cached = self.cache.get(key)
        if cached is not None:
            return _text_tool_calls(cached, tools)
        retrying = Retrying(
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential(multiplier=self.wait_seconds, max=60) if self.wait_seconds else wait_none(),
            retry=retry_if_exception_type((litellm.RateLimitError, litellm.APIConnectionError)),
            reraise=True,
        )
        kwargs = {"model": self.litellm_model, "messages": messages, "temperature": 0}
        if tools:
            kwargs["tools"] = tools
        for attempt in range(1, self.max_retries + 1):
            try:
                raw = retrying(litellm.completion, **kwargs)
                break
            except (litellm.RateLimitError, litellm.APIConnectionError) as e:
                raise QuotaExhausted(f"{self.name}: {type(e).__name__}") from e
            except litellm.BadRequestError as e:
                # The provider rejected the model's own tool call: broken JSON, or a tool it was not offered (Groq).
                # Asking again unchanged tends to repeat it, so tell the model why and sample once more.
                if not _malformed_tool_call(e) or attempt == self.max_retries:
                    raise
                kwargs["messages"] = [*messages, _rejection_note(e, tools)]
                kwargs["temperature"] = RESAMPLE_TEMPERATURE
        response = _normalize(raw)
        self.cache.put(key, response)
        return _text_tool_calls(response, tools)


RESAMPLE_TEMPERATURE = 0.3
_MALFORMED_TOOL_CALL = ("failed to parse tool call arguments", "tool call validation failed", "tool_use_failed")


def _malformed_tool_call(error: Exception) -> bool:
    text = str(error).lower()
    return any(marker in text for marker in _MALFORMED_TOOL_CALL)


def _rejection_note(error: Exception, tools: list[dict] | None) -> dict:
    reason = str(error).split("Exception - ")[-1].strip()[:400]
    names = ", ".join(t.get("function", {}).get("name", "?") for t in tools or [])
    return {
        "role": "user",
        "content": f"Your last reply was rejected by the API: {reason}\n"
        f"Reply again. Call only one of these tools: {names}, with arguments as valid JSON.",
    }


def _normalize(raw) -> LLMResponse:
    msg = raw.choices[0].message
    calls = [
        ToolCall(tc.id, tc.function.name, tc.function.arguments or "{}") for tc in (msg.tool_calls or [])
    ]
    usage = getattr(raw, "usage", None)
    return LLMResponse(
        msg.content,
        calls,
        Usage(getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0),
    )


_WRAPPER = re.compile(r"^(?:```(?:json)?|<tool_call>)\s*(.*?)\s*(?:```|</tool_call>)$", re.DOTALL)


def _text_tool_calls(response: LLMResponse, tools: list[dict] | None) -> LLMResponse:
    """Read a tool call that a model wrote as JSON text instead of a structured call.

    qwen2.5-coder through Ollama does this. Only a reply that is nothing but the call
    (optionally in a code fence or <tool_call> tags), naming a tool that was offered,
    is accepted; anything else stays text.
    """
    if response.tool_calls or not tools or not response.content:
        return response
    offered = {t.get("function", {}).get("name") for t in tools}
    text = response.content.strip()
    match = _WRAPPER.match(text)
    if match:
        text = match.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return response
    items = data if isinstance(data, list) else [data]
    calls = []
    for i, item in enumerate(items):
        if not isinstance(item, dict) or item.get("name") not in offered:
            return response
        args = item.get("arguments", item.get("parameters", {}))
        if not isinstance(args, (dict, str)):
            return response
        raw = args if isinstance(args, str) else json.dumps(args)
        calls.append(ToolCall(f"text_call_{i}", item["name"], raw))
    if not calls:
        return response
    return LLMResponse(None, calls, response.usage)
