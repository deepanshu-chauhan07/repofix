"""Decide whether an issue is a bug RepoFix should work on."""

from __future__ import annotations

import json
import re
from typing import Literal

from repofix.llm.types import LLMClient
from repofix.models import Issue
from repofix.prompts import TRIAGE_SYSTEM, triage_user

Label = Literal["bug", "feature", "question", "unclear"]
LABELS = {"bug", "feature", "question", "unclear"}


def _label(content: str | None) -> Label:
    if not content:
        return "unclear"
    candidates = [content.strip(), *re.findall(r"\{[^{}]*\}", content)]
    for text in candidates:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("label") in LABELS:
            return data["label"]
    return "unclear"


def classify_issue(llm: LLMClient, issue: Issue) -> tuple[Label, int]:
    resp = llm.complete([
        {"role": "system", "content": TRIAGE_SYSTEM},
        {"role": "user", "content": triage_user(issue)},
    ])
    return _label(resp.content), resp.usage.total
