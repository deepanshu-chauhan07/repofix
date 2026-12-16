import json
from types import SimpleNamespace

import litellm
import pytest

from repofix.llm.config import load_models, make_client
from repofix.llm.fake import FakeLLM, ScriptExhausted
from repofix.llm.real import LiteLLMClient, QuotaExhausted
from repofix.llm.types import LLMResponse, ToolCall, Usage


def _fake_litellm_response(content, tool_calls=()):
    calls = [
        SimpleNamespace(id=tid, function=SimpleNamespace(name=name, arguments=args))
        for tid, name, args in tool_calls
    ]
    msg = SimpleNamespace(content=content, tool_calls=calls or None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg)],
        usage=SimpleNamespace(prompt_tokens=7, completion_tokens=3),
    )


def test_fake_llm_replays_in_order_and_records_calls():
    llm = FakeLLM([LLMResponse("a", [], Usage(1, 1)), LLMResponse("b", [], Usage())])
    assert llm.complete([{"role": "user", "content": "x"}]).content == "a"
    assert llm.complete([]).content == "b"
    assert len(llm.calls) == 2
    assert llm.calls[0] == [{"role": "user", "content": "x"}]
    with pytest.raises(ScriptExhausted):
        llm.complete([])


def test_fake_llm_from_json(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps([
        {"content": None, "tool_calls": [{"name": "read_file", "arguments": {"path": "a.py"}}]},
        {"content": "{\"label\": \"bug\"}"},
    ]))
    llm = FakeLLM.from_json(path)
    first = llm.complete([])
    assert first.tool_calls[0].name == "read_file"
    assert json.loads(first.tool_calls[0].arguments) == {"path": "a.py"}
    assert first.tool_calls[0].id
    assert llm.complete([]).content == '{"label": "bug"}'


def test_fake_llm_keeps_raw_string_arguments(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps([{"tool_calls": [{"name": "x", "arguments": "{not json"}]}]))
    assert FakeLLM.from_json(path).complete([]).tool_calls[0].arguments == "{not json"


def test_real_client_normalizes_tool_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(
        litellm, "completion",
        lambda **kw: _fake_litellm_response(None, [("c1", "read_file", '{"path": "a.py"}')]),
    )
    r = LiteLLMClient("m", "groq/x", tmp_path / "c.sqlite").complete([{"role": "user", "content": "q"}])
    assert r.tool_calls == [ToolCall("c1", "read_file", '{"path": "a.py"}')]
    assert r.usage == Usage(7, 3)


def test_cache_hit_skips_second_call(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(litellm, "completion", lambda **kw: calls.append(kw) or _fake_litellm_response("hi"))
    c = LiteLLMClient("m", "groq/x", tmp_path / "c.sqlite")
    assert c.complete([{"role": "user", "content": "q"}]).content == "hi"
    assert c.complete([{"role": "user", "content": "q"}]).content == "hi"
    assert len(calls) == 1
    assert calls[0]["temperature"] == 0


def test_different_messages_miss_cache(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(litellm, "completion", lambda **kw: calls.append(kw) or _fake_litellm_response("hi"))
    c = LiteLLMClient("m", "groq/x", tmp_path / "c.sqlite")
    c.complete([{"role": "user", "content": "q1"}])
    c.complete([{"role": "user", "content": "q2"}])
    assert len(calls) == 2


def test_rate_limit_retries_then_raises_quota(tmp_path, monkeypatch):
    attempts = []

    def boom(**kw):
        attempts.append(1)
        raise litellm.RateLimitError("limit", llm_provider="groq", model="x")

    monkeypatch.setattr(litellm, "completion", boom)
    c = LiteLLMClient("m", "groq/x", tmp_path / "c.sqlite", max_retries=2, wait_seconds=0)
    with pytest.raises(QuotaExhausted):
        c.complete([{"role": "user", "content": "q"}])
    assert len(attempts) == 2


def test_make_client_unknown_model_raises():
    with pytest.raises(KeyError):
        make_client("nope")


def test_make_client_fake_needs_script(tmp_path):
    with pytest.raises(ValueError):
        make_client("fake")
    path = tmp_path / "s.json"
    path.write_text("[]")
    assert isinstance(make_client("fake", script=path), FakeLLM)


def test_models_yaml_has_no_paid_provider():
    models = load_models()
    assert {"fake", "ollama-llama3.1-8b", "groq-gpt-oss-120b", "groq-gpt-oss-20b"} <= set(models)
    assert all(not v.startswith(("openai/", "anthropic/", "gemini/")) for v in models.values())


TOOLS = [
    {"type": "function", "function": {"name": "write_test", "parameters": {}}},
    {"type": "function", "function": {"name": "run_tests", "parameters": {}}},
]


def _complete_text(tmp_path, monkeypatch, content, tools=TOOLS):
    monkeypatch.setattr(litellm, "completion", lambda **kw: _fake_litellm_response(content))
    return LiteLLMClient("m", "ollama_chat/x", tmp_path / "c.sqlite").complete(
        [{"role": "user", "content": "q"}], tools
    )


def test_tool_call_written_as_text_becomes_a_tool_call(tmp_path, monkeypatch):
    # Some local models (qwen2.5-coder through Ollama) put the call in the reply text.
    r = _complete_text(tmp_path, monkeypatch, '{"name": "run_tests", "arguments": {"targets": ["tests/t.py"]}}')
    assert [(tc.name, json.loads(tc.arguments)) for tc in r.tool_calls] == [
        ("run_tests", {"targets": ["tests/t.py"]})
    ]
    assert r.tool_calls[0].id


def test_text_tool_call_inside_a_code_fence_or_tags(tmp_path, monkeypatch):
    fenced = '```json\n{"name": "write_test", "arguments": {"content": "x"}}\n```'
    assert _complete_text(tmp_path, monkeypatch, fenced).tool_calls[0].name == "write_test"
    tagged = '<tool_call>\n{"name": "run_tests", "arguments": {}}\n</tool_call>'
    assert _complete_text(tmp_path / "b", monkeypatch, tagged).tool_calls[0].name == "run_tests"


def test_text_naming_an_unoffered_tool_stays_text(tmp_path, monkeypatch):
    r = _complete_text(tmp_path, monkeypatch, '{"name": "delete_repo", "arguments": {}}')
    assert r.tool_calls == []
    assert "delete_repo" in r.content


def test_text_json_without_tools_offered_stays_text(tmp_path, monkeypatch):
    # Triage asks for JSON with no tools; its reply must not be turned into a call.
    r = _complete_text(tmp_path, monkeypatch, '{"name": "run_tests", "arguments": {}}', tools=None)
    assert r.tool_calls == []


def test_prose_with_json_stays_text(tmp_path, monkeypatch):
    r = _complete_text(tmp_path, monkeypatch, 'I will call {"name": "run_tests", "arguments": {}} next.')
    assert r.tool_calls == []


def test_cached_text_reply_is_also_read_as_a_tool_call(tmp_path, monkeypatch):
    content = '{"name": "run_tests", "arguments": {}}'
    c = LiteLLMClient("m", "ollama_chat/x", tmp_path / "c.sqlite")
    c.cache.put(c._key([{"role": "user", "content": "q"}], TOOLS), LLMResponse(content, [], Usage(1, 1)))
    monkeypatch.setattr(litellm, "completion", lambda **kw: pytest.fail("cache should be used"))
    assert c.complete([{"role": "user", "content": "q"}], TOOLS).tool_calls[0].name == "run_tests"
