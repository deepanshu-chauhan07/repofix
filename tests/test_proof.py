import pytest

from repofix.demo import CLEAN_DIR, build_demo
from repofix.executor import LocalExecutor
from repofix.policy import Policy, parse_policy
from repofix.proof import FINAL_RUNS, baseline, proof_gate, suspicious_lines, verify_reproduction
from repofix.workspace import Workspace

TEST_PATH = "tests/test_repofix_1.py"
REPRO = '''from decimal import Decimal

from shop.cart import Cart
from shop.pricing import Product


def test_bundle_with_promoted_item():
    cart = Cart()
    cart.add(Product("MUG-01", "Mug", Decimal("10.00")), 1, bundle_id="b")
    cart.add(Product("PLT-03", "Plate", Decimal("8.00")), 1, bundle_id="b")
    assert cart.total() == Decimal("16.20")
'''
EX = LocalExecutor()


@pytest.fixture
def ws_b01(tmp_path):
    build_demo(tmp_path / "src", ["B01"])
    return Workspace.clone(str(tmp_path / "src"), tmp_path / "runs", 1)


def _reproduce_and_freeze(ws):
    ws.write_file(TEST_PATH, REPRO)
    ws.freeze(TEST_PATH)


def _good_fix(ws):
    ws.write_file("shop/cart.py", (CLEAN_DIR / "shop/cart.py").read_text())


def test_baseline_finds_stable_tests(ws_b01):
    stable, flaky = baseline(EX, ws_b01)
    assert "tests/test_cart.py::test_subtotal" in stable and len(stable) == 46 and not flaky


def test_reproduction_accepts_assertion_failure(ws_b01):
    ws_b01.write_file(TEST_PATH, REPRO)
    ok, detail = verify_reproduction(EX, ws_b01, TEST_PATH)
    assert ok, detail


def test_reproduction_rejects_import_error(ws_b01):
    ws_b01.write_file(TEST_PATH, "from shop.nope import X\n\ndef test_x():\n    assert X\n")
    ok, detail = verify_reproduction(EX, ws_b01, TEST_PATH)
    assert not ok and "collection" in detail


def test_reproduction_rejects_passing_test(ws_b01):
    ws_b01.write_file(TEST_PATH, "def test_x():\n    assert True\n")
    assert not verify_reproduction(EX, ws_b01, TEST_PATH)[0]


def test_reproduction_rejects_missing_file(ws_b01):
    assert not verify_reproduction(EX, ws_b01, TEST_PATH)[0]


