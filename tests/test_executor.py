import pytest
from helpers import make_repo

from repofix.executor import DockerExecutor, LocalExecutor, build_image


def test_local_executor_runs_in_workdir(tmp_path):
    r = LocalExecutor().run(["python", "-c", "import os; print(os.getcwd())"], tmp_path)
    assert r.exit_code == 0 and r.output.strip() == str(tmp_path) and not r.timed_out


def test_local_executor_timeout(tmp_path):
    r = LocalExecutor().run(["python", "-c", "import time; time.sleep(30)"], tmp_path, timeout=1)
    assert r.timed_out and r.exit_code != 0


@pytest.mark.docker
def test_docker_has_no_network_and_is_not_root(tmp_path):
    repo = make_repo(tmp_path, {"requirements.txt": ""})
    ex = DockerExecutor(build_image(repo))
    r = ex.run(
        ["python", "-c",
         "import os, socket; print(os.getuid(), flush=True); socket.create_connection(('1.1.1.1', 53), 2)"],
        repo,
    )
    assert r.exit_code != 0
    assert r.output.startswith("1000")


@pytest.mark.docker
def test_docker_sees_workdir_and_times_out(tmp_path):
    repo = make_repo(tmp_path, {"requirements.txt": "", "hello.txt": "hi"})
    ex = DockerExecutor(build_image(repo))
    assert ex.run(["cat", "hello.txt"], repo).output.strip() == "hi"
    assert ex.run(["sleep", "30"], repo, timeout=2).timed_out
