"""Provider-neutral shapes for model replies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text; the agent loop parses it so bad JSON can be reported back


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


class QuotaExhausted(Exception):
    """The provider kept refusing (rate limit or daily quota) after all retries."""


class LLMClient(Protocol):
    name: str

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse: ...
