from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Iterable


_TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class ToolRegistry:
    """Mutable, thread-safe tool catalog used directly by the live agent.

    Installed tools are discovered from ``<directory>/<tool-name>/tool.json``.
    Each manifest has a native function schema and a command to execute. The
    command receives the tool arguments as one JSON object on stdin and must
    write one JSON result to stdout. Updating files takes effect on the next
    schema lookup (no agent restart required).
    """

    def __init__(self, tools: Iterable | None = None, *, directory: str | Path | None = None,
                 cwd: str | Path | None = None, timeout_seconds: int = 60,
                 max_output_bytes: int = 1_000_000):
        self._tools: dict[str, object] = {}
        self._lock = threading.RLock()
        self.around_call = None
        self.directory = Path(directory).expanduser() if directory else None
        self.cwd = str(Path(cwd).resolve()) if cwd else None
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes
        self._loaded_files: dict[Path, str] = {}
        self._installed_names: set[str] = set()
        self._load_errors: dict[str, str] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool, *, replace: bool = False) -> None:
        name = getattr(tool, "name", None)
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
            raise ValueError("tool name must be 1-64 letters, digits, '_' or '-'")
        if not callable(getattr(tool, "call", None)):
            raise TypeError(f"tool {name!r} must implement call(args)")
        with self._lock:
            if name in self._tools and not replace:
                raise ValueError(f"tool already registered: {name}")
            self._tools[name] = tool

    def unregister(self, name: str) -> bool:
        with self._lock:
            return self._tools.pop(name, None) is not None

    def get(self, name: str):
        self.refresh()
        with self._lock:
            return self._tools.get(name)

    def install_runtime(self, tool, *, replace: bool = True) -> None:
        """Publish a runtime wrapper/decorator for an existing registered tool."""
        name = getattr(tool, "name", None)
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
            raise ValueError("tool name must be 1-64 letters, digits, '_' or '-'")
        if not callable(getattr(tool, "call", None)):
            raise TypeError(f"tool {name!r} must implement call(args)")
        with self._lock:
            if name not in self._tools and not replace:
                raise ValueError(f"tool is not registered: {name}")
            self._tools[name] = tool

    def call(self, name: str, args: dict) -> dict:
        tool = self.get(name)
        if tool is None:
            raise ValueError(f"Unknown tool: {name}")
        if self.around_call is not None:
            return self.around_call(name, args, lambda: tool.call(args))
        return tool.call(args)

    def names(self) -> list[str]:
        self.refresh()
        with self._lock:
            return sorted(self._tools)

    def schemas(self) -> list[dict]:
        self.refresh()
        with self._lock:
            return [tool.schema for tool in self._tools.values() if hasattr(tool, "schema")]

    def refresh(self) -> list[str]:
        """Load new or changed manifests and remove deleted installed tools."""
        if self.directory is None:
            return []
        self.directory.mkdir(parents=True, exist_ok=True)
        discovered: dict[str, tuple[Path, str, ProcessTool]] = {}
        seen_paths: set[Path] = set()
        for manifest_path in self.directory.glob("*/tool.json"):
            seen_paths.add(manifest_path)
            try:
                content = manifest_path.read_bytes()
                signature = hashlib.sha256(content).hexdigest()
                data = json.loads(content.decode("utf-8"))
                spec = _parse_manifest(manifest_path.parent, data, self.cwd,
                                       self.timeout_seconds, self.max_output_bytes)
                discovered[spec.name] = (manifest_path, signature, spec)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
                # Invalid tool packages are ignored; surfaced in load_errors for
                # diagnostics instead of making every agent turn fail.
                self._load_errors[str(manifest_path)] = str(error)
        changed: list[str] = []
        with self._lock:
            for name, (path, signature, spec) in discovered.items():
                if name in self._tools and name not in self._installed_names:
                    self._load_errors[str(path)] = f"tool name conflicts with registered built-in: {name}"
                    continue
                if self._loaded_files.get(path) == signature:
                    continue
                self._tools[name] = spec
                self._loaded_files[path] = signature
                self._installed_names.add(name)
                self._load_errors.pop(str(path), None)
                changed.append(name)
            # Keep the last known-good tool active if a package is temporarily
            # malformed during an edit; it can be replaced once valid again.
            active_paths = {path for path, _, _ in discovered.values()} | {
                path for path in self._loaded_files if path in seen_paths
            }
            for error_path in list(self._load_errors):
                if Path(error_path) not in seen_paths:
                    self._load_errors.pop(error_path, None)
            for path in list(self._loaded_files):
                if path not in active_paths:
                    name = path.parent.name
                    self._loaded_files.pop(path, None)
                    self._installed_names.discard(name)
                    self._tools.pop(name, None)
                    changed.append(name)
        return changed

    @property
    def load_errors(self) -> dict[str, str]:
        return dict(self._load_errors)


