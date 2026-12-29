from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path


DEFAULT_MAX_OUTPUT_CHARS = 100_000
DEFAULT_TIMEOUT_SECONDS = 300


class BashTool:
    name = "bash"

    @property
    def schema(self) -> dict:
        limit = self.max_output_chars
        return {
            "type": "function",
            "name": "bash",
            "description": (
                "General local shell in the repository checkout (cwd). Use for "
                "repo inspection, builds/tests, and OS actions the user asks for "
                "(for example opening apps with `open -a` on macOS or "
                "`xdg-open`/`google-chrome` on Linux). "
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
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
        debug: bool = False,
        debug_stream=None,
        read_only: bool = False,
        session_path: str | None = None,
    ):
        self.cwd = cwd
        self.session_path = session_path
        self.read_only = read_only
        self.timeout_seconds = timeout_seconds
        self.max_output_chars = max_output_chars
        self.debug = debug
        self.debug_stream = debug_stream if debug_stream is not None else sys.stderr
        # Optional live-output / cancel hooks for callers that need streaming.
        self.on_output = None
        self.interrupt_event = None

    def call(self, args: dict) -> dict:
        command = args["command"]
        refusal = _session_deletion_reason(command, self.cwd, self.session_path)
        if refusal is not None:
            return self._result(command, 1, "", refusal, timed_out=False)
        if self.read_only and _looks_mutating(command):
            return {
                "command": command,
                "exit_code": 1,
                "stdout": "",
                "stderr": "Read-only sub-agent blocked a potentially mutating shell command.",
                "timed_out": False,
                "truncated": False,
            }

        if self.on_output is not None or self.interrupt_event is not None:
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
        interrupted = False
        deadline = time.monotonic() + self.timeout_seconds
        try:
            while process.poll() is None:
                if self.interrupt_event is not None and self.interrupt_event.is_set():
                    interrupted = True
                    self._stop_process(process)
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    self._stop_process(process)
                    break
                try:
                    process.wait(timeout=min(0.05, remaining))
                except subprocess.TimeoutExpired:
                    pass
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
        result = self._result(
            command,
            None if timed_out or interrupted else process.returncode,
            "".join(stdout_parts),
            "".join(stderr_parts),
            timed_out=timed_out,
        )
        if interrupted:
            result["interrupted"] = True
        return result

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
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            process.terminate()
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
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
        # Keep Clu importable when bash cwd is a different checkout (eval host generate).
        clu_src = str(Path(__file__).resolve().parents[2])
        pythonpath = [entry for entry in env.get("PYTHONPATH", "").split(os.pathsep) if entry]
        if clu_src not in pythonpath:
            env["PYTHONPATH"] = os.pathsep.join([clu_src, *pythonpath])
        return env


def _session_deletion_reason(command: str, cwd: str | None, session_path: str | None) -> str | None:
    """Refuse shell that would remove the live session directory or file."""
    for segment in _shell_segments(command):
        if _segment_deletes_protected(segment, cwd, session_path):
            return (
                "Refused: this command would delete the agent session "
                "(.clu, ~/.clu, or the open session file). Do not retry it."
            )
    return None


def _shell_segments(command: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    quote = None
    index = 0
    while index < len(command):
        char = command[index]
        if quote is not None:
            buf.append(char)
            if char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            buf.append(char)
            index += 1
            continue
        if command.startswith("&&", index) or command.startswith("||", index):
            parts.append("".join(buf))
            buf = []
            index += 2
            continue
        if char in {";", "\n"}:
            parts.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


def _segment_deletes_protected(segment: str, cwd: str | None, session_path: str | None) -> bool:
    if re.search(r"shutil\.rmtree\s*\(|os\.(?:remove|unlink|rmdir)\s*\(", segment):
        return _text_mentions_protected(segment, cwd, session_path)
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()
    if not tokens:
        return False
    if tokens[0] == "sudo":
        tokens = tokens[1:]
    if not tokens:
        return False
    verb = tokens[0]
    if verb not in {"rm", "rmdir", "unlink", "mv", "find"}:
        return False
    if verb == "find" and "-delete" not in tokens:
        return False
    args = []
    flags_done = False
    for token in tokens[1:]:
        if verb != "find" and not flags_done and token == "--":
            flags_done = True
            continue
        if verb != "find" and not flags_done and token.startswith("-"):
            continue
        args.append(token)
    return any(_is_protected_path(arg, cwd, session_path) for arg in args)


def _text_mentions_protected(segment: str, cwd: str | None, session_path: str | None) -> bool:
    if re.search(r"(?:^|[\s'\"=(])(?:\./)?\.clu(?:/|[\s'\"),]|$)", segment):
        return True
    if "~/.clu" in segment:
        return True
    home_clu = str(Path.home() / ".clu")
    if home_clu in segment:
        return True
    if cwd and str(Path(cwd) / ".clu") in segment:
        return True
    return bool(session_path) and str(session_path) in segment


def _is_protected_path(arg: str, cwd: str | None, session_path: str | None) -> bool:
    text = arg.rstrip("/")
    if text in {".clu", "./.clu", "~/.clu"} or text.startswith((".clu/", "./.clu/", "~/.clu/")):
        return True
    expanded = os.path.expanduser(arg)
    if cwd and not os.path.isabs(expanded):
        candidate = Path(cwd) / expanded
    else:
        candidate = Path(expanded)
    protected = [Path.home() / ".clu"]
    if cwd:
        protected.append(Path(cwd) / ".clu")
    if session_path:
        session = Path(session_path).expanduser()
        protected.append(session)
        if session.parent.name in {".clu", "sessions"}:
            protected.append(session.parent)
    try:
        candidate_key = candidate.resolve()
    except OSError:
        candidate_key = candidate.absolute()
    for item in protected:
        try:
            item_key = item.resolve()
        except OSError:
            item_key = item.absolute()
        if candidate_key == item_key or _is_under(candidate_key, item_key):
            return True
    return False


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _looks_mutating(command: str) -> bool:
    """Conservative guard for common write operations (not a security sandbox)."""
    import re

    patterns = (
        r"(?:^|[;&|\s])(?:touch|mkdir|rmdir|rm|mv|cp|install|tee|truncate|dd|chmod|chown|apply_patch|sed\s+-i)(?:\s|$)",
        r"(?:^|[;&|\s])(?:git\s+(?:checkout|reset|clean|apply|commit|add|switch|restore))\b",
        r">\s*[^&|]",
        r"(?s)\bpython(?:3)?\s+(?:-c\b|-\s*<<).*?(?:open\(|\.write(?:_text|_bytes)?\()",
        r"\b(?:cat|printf|echo)\b.*>\s*",
    )
    return any(re.search(pattern, command) for pattern in patterns)
