from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


class BashTool:
    name = "bash"
    schema = {
        "type": "function",
        "name": "bash",
        "description": "Run a shell command in the local repository checkout.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Shell command to run.",
                }
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    }

    def __init__(self, cwd: str | None = None, timeout_seconds: int = 30):
        self.cwd = cwd
        self.timeout_seconds = timeout_seconds

    def call(self, args: dict) -> dict:
        command = args["command"]

        try:
            result = subprocess.run(
                ["/bin/bash", "-c", command],
                cwd=self.cwd,
                env=self._subprocess_env(),
                text=True,
                capture_output=True,
                timeout=self.timeout_seconds,
            )
            return {
                "command": command,
                "exit_code": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "timed_out": False,
            }
        except subprocess.TimeoutExpired as error:
            return {
                "command": command,
                "exit_code": None,
                "stdout": error.stdout or "",
                "stderr": error.stderr or "",
                "timed_out": True,
            }

    def _subprocess_env(self) -> dict:
        env = os.environ.copy()
        python_dir = str(Path(sys.executable).parent)
        current_path = env.get("PATH", "")
        path_entries = [entry for entry in current_path.split(os.pathsep) if entry]
        if python_dir not in path_entries:
            env["PATH"] = os.pathsep.join([python_dir, *path_entries])
        return env
