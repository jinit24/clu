import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.tools.mcp import MCPTool, load_mcp_tools


class MCPConfigTests(unittest.TestCase):
    def test_no_config_is_opt_out(self):
        self.assertEqual(load_mcp_tools(None), [])

    def test_empty_server_config_needs_no_optional_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "mcp.json"
            path.write_text('{"servers": {}}')
            self.assertEqual(load_mcp_tools(path), [])

    def test_rejects_malformed_config_before_starting_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "mcp.json"
            path.write_text(json.dumps({"servers": {"bad name": {}}}))
            with self.assertRaisesRegex(ValueError, "invalid MCP server name"):
                load_mcp_tools(path)

    def test_schema_namespaces_server_tools(self):
        tool = MCPTool(server="docs", name="search", description="Search docs",
                       parameters={"type": "object", "properties": {}},
                       command="python", args=[], env={}, cwd=None, timeout_seconds=10)
        self.assertEqual(tool.name, "mcp_docs_search")
        self.assertEqual(tool.schema["name"], tool.name)
        self.assertEqual(tool.schema["parameters"]["type"], "object")

    def test_call_reports_missing_optional_sdk_cleanly(self):
        tool = MCPTool(server="docs", name="search", description="Search docs",
                       parameters={"type": "object"}, command="python", args=[],
                       env={}, cwd=None, timeout_seconds=10)
        with patch.dict("sys.modules", {"mcp": None, "mcp.client": None, "mcp.client.stdio": None}):
            result = tool.call({})
        self.assertEqual(result["status"], "error")
        self.assertIn("install clu[mcp]", result["error"])


if __name__ == "__main__":
    unittest.main()
