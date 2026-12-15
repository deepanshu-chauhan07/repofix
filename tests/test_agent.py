import json

import pytest
from helpers import make_repo

from repofix.agent import run_loop
from repofix.executor import LocalExecutor
from repofix.llm.fake import FakeLLM
from repofix.llm.types import LLMResponse, ToolCall, Usage
from repofix.models import Budget
from repofix.tools import ToolBox
from repofix.workspace import Workspace


def call(name, args, raw=None, cid="c"):
    return LLMResponse(None, [ToolCall(cid, name, raw if raw is not None else json.dumps(args))], Usage(10, 5))


FINISH = call("finish", {"summary": "done", "root_cause": "x"})


@pytest.fixture
def tb(tmp_path):
    ws = Workspace.clone(str(make_repo(tmp_path, {"a.py": "VALUE = 41\n"}, git=True)), tmp_path / "runs", 1)
    return ToolBox(ws, LocalExecutor(), "fix", "tests/test_repofix_1.py")


def test_tool_result_is_fed_back_and_finish_stops(tb):
    llm = FakeLLM([call("read_file", {"path": "a.py"}), FINISH])
    res = run_loop(llm, tb, "sys", "fix it", Budget())
    assert res.stop_reason == "finished" and res.steps == 2
    assert res.finished == {"summary": "done", "root_cause": "x"}
    second = llm.calls[1]
    assert second[0] == {"role": "system", "content": "sys"}
    assert second[2]["role"] == "assistant" and second[2]["tool_calls"][0]["function"]["name"] == "read_file"
    assert second[3]["role"] == "tool" and second[3]["tool_call_id"] == "c" and "VALUE = 41" in second[3]["content"]


def test_malformed_args_and_unknown_tool_are_reported_to_model(tb):
    llm = FakeLLM([call("read_file", None, raw="{not json"), call("rm_rf", {}), call("read_file", [], raw="[1]"),
                   FINISH])
    res = run_loop(llm, tb, "sys", "go", Budget())
    assert res.stop_reason == "finished"
    tool_msgs = [m for m in llm.calls[3] if m["role"] == "tool"]
    assert len(tool_msgs) == 3 and all(m["content"].startswith("ERROR:") for m in tool_msgs)


def test_max_steps(tb):
    llm = FakeLLM([call("list_dir", {})] * 3)
    res = run_loop(llm, tb, "sys", "go", Budget(max_steps=2))
    assert res.stop_reason == "max_steps" and res.steps == 2


def test_token_budget(tb):
    big = LLMResponse(None, [ToolCall("c", "list_dir", "{}")], Usage(prompt_tokens=200_000))
    llm = FakeLLM([big, FINISH])
    budget = Budget()
    res = run_loop(llm, tb, "sys", "go", budget)
    assert res.stop_reason == "max_tokens" and budget.tokens_used == 200_000


def test_no_tool_call_gets_one_nudge_then_stops(tb):
    llm = FakeLLM([LLMResponse("thinking", [], Usage()), LLMResponse("still thinking", [], Usage())])
    res = run_loop(llm, tb, "sys", "go", Budget())
    assert res.stop_reason == "no_tool_call" and res.steps == 2
    assert llm.calls[1][-1] == {"role": "user", "content": "Use a tool or call finish."}


def test_nudge_then_recovery(tb):
    llm = FakeLLM([LLMResponse("hmm", [], Usage()), FINISH])
    assert run_loop(llm, tb, "sys", "go", Budget()).stop_reason == "finished"


def test_on_step_called_per_tool(tb):
    seen = []
    two = LLMResponse(None, [ToolCall("a", "list_dir", "{}"), ToolCall("b", "read_file", '{"path": "a.py"}')],
                      Usage(7, 3))
    run_loop(FakeLLM([two, FINISH]), tb, "sys", "go", Budget(), on_step=lambda *a: seen.append(a))
    assert [s[0] for s in seen] == ["list_dir", "read_file", "finish"]
    assert seen[0][3] == 10 and seen[1][3] == 0  # response tokens counted once


def test_tool_results_are_wrapped_as_untrusted(tb):
    # I4: file contents and test output reach the model only as untrusted data
    llm = FakeLLM([call("read_file", {"path": "a.py"}), FINISH])
    run_loop(llm, tb, "sys", "go", Budget())
    tool_msg = llm.calls[1][3]
    assert tool_msg["content"].startswith("<untrusted_tool_output>") and "VALUE = 41" in tool_msg["content"]