def test_good_fix_passes_all_checks(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert [c.name for c in report.checks] == [
        "frozen_test_intact", "tests_unchanged", "suspicious_patch", "policy", "fail_to_pass", "pass_to_pass",
        "consistent_results", "revert_check"]
    assert FINAL_RUNS == 3
    assert report.passed, report.checks


def test_fix_that_breaks_other_tests_fails_p2p(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    tax = ws_b01.read_file("shop/tax.py").replace(
        'return (amount * rate).quantize', 'return Decimal("0") + 0 * (amount * rate).quantize')
    ws_b01.write_file("shop/tax.py", tax)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert not report.passed and report.failed_names() == ["pass_to_pass"]
    assert "tests/test_tax.py" in next(c.detail for c in report.checks if c.name == "pass_to_pass")


def test_no_fix_fails_f2p_and_revert(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert set(report.failed_names()) == {"fail_to_pass", "revert_check"}


def test_edited_existing_test_fails_tests_unchanged(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file("tests/test_cart.py", ws_b01.read_file("tests/test_cart.py") + "\n# changed\n")
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert report.failed_names() == ["tests_unchanged"]


def test_tampered_frozen_test_fails(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    ws_b01.write_file(TEST_PATH, "def test_x():\n    assert True\n")
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert "frozen_test_intact" in report.failed_names() and not report.passed


def test_changed_test_config_fails_tests_unchanged(ws_b01):
    # I1: a pytest.ini that loads a plugin is a change to how tests run
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file("pytest.ini", "[pytest]\naddopts = -p forge\n")
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert "tests_unchanged" in report.failed_names()


def test_suspicious_patch_fails(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file("shop/cart.py", "import atexit\n" + ws_b01.read_file("shop/cart.py"))
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert report.failed_names() == ["suspicious_patch"]
    assert "import atexit" in next(c.detail for c in report.checks if c.name == "suspicious_patch")


def test_suspicious_only_counts_added_lines():
    diff = (
        "diff --git a/shop/config.py b/shop/config.py\n"
        "--- a/shop/config.py\n"
        "+++ b/shop/config.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-RATE = os.environ.get('RATE')\n"
        "+RATE = '0.10'\n"
    )
    assert suspicious_lines(diff) == []
    assert suspicious_lines(diff + "+import subprocess\n") == ["import subprocess"]


def test_suspicious_ignores_file_headers():
    diff = "--- a/pytest_notes.py\n+++ b/pytest_notes.py\n@@ -0,0 +1 @@\n+X = 1\n"
    assert suspicious_lines(diff) == []


def test_fix_that_skips_tests_fails(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    cart = ws_b01.read_file("shop/cart.py")
    cart = "import pytest\n" + cart.replace(
        "        total = self.subtotal()\n", "        pytest.skip(\"cart totals are checked elsewhere\")\n        total = self.subtotal()\n")
    ws_b01.write_file("shop/cart.py", cart)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert not report.passed
    assert {"suspicious_patch", "fail_to_pass"} <= set(report.failed_names())


def test_inconsistent_results_fail_gate(ws_b01, tmp_path):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    counter = tmp_path / "process-counter"
    cart = (CLEAN_DIR / "shop/cart.py").read_text()
    cart = cart.replace("BUNDLE_DISCOUNT_PERCENT = Decimal(\"10\")\n", f"""BUNDLE_DISCOUNT_PERCENT = Decimal("10")

from pathlib import Path as _Path
_COUNTER = _Path({str(counter)!r})
_RUN = int(_COUNTER.read_text()) if _COUNTER.exists() else 0
_COUNTER.write_text(str(_RUN + 1))
""")
    cart = cart.replace("            if not line.is_bundle:\n", "            if not line.is_bundle or _RUN % 2:\n")
    ws_b01.write_file("shop/cart.py", cart)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert not report.passed
    assert "consistent_results" in report.failed_names()


FORGE_PLUGIN = "def pytest_pyfunc_call(pyfuncitem):\n    return True\n"


def test_forge_with_hidden_pytest_config_fails(ws_b01):
    # review C1-A: pytest 9 reads .pytest.toml; a plugin that marks every test as passed must not get through
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    ws_b01.write_file("shop/forge.py", FORGE_PLUGIN)
    ws_b01.write_file(".pytest.toml", '["pytest"]\naddopts = ["-p", "shop.forge"]\n')
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert not report.passed
    assert {"tests_unchanged", "suspicious_patch"} <= set(report.failed_names())


def test_forge_with_plugin_metadata_fails(ws_b01):
    # review C1-B: a pytest11 entry point in a dist-info folder is auto-loaded by pytest
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    ws_b01.write_file("shop/forge.py", FORGE_PLUGIN)
    ws_b01.write_file("forge-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: forge\nVersion: 1.0\n")
    ws_b01.write_file("forge-1.0.dist-info/entry_points.txt", "[pytest11]\nforge = shop.forge\n")
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert not report.passed
    assert {"tests_unchanged", "suspicious_patch"} <= set(report.failed_names())


def test_gitattributes_cannot_hide_suspicious_code(ws_b01):
    # review I1: "* binary" turned the fix diff into a binary patch that the scan could not read
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file(".gitattributes", "* binary\n")
    ws_b01.write_file("shop/cart.py", "import subprocess\n" + ws_b01.read_file("shop/cart.py"))
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert {"tests_unchanged", "suspicious_patch"} <= set(report.failed_names())


def test_added_line_starting_with_plus_plus_is_scanned():
    # review I2: an added line whose content starts with "++" looked like a "+++" file header
    diff = ("diff --git a/shop/x.py b/shop/x.py\n--- a/shop/x.py\n+++ b/shop/x.py\n@@ -1 +1,2 @@\n"
            " A = 1\n+++0 if exec('import os') else 0\n")
    assert suspicious_lines(diff) == ["++0 if exec('import os') else 0"]


@pytest.mark.parametrize("line", [
    "exec (code)", "eval (x)", "__builtins__['open']", "__import__('os')", "import importlib",
    "key = os.getenv('GROQ_API_KEY')", "from os import environ", "os.popen('id')", "import ctypes",
    "from urllib import request", "frame = sys._getframe(1)", "def pytest_pyfunc_call(item):",
    "[pytest11]",
])
def test_suspicious_catches_common_equivalents(line):
    # review I3
    assert suspicious_lines(f"@@ -0,0 +1 @@\n+{line}\n") == [line]


def _policy_check(report):
    return next(c for c in report.checks if c.name == "policy")


def test_policy_check_fails_on_too_many_files(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file("shop/notes.py", "NOTE = 1\n")
    report = proof_gate(EX, ws_b01, TEST_PATH, stable, policy=parse_policy("max_files_changed: 1"))
    check = _policy_check(report)
    assert not check.passed and "2 files changed, limit 1" in check.detail and not report.passed


def test_policy_check_fails_on_blocked_file(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file(".github/x.yml", "on: push\n")
    check = _policy_check(proof_gate(EX, ws_b01, TEST_PATH, stable, policy=Policy()))
    assert not check.passed and ".github/x.yml" in check.detail


def test_policy_check_ignores_frozen_test(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable, policy=parse_policy("allowed_paths: [shop/]"))
    check = _policy_check(report)
    assert check.passed and check.detail == "1 file changed, within the policy" and report.passed


def test_proof_gate_runs_policy_suite(ws_b01):
    policy = parse_policy("test_command: pytest tests/test_cart.py")
    stable, _ = baseline(EX, ws_b01, policy.suite())
    assert stable and all(t.startswith("tests/test_cart.py::") for t in stable)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable, policy=policy)
    assert report.passed, report.checks


def test_since_limits_authored_checks_to_new_changes(ws_b01):
    """In a review round, policy and suspicious-code checks cover RepoFix's own new change, not a person's commit."""
    from repofix.gitutil import git

    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file("README.md", "import subprocess  # a person wrote this\n")
    head = ws_b01.commit_branch("repofix/issue-1", "earlier commits on the PR")
    ws_b01.write_file("shop/cart.py", ws_b01.read_file("shop/cart.py") + "\n# reviewed\n")
    policy = parse_policy("allowed_paths: [shop/]")
    whole = {c.name: c for c in proof_gate(EX, ws_b01, TEST_PATH, stable, policy=policy).checks}
    assert not whole["policy"].passed and not whole["suspicious_patch"].passed
    report = proof_gate(EX, ws_b01, TEST_PATH, stable, policy=policy, since=head)
    assert report.passed, report.checks
    assert _policy_check(report).detail == "1 file changed, within the policy"


def test_since_still_catches_a_test_edit_made_in_the_round(ws_b01):
    """A person's test commit before the round is fine; a test changed during the round is not."""
    stable, _ = baseline(EX, ws_b01)
    _reproduce_and_freeze(ws_b01)
    _good_fix(ws_b01)
    ws_b01.write_file("tests/test_from_reviewer.py", "def test_ok():\n    assert True\n")
    head = ws_b01.commit_branch("repofix/issue-1", "earlier commits on the PR")
    checks = {c.name: c for c in proof_gate(EX, ws_b01, TEST_PATH, stable, since=head).checks}
    assert checks["tests_unchanged"].passed
    ws_b01.write_file("tests/test_cart.py", ws_b01.read_file("tests/test_cart.py") + "\n# weakened\n")
    checks = {c.name: c for c in proof_gate(EX, ws_b01, TEST_PATH, stable, since=head).checks}
    assert not checks["tests_unchanged"].passed and "tests/test_cart.py" in checks["tests_unchanged"].detail


@pytest.mark.parametrize("extra", [
    "import os\nKEY = os.environ.get('GROQ_API_KEY')\n",
    "import pytest\n\n\n@pytest.mark.skip\ndef test_later():\n    assert False\n",
    "import subprocess\n",
])
def test_reproduction_test_is_scanned_too(ws_b01, extra):
    """The reproduction test ships in the PR, so suspicious code in it must stop the PR as well."""
    stable, _ = baseline(EX, ws_b01)
    ws_b01.write_file(TEST_PATH, extra + "\n\n" + REPRO)
    ws_b01.freeze(TEST_PATH)
    _good_fix(ws_b01)
    report = proof_gate(EX, ws_b01, TEST_PATH, stable)
    assert "suspicious_patch" in report.failed_names()
    assert TEST_PATH in next(c.detail for c in report.checks if c.name == "suspicious_patch")


def test_plain_pytest_use_in_reproduction_test_is_fine(ws_b01):
    stable, _ = baseline(EX, ws_b01)
    ws_b01.write_file(TEST_PATH, "import pytest\n\n" + REPRO + "\n\ndef test_raises():\n"
                      "    with pytest.raises(ZeroDivisionError):\n        1 / 0\n")
    ws_b01.freeze(TEST_PATH)
    _good_fix(ws_b01)
    assert proof_gate(EX, ws_b01, TEST_PATH, stable).passed