class ProcessTool:
    """Manifest-defined tool executed out of process, one invocation per call."""

    def __init__(self, name: str, schema: dict, command: list[str], package_dir: Path,
                 cwd: str | None, timeout_seconds: int, max_output_bytes: int):
        self.name = name
        self.schema = schema
        self.command = command
        self.package_dir = package_dir
        self.cwd = cwd
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes

    def call(self, args: dict) -> dict:
        try:
            result = subprocess.run(
                self.command,
                input=json.dumps(args),
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                cwd=self.cwd or str(self.package_dir),
                env=_tool_environment(),
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            return {"status": "error", "error": "tool timed out",
                    "timeout_seconds": self.timeout_seconds,
                    "stdout": _bounded(error.stdout, self.max_output_bytes),
                    "stderr": _bounded(error.stderr, self.max_output_bytes)}
        except OSError as error:
            return {"status": "error", "error": f"could not start tool: {error}"}

        stdout = _bounded(result.stdout, self.max_output_bytes)
        stderr = _bounded(result.stderr, self.max_output_bytes)
        if result.returncode != 0:
            return {"status": "error", "exit_code": result.returncode,
                    "stdout": stdout, "stderr": stderr}
        try:
            output = json.loads(stdout)
        except json.JSONDecodeError:
            return {"status": "error", "error": "tool stdout must contain one JSON value",
                    "stdout": stdout, "stderr": stderr}
        if isinstance(output, dict):
            if stderr:
                output.setdefault("stderr", stderr)
            return output
        return {"result": output, **({"stderr": stderr} if stderr else {})}


def _parse_manifest(package_dir: Path, data: dict, cwd: str | None,
                    timeout_seconds: int, max_output_bytes: int) -> ProcessTool:
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")
    name = data.get("name")
    if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
        raise ValueError("manifest name must be 1-64 letters, digits, '_' or '-'")
    if package_dir.name != name:
        raise ValueError("tool directory name must match manifest name")
    schema = data.get("schema")
    if not isinstance(schema, dict) or schema.get("type") != "function":
        raise ValueError("manifest schema must be a function schema")
    if schema.get("name") != name:
        raise ValueError("schema function name must match manifest name")
    params = schema.get("parameters")
    if not isinstance(params, dict) or params.get("type") != "object":
        raise ValueError("schema parameters must be an object schema")
    command = data.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        raise ValueError("command must be a non-empty array of strings")
    package_root = package_dir.resolve()
    resolved_command = []
    for index, item in enumerate(command):
        if index == 0 and not Path(item).is_absolute() and ("/" in item or "\\" in item):
            executable = (package_dir / item).resolve()
            if not executable.is_relative_to(package_root) or not executable.is_file():
                raise ValueError("relative tool executable must be an existing file inside its package")
            resolved_command.append(str(executable))
        elif index > 0 and not item.startswith("-") and not Path(item).is_absolute():
            candidate = (package_dir / item).resolve()
            if candidate.is_relative_to(package_root) and candidate.is_file():
                resolved_command.append(str(candidate))
            else:
                resolved_command.append(item)
        else:
            resolved_command.append(item)
    description = schema.get("description", "")
    if not isinstance(description, str) or len(description) > 2000:
        raise ValueError("schema description must be at most 2000 characters")
    return ProcessTool(name, schema, resolved_command, package_dir, cwd,
                       timeout_seconds, max_output_bytes)


def _tool_environment() -> dict[str, str]:
    # Keep execution usable without forwarding API credentials into plugin code.
    safe = {"PATH": os.environ.get("PATH", ""), "LANG": os.environ.get("LANG", "C.UTF-8"),
            "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8")}
    for key in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"):
        if key in os.environ:
            safe[key] = os.environ[key]
    if os.name == "nt" and "SYSTEMROOT" in os.environ:
        safe["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return safe


def _bounded(value, limit: int) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if len(value.encode("utf-8", errors="replace")) <= limit:
        return value
    # Avoid slicing beyond the byte budget by shrinking character by character.
    result = value[:limit]
    while len(result.encode("utf-8", errors="replace")) > limit:
        result = result[:-1]
    return result + "...[truncated]"
