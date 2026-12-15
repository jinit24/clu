import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.agents.interactive import InteractiveAgent
from clu.context import InMemoryContext


class FakeModel:
    max_input_tokens = 100000

    def call(self, messages, **kwargs):
        return {"role": "assistant", "content": "summary", "extra": {"cost_usd": 0}}


class FakeCompactor:
    cost_usd = 0.01

    def __init__(self):
        self.called = False

    def compact(self, messages, force=False):
        self.called = force
        return [{"role": "system", "content": "handoff"}]


class InteractiveCommandTests(unittest.TestCase):
    def agent(self, context=None, compactor=None, tools=()):
        agent = InteractiveAgent(model=FakeModel(), tools=list(tools), context=context or InMemoryContext(), compactor=compactor)
        agent.checkpoint_store = type("Checkpoint", (), {"update": lambda *_: ({}, 0), "load": lambda *_: None})()
        return agent

    def test_status_help_and_unknown_are_local_commands(self):
        agent = self.agent()
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            kept = agent._handle_commands(["/help", "/status", "/wat", "please continue"], None)
        self.assertEqual(kept, ["please continue"])
        self.assertIn("/compact", err.getvalue())
        self.assertIn("Unknown command", err.getvalue())

    def test_save_alias_updates_checkpoint(self):
        calls = []
        agent = self.agent()
        agent.checkpoint_store = type(
            "Checkpoint",
            (),
            {"update": lambda self, model, messages, previous: (calls.append(messages) or ({}, 0)), "load": lambda self: None},
        )()
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(agent._handle_commands(["/save"], None), [])
        self.assertEqual(len(calls), 1)
        self.assertIn("Checkpoint saved", err.getvalue())

    def test_compact_records_cost_and_replaces_context(self):
        compactor = FakeCompactor()
        agent = self.agent(compactor=compactor)
        agent.add_to_context({"role": "user", "content": "a lot"})
        with patch("sys.stderr", new_callable=io.StringIO):
            agent._handle_commands(["/compact"], None)
        self.assertTrue(compactor.called)
        self.assertEqual(agent.context.messages(), [{"role": "system", "content": "handoff"}])
        self.assertEqual(agent.cost_usd, 0.01)

    def test_diff_reports_untracked_files_too(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(["git", "init", "-q"], cwd=directory, check=True)
            Path(directory, "new.txt").write_text("new\n")
            agent = self.agent()
            agent.tools = [type("Workspace", (), {"cwd": directory})()]
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                agent._run_git_diff()
            self.assertIn("new.txt", err.getvalue())

    def test_new_resets_context_and_waits_for_task(self):
        agent = self.agent()
        agent.add_to_context({"role": "system", "content": "old"})
        with patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(agent._handle_commands(["/new"], None), [])
        self.assertEqual(agent.context.messages(), [{"role": "system", "content": agent.system_prompt}])
        self.assertTrue(agent._awaiting_new_task)

    def test_new_does_not_forward_same_turn_text_into_fresh_context(self):
        class Source:
            def __init__(self):
                self.lines = ["/new", "fresh task", "/exit"]
            def drain(self):
                line = self.lines.pop(0) if self.lines else None
                return [line] if line is not None else []
            def wait(self):
                return self.lines.pop(0) if self.lines else None

        agent = self.agent()
        seen = []
        def step():
            seen.append([m.get("content") for m in agent.context.messages() if m.get("role") == "user"])
            return {"role": "assistant", "content": "done"}
        agent.step = step
        with patch("sys.stderr", new_callable=io.StringIO):
            agent.run("old task", source=Source())
        self.assertEqual(seen, [["fresh task"]])

    def test_resume_query_is_shell_quoted(self):
        agent = self.agent()
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            agent._handle_commands(["/resume a b; $(bad)"], None)
        self.assertIn("clu --resume-session 'a b; $(bad)'", err.getvalue())

    def test_new_command_waits_for_task_before_calling_model(self):
        from clu.agents.interactive import InteractiveAgent
        from clu.context import InMemoryContext

        class Source:
            def __init__(self):
                self.lines = ["/new", "fresh task", "/exit"]
            def drain(self):
                return [self.lines.pop(0)] if self.lines else []
            def wait(self):
                return self.lines.pop(0) if self.lines else None

        class Agent(InteractiveAgent):
            def __init__(self):
                super().__init__(model=FakeModel(), tools=[], context=InMemoryContext())
                self.seen = []
            def step(self):
                self.seen.append(self.context.messages()[-1]["content"])
                return {"role": "assistant", "content": "done"}

        agent = Agent()
        with patch("sys.stderr", new_callable=io.StringIO):
            agent.run(source=Source())
        self.assertEqual(agent.seen, ["fresh task"])

    def test_new_resets_context_and_exit_returns(self):
        agent = self.agent()
        self.assertIsNone(agent._handle_commands(["/exit"], None))

    def test_details_command_shows_requested_tool_record(self):
        class Display:
            def __init__(self):
                self.queries = []
            def show_details(self, query):
                self.queries.append(query)
        agent = self.agent()
        display = Display()
        agent.terminal_display = display
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(agent._handle_commands(["/details 12", "/details"], None), [])
        self.assertEqual(display.queries, ["12", ""])
        self.assertEqual(err.getvalue(), "")

    def test_details_without_terminal_display_is_explained(self):
        agent = self.agent()
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(agent._handle_commands(["/details 12"], None), [])
        self.assertIn("Details are only available in terminal display mode", err.getvalue())
