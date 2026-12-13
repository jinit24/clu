from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path


DEFAULT_MAX_OUTPUT_CHARS = 100_000


class BashTool:
    name = "bash"

    @property
    def schema(self) -> dict:
        limit = self.max_output_chars
        return {
            "type": "function",
            "name": "bash",
            "description": (
                "Run a shell command in the local repository checkout. "
                f"stdout and stderr are each kept up to {limit} characters; "
                "the rest is discarded."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": (
                            "Shell command to run. "
                            f"Keep output under {limit} characters. "
                            "Name the files you need. "
                            "Do not list or print a whole tree."
                        ),
                    }
                },
                "required": ["command"],
                "additionalProperties": False,
            },
        }

    def __init__(
        self,
        cwd: str | None = None,
        timeout_seconds: int = 60,
        max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
        debug: bool = False,
        debug_stream=None,
        read_only: bool = False,
    ):
        self.cwd = cwd
        self.read_only = read_only
        self.timeout_seconds = timeout_seconds
        self.max_output_chars = max_output_chars
        self.debug = debug
        self.debug_stream = debug_stream if debug_stream is not None else sys.stderr
        # Set by the terminal display so command output is printed while it runs.
        self.on_output = None

    def call(self, args: dict) -> dict:
        command = args["command"]
        if self.read_only and _looks_mutating(command):
            return {
                "command": command,
                "exit_code": 1,
                "stdout": "",
                "stderr": "Read-only sub-agent blocked a potentially mutating shell command.",
                "timed_out": False,
                "truncated": False,
            }

        if self.on_output is not None:
            return self._call_streaming(command)

        try:
            result = subprocess.run(
                ["/bin/bash", "-c", command],
                cwd=self.cwd,
                env=self._subprocess_env(),
                text=True,
                errors="replace",
                capture_output=True,
                timeout=self.timeout_seconds,
            )
            self._trace(
                command,
                result.stdout,
                result.stderr,
                timed_out=False,
                why="text mode finished, so subprocess already decoded stdout and stderr",
            )
            return self._result(
                command,
                result.returncode,
                result.stdout,
                result.stderr,
                timed_out=False,
            )
        except subprocess.TimeoutExpired as error:
            self._trace(
                command,
                error.stdout,
                error.stderr,
                timed_out=True,
                why="TimeoutExpired keeps partial output as bytes; it is not decoded",
            )
            return self._result(
                command,
                None,
                error.stdout,
                error.stderr,
                timed_out=True,
            )

    def _call_streaming(self, command: str) -> dict:
        """Run a command and report each output line before the process exits."""
        process = subprocess.Popen(
            ["/bin/bash", "-c", command],
            cwd=self.cwd,
            env=self._subprocess_env(),
            text=True,
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        threads = [
            threading.Thread(target=self._read_pipe, args=(process.stdout, stdout_parts, "stdout")),
            threading.Thread(target=self._read_pipe, args=(process.stderr, stderr_parts, "stderr")),
        ]
        for thread in threads:
            thread.start()
        timed_out = False
        try:
            try:
                process.wait(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._stop_process(process)
        finally:
            if process.poll() is None:
                self._stop_process(process)
            for thread in threads:
                thread.join()
        self._trace(
            command,
            "".join(stdout_parts),
            "".join(stderr_parts),
            timed_out=timed_out,
            why="streaming reader decoded stdout and stderr as text",
        )
        return self._result(
            command,
            None if timed_out else process.returncode,
            "".join(stdout_parts),
            "".join(stderr_parts),
            timed_out=timed_out,
        )

    def _read_pipe(self, pipe, parts: list[str], stream_name: str) -> None:
        try:
            for line in iter(pipe.readline, ""):
                parts.append(line)
                if self.on_output is not None:
                    self.on_output(stream_name, line)
        finally:
            pipe.close()

    def _stop_process(self, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            process.kill()
        process.wait()

    def _result(self, command: str, exit_code, stdout, stderr, timed_out: bool) -> dict:
        bounded_stdout, stdout_truncated = self._bound(stdout)
        bounded_stderr, stderr_truncated = self._bound(stderr)
        return {
            "command": command,
            "exit_code": exit_code,
            "stdout": bounded_stdout,
            "stderr": bounded_stderr,
            "timed_out": timed_out,
            "truncated": stdout_truncated or stderr_truncated,
        }

    def _bound(self, value) -> tuple[str, bool]:
        text = self._as_text(value)
        if len(text) <= self.max_output_chars:
            return text, False
        omitted = len(text) - self.max_output_chars
        return (
            text[: self.max_output_chars]
            + (
                f"\n...[truncated at {self.max_output_chars} chars, omitted {omitted} chars. "
                "Narrow the command to the specific files you need.]\n"
            ),
            True,
        )

    def _trace(self, command: str, stdout, stderr, timed_out: bool, why: str) -> None:
        if not self.debug:
            return
        returned_stdout, stdout_truncated = self._bound(stdout)
        returned_stderr, stderr_truncated = self._bound(stderr)
        self.debug_stream.write(
            "\n".join(
                [
                    f"bash command: {command}",
                    f"bash subprocess stdout: {type(stdout).__name__}  stderr: {type(stderr).__name__}",
                    f"bash returned stdout: {type(returned_stdout).__name__} ({len(returned_stdout)} chars)"
                    f"  stderr: {type(returned_stderr).__name__} ({len(returned_stderr)} chars)",
                    f"bash truncated: {stdout_truncated or stderr_truncated}",
                    f"bash timed_out: {timed_out}",
                    f"bash why: {why}",
                    "",
                ]
            )
        )
        self.debug_stream.flush()

    def _as_text(self, value) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        return value

    def _subprocess_env(self) -> dict:
        env = os.environ.copy()
        python_dir = str(Path(sys.executable).parent)
        current_path = env.get("PATH", "")
        path_entries = [entry for entry in current_path.split(os.pathsep) if entry]
        if python_dir not in path_entries:
            env["PATH"] = os.pathsep.join([python_dir, *path_entries])
        return env


def _looks_mutating(command: str) -> bool:
    """Conservative guard for common write operations (not a security sandbox)."""
    import re

    patterns = (
        r"(?:^|[;&|\s])(?:touch|mkdir|rmdir|rm|mv|cp|install|tee|truncate|dd|chmod|chown|sed\s+-i)(?:\s|$)",
        r"(?:^|[;&|\s])(?:git\s+(?:checkout|reset|clean|apply|commit|add|switch|restore))\b",
        r">\s*[^&|]",
        r"\bpython(?:3)?\s+-c\b.*(?:open\(|write\()",
        r"\b(?:cat|printf|echo)\b.*>\s*",
    )
    return any(re.search(pattern, command) for pattern in patterns)
