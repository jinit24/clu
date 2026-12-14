# MCP integrations

Clu can connect to explicitly configured [Model Context Protocol](https://modelcontextprotocol.io/) servers over **stdio**. MCP is optional: install it with `pip install -e '.[mcp]'` (or install `mcp` in the runtime environment). Servers run as child processes with the current user's permissions. Configure only servers you trust; tools can read, modify, or transmit whatever those permissions allow. Clu does not start unconfigured servers, expose server tools to read-only subagents, or pass them to subagents.

Create a JSON file outside the repository (do not commit credentials):

```json
{
  "servers": {
    "docs": {
      "command": "uvx",
      "args": ["--from", "example-mcp-package", "example-server"],
      "env": {},
      "cwd": "/path/to/workspace",
      "timeout_seconds": 30
    }
  }
}
```

Run `clu --mcp-config ~/.config/clu/mcp.json` or set `CLU_MCP_CONFIG`. Each configured server starts during agent setup for tool discovery, then starts a fresh stdio process for each tool invocation. This avoids keeping unbounded child processes or stale sessions alive; servers should start quickly and be safe to restart. Tool names are namespaced as `mcp_<server>_<tool>` so separate servers do not collide. The server's input schema is passed through to the model. Tool results are bounded to 100 KB of text per call. Default call/discovery timeout is 30 seconds and can be configured from 1 to 300 seconds per server.

Example read-only filesystem server (use an appropriately restricted root and review the server package before running):

```json
{
  "servers": {
    "files": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/read-only-data"],
      "timeout_seconds": 30
    }
  }
}
```

MCP transport, capabilities, and tool schemas are server-controlled. Clu's own workspace policy does not sandbox MCP processes. Prefer purpose-built restricted servers, minimal OS permissions, pinned packages, and isolated workspaces. Do not place secrets in config committed to source control.
