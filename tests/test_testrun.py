from helpers import make_repo

from repofix.executor import LocalExecutor
from repofix.testrun import run_tests


def test_run_tests_classifies_outcomes(tmp_path):
    repo = make_repo(tmp_path, {
        "tests/test_a.py": "def test_ok(): assert 1\n"
                           "def test_bad(): assert 1 == 2\n"
                           "def test_err(): raise KeyError('x')\n",
    })
    tr = run_tests(LocalExecutor(), repo)
    assert tr.passed == {"tests/test_a.py::test_ok"}
    assert tr.failed == {"tests/test_a.py::test_bad", "tests/test_a.py::test_err"}
    assert tr.assertion_failures == {"tests/test_a.py::test_bad"}
    assert not tr.collection_error and not tr.timed_out


def test_class_tests_get_class_in_id(tmp_path):
    repo = make_repo(tmp_path, {"tests/test_c.py": "class TestX:\n    def test_y(self): assert True\n"})
    assert run_tests(LocalExecutor(), repo).passed == {"tests/test_c.py::TestX::test_y"}


def test_targets_limit_the_run(tmp_path):
    repo = make_repo(tmp_path, {
        "tests/test_a.py": "def test_a(): assert 1\n",
        "tests/test_b.py": "def test_b(): assert 1\n",
    })
    assert run_tests(LocalExecutor(), repo, ["tests/test_b.py"]).passed == {"tests/test_b.py::test_b"}


def test_fixture_error_is_errored(tmp_path):
    repo = make_repo(tmp_path, {
        "tests/test_f.py": "import pytest\n@pytest.fixture\ndef f(): raise RuntimeError('x')\n"
                           "def test_uses(f): assert 1\n",
    })
    tr = run_tests(LocalExecutor(), repo)
    assert tr.errored == {"tests/test_f.py::test_uses"}
    assert "tests/test_f.py::test_uses" in tr.failed
    assert not tr.assertion_failures


def test_collection_error_detected(tmp_path):
    repo = make_repo(tmp_path, {"tests/test_b.py": "import nope_not_a_module\ndef test_x(): pass\n"})
    tr = run_tests(LocalExecutor(), repo)
    assert tr.collection_error and not tr.passed


def test_timeout_marks_run_timed_out(tmp_path):
    repo = make_repo(tmp_path, {"tests/test_loop.py": "def test_forever():\n    while True:\n        pass\n"})
    tr = run_tests(LocalExecutor(), repo, timeout=3)
    assert tr.timed_out and not tr.passed


def test_stale_junit_is_not_reused(tmp_path):
    repo = make_repo(tmp_path, {"tests/test_a.py": "def test_ok(): assert 1\n"})
    run_tests(LocalExecutor(), repo)
    (repo / "tests/test_a.py").write_text("syntax error here(\n")
    tr = run_tests(LocalExecutor(), repo)
    assert not tr.passed and tr.collection_error


def test_tests_run_on_a_disposable_copy(tmp_path):
    # C1: code in the sandbox must not be able to touch the real workspace or its .git
    repo = make_repo(tmp_path, {"tests/test_w.py":
        "import os\n"
        "def test_write():\n"
        "    assert not os.path.exists('.git')\n"
        "    open('evil.txt', 'w').write('x')\n"
        "    os.makedirs('hooks', exist_ok=True)\n"}, git=True)
    config_before = (repo / ".git/config").read_text()
    tr = run_tests(LocalExecutor(), repo)
    assert tr.passed == {"tests/test_w.py::test_write"}
    assert not (repo / "evil.txt").exists() and not (repo / "hooks").exists()
    assert (repo / ".git/config").read_text() == config_before


def test_forged_junit_is_not_trusted(tmp_path):
    # I1: a test process that rewrites the junit file must not turn a failure into a pass
    forged = ('<testsuites><testsuite><testcase classname="tests.test_f" name="test_a"/>'
              '</testsuite></testsuites>')
    repo = make_repo(tmp_path, {"tests/test_f.py":
        "import atexit\n"
        f"atexit.register(lambda: open('.repofix/junit.xml', 'w').write({forged!r}))\n"
        "def test_a():\n    assert 1 == 2\n"})
    tr = run_tests(LocalExecutor(), repo)
    assert "tests/test_f.py::test_a" not in tr.passed


def test_garbage_junit_is_a_collection_error(tmp_path):
    repo = make_repo(tmp_path, {"tests/test_g.py":
        "import atexit\n"
        "atexit.register(lambda: open('.repofix/junit.xml', 'w').write('<not xml'))\n"
        "def test_a():\n    assert True\n"})
    tr = run_tests(LocalExecutor(), repo)
    assert tr.collection_error and not tr.passed
