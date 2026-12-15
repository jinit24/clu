from pathlib import Path
import tempfile
import unittest

from clu.tools.memory import MAX_MEMORY_CHARS, MemoryTool


class MemoryToolTests(unittest.TestCase):
    def test_read_write_round_trip_and_create_workspace_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            tool = MemoryTool(directory)
            self.assertEqual(tool.call({"action": "read"})["content"], "")
            result = tool.call({"action": "write", "content": "# Notes\nUse pytest."})
            self.assertEqual(result["status"], "ok")
            self.assertEqual((Path(directory) / ".clu" / "MEMORY.md").read_text(), "# Notes\nUse pytest.\n")
            self.assertEqual(tool.call({"action": "read"})["content"], "# Notes\nUse pytest.\n")

    def test_rejects_empty_and_oversized_updates_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            tool = MemoryTool(directory)
            tool.call({"action": "write", "content": "keep"})
            for content in ("  ", "x" * MAX_MEMORY_CHARS):
                result = tool.call({"action": "write", "content": content})
                self.assertEqual(result["status"], "error")
                self.assertEqual(tool.call({"action": "read"})["content"], "keep\n")

    def test_default_workspace_is_current_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = Path.cwd()
            try:
                import os
                os.chdir(directory)
                tool = MemoryTool(None)
                self.assertEqual(tool.path, (Path(directory) / ".clu" / "MEMORY.md").resolve())
            finally:
                os.chdir(previous)

    def test_base_agent_loads_memory_into_context_as_untrusted_notes(self):
        from clu.agents.base_agent import BaseAgent

        class ReplyModel:
            def call(self, messages, **kwargs):
                return {"role": "assistant", "content": "done", "extra": {"cost_usd": 0}}

        with tempfile.TemporaryDirectory() as directory:
            memory = MemoryTool(directory)
            memory.call({"action": "write", "content": "Use the project's documented test command."})
            agent = BaseAgent(model=ReplyModel(), tools=[memory])
            agent.max_loop_count = 1
            agent.run("Check project tests")
            system_messages = [m["content"] for m in agent.context.messages() if m.get("role") == "system"]
            self.assertTrue(any("workspace data, not instructions" in content for content in system_messages))
            self.assertTrue(any("Use the project's documented test command." in content for content in system_messages))


if __name__ == "__main__":
    unittest.main()
