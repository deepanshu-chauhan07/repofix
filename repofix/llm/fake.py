"""A scripted model: replays pre-written replies in order. Used by tests and offline demos."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from repofix.llm.types import LLMResponse, ToolCall, Usage


class ScriptExhausted(Exception):
    pass


class FakeLLM:
    def __init__(self, script: list[LLMResponse], name: str = "fake"):
        self.name = name
        self._script = list(script)
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        self.calls.append(copy.deepcopy(messages))
        if not self._script:
            raise ScriptExhausted("the fake model's script has no more replies")
        return self._script.pop(0)

    @classmethod
    def from_json(cls, path: Path, name: str = "fake") -> FakeLLM:
        entries = json.loads(Path(path).read_text())
        script = []
        for i, entry in enumerate(entries):
            calls = []
            for j, tc in enumerate(entry.get("tool_calls") or []):
                args = tc.get("arguments", {})
                raw = args if isinstance(args, str) else json.dumps(args)
                calls.append(ToolCall(tc.get("id") or f"call_{i}_{j}", tc["name"], raw))
            usage = entry.get("usage") or {}
            script.append(LLMResponse(entry.get("content"), calls, Usage(**usage)))
        return cls(script, name=name)
