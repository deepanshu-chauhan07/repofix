import pytest
from helpers import make_repo

from repofix.executor import LocalExecutor
from repofix.policy import parse_policy
from repofix.repomap import build_repo_map
from repofix.tools import ToolBox, ToolError, is_protected
from repofix.workspace import Workspace

TEST_PATH = "tests/test_repofix_7.py"
FILES = {
    "shop/__init__.py": "",
    "shop/cart.py": "class Cart:\n    def total(self):\n        return 1\n\n\ndef helper():\n    return 2\n",
    "tests/__init__.py": "",
    "tests/test_cart.py": "from shop.cart import Cart\n\ndef test_total():\n    assert Cart().total() == 1\n",
    "README.md": "Cart service\n",
}


@pytest.fixture
def ws(tmp_path):
    return Workspace.clone(str(make_repo(tmp_path, FILES, git=True)), tmp_path / "runs", 1)


@pytest.fixture
def tb(ws):
    return ToolBox(ws, LocalExecutor(), "reproduce", TEST_PATH)


@pytest.fixture
def tb_fix(ws):
    return ToolBox(ws, LocalExecutor(), "fix", TEST_PATH)


def test_schemas_per_phase(tb, tb_fix):
    names = lambda t: {s["function"]["name"] for s in t.schemas()}
    assert names(tb) == {"read_file", "search", "list_dir", "write_test", "run_tests", "finish"}
    assert names(tb_fix) == {"read_file", "search", "list_dir", "edit_file", "run_tests", "finish"}
    assert all(s["type"] == "function" and "parameters" in s["function"] for s in tb.schemas())


def test_path_guard(tb):
    for bad in ["../x", "/etc/passwd", ".git/config", ".repofix/junit.xml", "shop/../../x"]:
        with pytest.raises(ToolError):
            tb.call("read_file", {"path": bad})


def test_read_file_numbers_lines(tb):
    out = tb.call("read_file", {"path": "shop/cart.py", "start": 2, "end": 3})
    assert out.splitlines()[0] == "2: " + "    def total(self):"
    assert len(out.splitlines()) == 2


def test_read_file_missing(tb):
    with pytest.raises(ToolError):
        tb.call("read_file", {"path": "nope.py"})


def test_read_file_truncates_and_rejects_binary(tb, ws):
    ws.write_file("big.py", "".join(f"x{i} = {i}\n" for i in range(5000)))
    out = tb.call("read_file", {"path": "big.py"})
    assert "truncated" in out and len(out) <= 21_000 and len(out.splitlines()) <= 402
    (ws.root / "blob.bin").write_bytes(b"\x00\xff\xfe")
    assert tb.call("read_file", {"path": "blob.bin"}) == "binary file"


def test_search_and_list_dir(tb):
    hits = tb.call("search", {"query": "def total"})
    assert "shop/cart.py:2:" in hits and "tests/test_cart.py" not in hits
    assert tb.call("search", {"query": "zzz_not_there"}) == "no matches"
    listing = tb.call("list_dir", {})
    assert "shop/" in listing.splitlines() and ".git/" not in listing
    with pytest.raises(ToolError):
        tb.call("search", {"query": ""})


def test_reproduce_write_test_only_to_test_path(tb, ws):
    tb.call("write_test", {"content": "def test_x():\n    assert False\n"})
    assert ws.read_file(TEST_PATH).startswith("def test_x")
    with pytest.raises(ToolError):
        tb.call("edit_file", {"path": "shop/cart.py", "old": "1", "new": "2"})  # not a reproduce tool


def test_fix_phase_cannot_touch_tests(tb_fix, ws):
    for path in ["tests/test_cart.py", TEST_PATH, "shop/test_inline.py", "conftest.py"]:
        with pytest.raises(ToolError):
            tb_fix.call("edit_file", {"path": path, "old": "a", "new": "b"})
    with pytest.raises(ToolError):
        tb_fix.call("write_test", {"content": "x"})


