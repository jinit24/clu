"""Optional MCP client tools, configured as isolated stdio server processes.

Set ``CLU_MCP_CONFIG`` to a JSON file with this shape::

    {"servers": {"filesystem": {"command": "npx", "args": ["-y", "..."],
      "env": {"EXAMPLE": "value"}, "timeout_seconds": 30}}}

Only explicitly configured servers are started. Server tools are exposed as
``mcp_<server>_<tool>`` and are called via the official MCP Python SDK.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path


_PREFIX = re.compile(r"[^a-zA-Z0-9_-]+")


class MCPTool:
    def __init__(self, *, server: str, name: str, description: str, parameters: dict,
                 command: str, args: list[str], env: dict[str, str], cwd: str | None,
                 timeout_seconds: int):
        self.server = server
        self.remote_name = name
        self.name = f"mcp_{server}_{name}"
        if len(self.name) > 64:
            raise ValueError(f"MCP tool name exceeds 64 characters: {self.name}")
        self.description = description
        self.parameters = parameters
        self.command = command
        self.args = args
        self.env = env
        self.cwd = cwd
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()

    @property
    def schema(self) -> dict:
        return {"type": "function", "name": self.name,
                "description": f"MCP server {self.server}: {self.description}"[:2000],
                "parameters": self.parameters}

    def call(self, arguments: dict) -> dict:
        # MCP stdio owns one subprocess per connection. Serialize calls to
        # this server tool; do not leak child processes across model turns.
        try:
            import anyio
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            return {"status": "error", "error": "MCP support requires the optional 'mcp' package; install clu[mcp]"}

        async def invoke():
            params = StdioServerParameters(
                command=self.command, args=self.args,
                env={**os.environ, **self.env}, cwd=self.cwd,
            )
            with anyio.fail_after(self.timeout_seconds):
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool(self.remote_name, arguments)
                        parts = []
                        for item in getattr(result, "content", []) or []:
                            text = getattr(item, "text", None)
                            if isinstance(text, str):
                                parts.append(text[:100_000])
                            else:
                                parts.append(str(item)[:100_000])
                        payload = {"status": "error" if getattr(result, "isError", False) else "ok",
                                   "server": self.server, "tool": self.remote_name,
                                   "content": "\n".join(parts)[:100_000]}
                        structured = getattr(result, "structuredContent", None)
                        if structured is not None:
                            payload["structured_content"] = structured
                        return payload
        try:
            with self._lock:
                return anyio.run(invoke)
        except TimeoutError:
            return {"status": "error", "error": f"MCP call timed out after {self.timeout_seconds}s",
                    "server": self.server, "tool": self.remote_name}
        except Exception as exc:
            return {"status": "error", "error": f"MCP call failed: {type(exc).__name__}: {exc}",
                    "server": self.server, "tool": self.remote_name}


def load_mcp_tools(config_path: str | Path | None) -> list[MCPTool]:
    """Discover tools from configured MCP servers; fail closed on bad config."""
    if config_path is None:
        return []
    path = Path(config_path).expanduser()
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read MCP config {path}: {exc}") from exc
    if not isinstance(config, dict) or not isinstance(config.get("servers"), dict):
        raise ValueError("MCP config must be an object with a 'servers' object")
    if not config["servers"]:
        return []
    # Validate all static configuration before importing optional dependencies
    # or attempting to launch any configured child process.
    for server, spec in config["servers"].items():
        if not isinstance(server, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", server):
            raise ValueError(f"invalid MCP server name: {server!r}")
        if not isinstance(spec, dict):
            raise ValueError(f"MCP server {server!r} config must be an object")
        if not isinstance(spec.get("command"), str) or not spec["command"].strip():
            raise ValueError(f"MCP server {server!r} requires a command")
        if not isinstance(spec.get("args", []), list) or not all(isinstance(x, str) for x in spec.get("args", [])):
            raise ValueError(f"MCP server {server!r} args must be an array of strings")
        if not isinstance(spec.get("env", {}), dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in spec.get("env", {}).items()):
            raise ValueError(f"MCP server {server!r} env must contain string keys and values")
        if spec.get("cwd") is not None and not isinstance(spec["cwd"], str):
            raise ValueError(f"MCP server {server!r} cwd must be a string")
        timeout = spec.get("timeout_seconds", 30)
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 300:
            raise ValueError(f"MCP server {server!r} timeout_seconds must be from 1 to 300")
    try:
        import anyio
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise RuntimeError("MCP servers are configured but the optional 'mcp' package is missing; install clu[mcp]") from exc

    found: list[MCPTool] = []
    names: set[str] = set()
    for server, spec in config["servers"].items():
        if not isinstance(server, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", server):
            raise ValueError(f"invalid MCP server name: {server!r}")
        if not isinstance(spec, dict):
            raise ValueError(f"MCP server {server!r} config must be an object")
        command, args = spec.get("command"), spec.get("args", [])
        env = spec.get("env", {})
        cwd = spec.get("cwd")
        timeout = spec.get("timeout_seconds", 30)
        if not isinstance(command, str) or not command.strip():
            raise ValueError(f"MCP server {server!r} requires a command")
        if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
            raise ValueError(f"MCP server {server!r} args must be an array of strings")
        if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
            raise ValueError(f"MCP server {server!r} env must contain string keys and values")
        if cwd is not None and not isinstance(cwd, str):
            raise ValueError(f"MCP server {server!r} cwd must be a string")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 300:
            raise ValueError(f"MCP server {server!r} timeout_seconds must be from 1 to 300")
        params = StdioServerParameters(command=command, args=args, env={**os.environ, **env}, cwd=cwd)

        async def discover():
            with anyio.fail_after(timeout):
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        return await session.list_tools()
        try:
            listed = anyio.run(discover)
        except Exception as exc:
            raise RuntimeError(f"could not discover tools from MCP server {server!r}: {exc}") from exc
        for remote in listed.tools:
            name = getattr(remote, "name", None)
            schema = getattr(remote, "inputSchema", None)
            if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", name):
                raise ValueError(f"MCP server {server!r} returned an invalid tool name")
            if not isinstance(schema, dict) or schema.get("type") != "object":
                raise ValueError(f"MCP tool {server}/{name} must have an object input schema")
            tool = MCPTool(server=server, name=name,
                           description=getattr(remote, "description", "") or "",
                           parameters=schema, command=command, args=args, env=env,
                           cwd=cwd, timeout_seconds=timeout)
            if tool.name in names:
                raise ValueError(f"duplicate MCP tool name: {tool.name}")
            names.add(tool.name)
            found.append(tool)
    return found
