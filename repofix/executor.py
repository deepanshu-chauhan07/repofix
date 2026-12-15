"""Where target-repo code runs: a locked-down Docker container, or the host (tests only)."""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

MAX_OUTPUT_CHARS = 20_000

DOCKERFILE = """FROM python:3.11-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt pytest
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
"""

SANDBOX_FLAGS = [
    "--network", "none",
    "--memory", "1g",
    "--cpus", "2",
    "--pids-limit", "256",
    "--user", "1000:1000",
]


@dataclass
class ExecResult:
    exit_code: int
    output: str
    timed_out: bool = False


class Executor(Protocol):
    def run(self, cmd: list[str], workdir: Path, timeout: int = 300) -> ExecResult: ...


def _tail(text: str) -> str:
    return text[-MAX_OUTPUT_CHARS:]


class LocalExecutor:
    """Runs commands on the host. Only for tests and fake-model demos: no isolation."""

    def run(self, cmd: list[str], workdir: Path, timeout: int = 300) -> ExecResult:
        if cmd and cmd[0] == "python":
            cmd = [sys.executable, *cmd[1:]]
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.Popen(
            cmd, cwd=workdir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            start_new_session=True, env=env,
        )
        try:
            out, _ = proc.communicate(timeout=timeout)
            return ExecResult(proc.returncode, _tail(out or ""))
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, _ = proc.communicate()
            return ExecResult(-9, _tail(out or ""), timed_out=True)


class DockerExecutor:
    """Runs commands in a container with no network, resource limits and a non-root user."""

    def __init__(self, image: str):
        self.image = image

    def run(self, cmd: list[str], workdir: Path, timeout: int = 300) -> ExecResult:
        name = f"repofix-{uuid.uuid4().hex[:12]}"
        docker_cmd = [
            "docker", "run", "--rm", "--name", name, *SANDBOX_FLAGS,
            "-v", f"{Path(workdir).resolve()}:/work", "-w", "/work", self.image, *cmd,
        ]
        proc = subprocess.Popen(docker_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            out, _ = proc.communicate(timeout=timeout)
            return ExecResult(proc.returncode, _tail(out or ""))
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            out, _ = proc.communicate()
            return ExecResult(-9, _tail(out or ""), timed_out=True)


def build_image(repo: Path) -> str:
    """Build (or reuse) the sandbox image for a repo. The only step that uses the network."""
    req = Path(repo) / "requirements.txt"
    content = req.read_text() if req.exists() else ""
    tag = "repofix-sbx-" + hashlib.sha256(content.encode()).hexdigest()[:12]
    if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode == 0:
        return tag
    with tempfile.TemporaryDirectory() as ctx:
        Path(ctx, "Dockerfile").write_text(DOCKERFILE)
        Path(ctx, "requirements.txt").write_text(content)
        proc = subprocess.run(["docker", "build", "-q", "-t", tag, ctx], capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"sandbox image build failed:\n{_tail(proc.stdout + proc.stderr)}")
    return tag