def test_edit_file_requires_unique_match(tb_fix, ws):
    with pytest.raises(ToolError):
        tb_fix.call("edit_file", {"path": "shop/cart.py", "old": "not there", "new": "x"})
    with pytest.raises(ToolError):
        tb_fix.call("edit_file", {"path": "shop/cart.py", "old": "return", "new": "x"})
    tb_fix.call("edit_file", {"path": "shop/cart.py", "old": "return 1", "new": "return 3"})
    assert "return 3" in ws.read_file("shop/cart.py")


def test_edit_file_can_create_new_source_file(tb_fix, ws):
    tb_fix.call("edit_file", {"path": "shop/util.py", "old": "", "new": "Z = 1\n"})
    assert ws.read_file("shop/util.py") == "Z = 1\n"


def test_run_tests_summary(tb_fix, ws):
    out = tb_fix.call("run_tests", {})
    assert "passed: 1" in out and "failed: 0" in out
    ws.write_file("shop/cart.py", "class Cart:\n    def total(self):\n        return 5\n")
    out = tb_fix.call("run_tests", {"targets": ["tests/test_cart.py"]})
    assert "failed: 1" in out and "tests/test_cart.py::test_total" in out
    with pytest.raises(ToolError):
        tb_fix.call("run_tests", {"targets": ["../outside.py"]})


def test_finish_records_payload(tb, tb_fix):
    tb_fix.call("finish", {"summary": "fixed", "root_cause": "off by one"})
    assert tb_fix.finished == {"summary": "fixed", "root_cause": "off by one"}
    tb.call("finish", {"summary": "reproduced"})
    assert tb.finished == {"summary": "reproduced"}


def test_unknown_tool_and_bad_args(tb):
    with pytest.raises(ToolError):
        tb.call("rm_rf", {})
    with pytest.raises(ToolError):
        tb.call("read_file", {"wrong_arg": 1})


def test_repo_map_lists_symbols(ws):
    m = build_repo_map(ws.root)
    assert "shop/cart.py" in m and "class Cart(total)" in m and "def helper" in m


def test_repo_map_truncates(tmp_path):
    files = {f"pkg/m{i}.py": "".join(f"def f{j}(): pass\n" for j in range(30)) for i in range(40)}
    m = build_repo_map(make_repo(tmp_path, files, git=True), max_chars=500)
    assert len(m) <= 600 and "truncated" in m


def test_search_does_not_follow_symlinks_out_of_the_repo(tb, ws, tmp_path):
    # C2
    secret = tmp_path / "host.env"
    secret.write_text("GROQ_API_KEY=sk-secret-123\n")
    (ws.root / "notes.txt").symlink_to(secret)
    assert "sk-secret" not in tb.call("search", {"query": "API_KEY"})


def test_write_test_refuses_symlinked_tests_dir(ws, tmp_path):
    # C2
    outside = tmp_path / "outside"
    outside.mkdir()
    import shutil
    shutil.rmtree(ws.root / "tests")
    (ws.root / "tests").symlink_to(outside)
    tb = ToolBox(ws, LocalExecutor(), "reproduce", TEST_PATH)
    with pytest.raises(ToolError):
        tb.call("write_test", {"content": "x"})
    assert list(outside.iterdir()) == []


def test_fix_phase_cannot_touch_test_config_or_shadow_pytest(tb_fix):
    # I1
    for path in ["pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "sitecustomize.py",
                 "usercustomize.py", "x.pth", "pytest.py", "_pytest/x.py", "pluggy.py", "shop/conftest.py"]:
        with pytest.raises(ToolError):
            tb_fix.call("edit_file", {"path": path, "old": "", "new": "x"})


def test_hidden_dirs_rejected_at_any_depth(tb_fix):
    # I3
    for path in ["sub/.git/hooks/x", "shop/.repofix/x", "a/b/.git/config"]:
        with pytest.raises(ToolError):
            tb_fix.call("edit_file", {"path": path, "old": "", "new": "x"})


def test_odd_arguments_become_tool_errors(tb, tb_fix, ws):
    # I2
    (ws.root / "bin.dat").write_bytes(b"\xff\xfe\x00")
    cases = [
        (tb, "read_file", {"path": "shop/cart.py", "start": "abc"}),
        (tb_fix, "edit_file", {"path": "bin.dat", "old": "a", "new": "b"}),
        (tb_fix, "edit_file", {"path": ".", "old": "a", "new": "b"}),
        (tb_fix, "edit_file", {"path": "shop", "old": "a", "new": "b"}),
        (tb_fix, "run_tests", {"targets": "tests/test_cart.py"}),
    ]
    for box, name, args in cases:
        with pytest.raises(ToolError):
            box.call(name, args)


