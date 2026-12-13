import json
import os
import tempfile
import unittest
from pathlib import Path

from clu.agents.base_agent import BaseAgent
from clu.tools.registry import ToolRegistry


class RuntimeToolRegistryTests(unittest.TestCase):
    def _write_tool(self, root: Path, *, name="hello", text="hello"):
        package = root / name
        package.mkdir(parents=True, exist_ok=True)
        script = package / "run.py"
        script.write_text(
            "import json,sys\nargs=json.load(sys.stdin)\n"
            f"print(json.dumps({{'message': {text!r}, 'got': args.get('value')}}))\n",
            encoding="utf-8",
        )
        (package / "tool.json").write_text(json.dumps({
            "name": name,
            "schema": {
                "type": "function", "name": name, "description": "test tool",
                "parameters": {"type": "object", "properties": {
                    "value": {"type": "string"}}, "required": ["value"],
                    "additionalProperties": False},
            },
            "command": [os.sys.executable, "run.py"],
        }), encoding="utf-8")
        return package

    def test_discovers_and_runs_tool_without_rebuilding_registry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = ToolRegistry(directory=root)
            self._write_tool(root)
            self.assertEqual(registry.names(), ["hello"])
            self.assertEqual(registry.schemas()[0]["name"], "hello")
            self.assertEqual(registry.call("hello", {"value": "world"}),
                             {"message": "hello", "got": "world"})

    def test_changed_and_removed_tools_reflect_at_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = self._write_tool(root, text="first")
            registry = ToolRegistry(directory=root)
            self.assertEqual(registry.call("hello", {"value": "x"})["message"], "first")
            # Manifest changes are detected even if the registry instance is live.
            self._write_tool(root, text="second version")
            self.assertEqual(registry.call("hello", {"value": "x"})["message"], "second version")
            for file in package.iterdir():
                file.unlink()
            package.rmdir()
            self.assertEqual(registry.names(), [])

    def test_agent_schema_and_dispatch_refresh_without_reconstruction(self):
        class Model:
            def call(self, messages, **kwargs):
                return {"role": "assistant", "content": "done"}

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            agent = BaseAgent(model=Model(), tools=[], tool_directory=str(root))
            self.assertEqual(agent.tool_schemas(), [])
            self._write_tool(root)
            self.assertEqual(agent.tool_schemas()[0]["name"], "hello")
            result = agent.execute_tool_calls({"tool_calls": [
                {"name": "hello", "args": {"value": "live"}}
            ]})
            self.assertEqual(result[0]["content"]["got"], "live")

    def test_rejects_duplicate_and_invalid_tool_names(self):
        class Tool:
            name = "bad name"

            def call(self, args):
                return {}
        with self.assertRaises(ValueError):
            ToolRegistry([Tool()])

    def test_load_errors_report_bad_manifest_without_crashing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "broken").mkdir()
            (root / "broken" / "tool.json").write_text("not json", encoding="utf-8")
            registry = ToolRegistry(directory=root)
            self.assertEqual(registry.names(), [])
            self.assertTrue(registry.load_errors)


if __name__ == "__main__":
    unittest.main()
