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

    def test_user_memory_is_shared_across_workspaces_and_can_be_cleared(self):
        import os

        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            old_home = os.environ.get("CLU_HOME")
            os.environ["CLU_HOME"] = home
            try:
                first_tool = MemoryTool(first)
                second_tool = MemoryTool(second)
                self.assertNotEqual(first_tool.path, second_tool.path)
                self.assertEqual(first_tool.user_path, second_tool.user_path)
                self.assertEqual(first_tool.call({"action": "write", "scope": "user", "content": "Prefer concise answers."})["status"], "ok")
                self.assertEqual(second_tool.call({"action": "read", "scope": "user"})["content"], "Prefer concise answers.\n")
                second_tool.call({"action": "clear", "scope": "user"})
                self.assertEqual(first_tool.call({"action": "read", "scope": "user"})["content"], "")
            finally:
                if old_home is None:
                    os.environ.pop("CLU_HOME", None)
                else:
                    os.environ["CLU_HOME"] = old_home

    def test_memory_scope_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            tool = MemoryTool(directory)
            result = tool.call({"action": "read", "scope": "other"})
            self.assertEqual(result["status"], "error")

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

    def test_base_agent_loads_user_and_project_memory(self):
        import os
        from clu.agents.base_agent import BaseAgent

        class ReplyModel:
            def call(self, messages, **kwargs):
                return {"role": "assistant", "content": "done", "extra": {"cost_usd": 0}}

        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as project:
            old_home = os.environ.get("CLU_HOME")
            os.environ["CLU_HOME"] = home
            try:
                tool = MemoryTool(project)
                tool.call({"action": "write", "scope": "user", "content": "Prefer concise answers."})
                tool.call({"action": "write", "scope": "workspace", "content": "Use pytest here."})
                agent = BaseAgent(model=ReplyModel(), tools=[tool])
                agent.max_loop_count = 1
                agent.run("Check project tests")
                system_messages = [m["content"] for m in agent.context.messages() if m.get("role") == "system"]
                self.assertTrue(any("Prefer concise answers." in content and "User memory" in content for content in system_messages))
                self.assertTrue(any("Use pytest here." in content and "Project memory" in content for content in system_messages))
            finally:
                if old_home is None:
                    os.environ.pop("CLU_HOME", None)
                else:
                    os.environ["CLU_HOME"] = old_home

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
            self.assertTrue(any("Project memory" in content for content in system_messages))
            self.assertTrue(any("Use the project's documented test command." in content for content in system_messages))


if __name__ == "__main__":
    unittest.main()