@pytest.mark.parametrize("rel", [
    ".pytest.toml", ".pytest.ini", "pytest.toml", "sub/.pytest.ini", ".gitattributes", "shop/.gitattributes",
    "forge-1.0.dist-info/entry_points.txt", "lib/forge.egg-info/PKG-INFO", "forge.egg-link",
])
def test_pytest_config_and_plugin_metadata_are_protected(rel):
    # review C1, I1
    assert is_protected(rel)


def test_plain_source_is_not_protected():
    assert not is_protected("shop/cart.py") and not is_protected("docs/info.md")


def test_edit_refused_by_policy(ws):
    tb = ToolBox(ws, LocalExecutor(), "fix", TEST_PATH, parse_policy("allowed_paths: [shop/]"))
    with pytest.raises(ToolError, match="not allowed by the repo's policy: outside allowed_paths"):
        tb.call("edit_file", {"path": "README.md", "old": "Cart", "new": "Basket"})
    with pytest.raises(ToolError, match="blocked_paths"):
        tb.call("edit_file", {"path": ".github/workflows/ci.yml", "old": "", "new": "on: push\n"})
    with pytest.raises(ToolError, match="policy file"):
        tb.call("edit_file", {"path": ".repofix.yml", "old": "", "new": "max_files_changed: 50\n"})
    assert tb.call("edit_file", {"path": "shop/cart.py", "old": "return 1", "new": "return 3"}) == "edited shop/cart.py"


def test_default_policy_blocks_ci_config(tb_fix):
    with pytest.raises(ToolError, match="blocked_paths"):
        tb_fix.call("edit_file", {"path": ".github/workflows/ci.yml", "old": "", "new": "on: push\n"})


def test_policy_cannot_unprotect_tests(ws):
    tb = ToolBox(ws, LocalExecutor(), "fix", TEST_PATH, parse_policy("allowed_paths: [tests/]\nblocked_paths: []"))
    with pytest.raises(ToolError, match="test or test configuration"):
        tb.call("edit_file", {"path": "tests/test_cart.py", "old": "== 1", "new": "== 2"})


def test_run_tests_uses_policy_suite(tmp_path):
    files = {"tests/unit/test_u.py": "def test_u():\n    assert True\n",
             "tests/other/test_o.py": "def test_o():\n    assert False\n"}
    ws = Workspace.clone(str(make_repo(tmp_path, files, git=True)), tmp_path / "runs", 1)
    tb = ToolBox(ws, LocalExecutor(), "fix", TEST_PATH, parse_policy("test_command: pytest tests/unit"))
    assert "passed: 1, failed: 0" in tb.call("run_tests", {})
    ws.write_file(TEST_PATH, "def test_r():\n    assert False\n")  # once written, the frozen test runs too
    assert "passed: 1, failed: 1" in tb.call("run_tests", {})


def test_review_phase_tools_and_ask_human(ws):
    tb = ToolBox(ws, LocalExecutor(), "review", TEST_PATH)
    assert {s["function"]["name"] for s in tb.schemas()} == {
        "read_file", "search", "list_dir", "edit_file", "run_tests", "ask_human", "finish"}
    finish = next(s for s in tb.schemas() if s["function"]["name"] == "finish")
    assert finish["function"]["parameters"]["required"] == ["summary"]
    with pytest.raises(ToolError, match="test or test configuration"):
        tb.call("edit_file", {"path": "tests/test_cart.py", "old": "== 1", "new": "== 2"})
    assert tb.call("ask_human", {"reason": "the review asks to change a test"}) == "handed to a person"
    assert tb.finished == {"ask_human": "the review asks to change a test"}


def test_review_finish_needs_only_summary(ws):
    tb = ToolBox(ws, LocalExecutor(), "review", TEST_PATH)
    assert tb.call("finish", {"summary": "added a comment"}) == "finished"
    assert tb.finished == {"summary": "added a comment"}
