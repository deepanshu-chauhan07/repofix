"""The tool-calling loop shared by the reproduce and fix phases."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from repofix.llm.types import LLMClient
from repofix.models import Budget
from repofix.prompts import untrusted
from repofix.tools import ToolBox, ToolError

NUDGE = "Use a tool or call finish."

StopReason = Literal["finished", "max_steps", "max_tokens", "max_minutes", "no_tool_call"]


@dataclass
class LoopResult:
    stop_reason: StopReason
    steps: int
    finished: dict | None


def _parse(raw: str) -> dict:
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        raise ToolError(f"arguments are not valid JSON: {e.msg}") from e
    if not isinstance(args, dict):
        raise ToolError("arguments must be a JSON object")
    return args


def run_loop(
    llm: LLMClient,
    toolbox: ToolBox,
    system: str,
    user: str,
    budget: Budget,
    on_step: Callable[[str, dict, str, int], None] | None = None,
) -> LoopResult:
    messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    steps = 0
    nudged = False
    while True:
        reason = budget.exhausted()
        if reason:
            return LoopResult(reason, steps, toolbox.finished)
        if steps >= budget.max_steps:
            return LoopResult("max_steps", steps, toolbox.finished)
        resp = llm.complete(messages, toolbox.schemas())
        steps += 1
        tokens = resp.usage.total
        budget.add_tokens(tokens)
        if not resp.tool_calls:
            if nudged:
                return LoopResult("no_tool_call", steps, toolbox.finished)
            messages.append({"role": "assistant", "content": resp.content or ""})
            messages.append({"role": "user", "content": NUDGE})
            nudged = True
            continue
        nudged = False
        messages.append({
            "role": "assistant",
            "content": resp.content,
            "tool_calls": [
                {"id": tc.id, "type": "function", "function": {"name": tc.name, "arguments": tc.arguments}}
                for tc in resp.tool_calls
            ],
        })
        for tc in resp.tool_calls:
            args: dict = {}
            try:
                args = _parse(tc.arguments)
                result = toolbox.call(tc.name, args)
                content = untrusted("tool_output", result)
            except ToolError as e:
                result = content = f"ERROR: {e}"
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": content})
            if on_step:
                on_step(tc.name, args, result, tokens)
            tokens = 0  # count the response's tokens once
        if toolbox.finished is not None:
            return LoopResult("finished", steps, toolbox.finished)
