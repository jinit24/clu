import io
import json
import time
import unittest

from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.run.display import PlainDisplay, TerminalDisplay, attach_display
from clu.tools.bash import BashTool


class ScriptedModel:
    def __init__(self):
        self.calls = 0

    def call(self, messages, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "evidence": "Need the file list",
                "tool_calls": [{"name": "bash", "args": {"command": "ls"}}],
            }
        return {"role": "assistant", "content": "two files", "evidence": "Listed them"}


class ScriptedTool:
    name = "bash"
    schema = {"type": "function", "name": "bash"}

    def call(self, args):
        return {"stdout": "SECRET_OUTPUT", "exit_code": 0}


class TerminalDisplayTest(unittest.TestCase):
    def _run(self, *, expand: bool, color: bool = False) -> str:
        stream = io.StringIO()
        display = TerminalDisplay(stream, expand=expand, color=color)
        agent = BaseAgent(model=ScriptedModel(), tools=[ScriptedTool()], max_cost=1)
        agent.max_loop_count = 3
        attach_display(agent, display)
        result = agent.run("list files")
        display.finish(
            {
                "result": result,
                "cost_usd": agent.cost_usd,
                "loops": agent.loop_count,
                "tool_calls": agent.tool_call_history,
            }
        )
        return stream.getvalue()

    def test_collapsed_view_hides_tool_output_and_marks_the_final_answer(self):
        text = self._run(expand=False, color=True)

        self.assertIn("Need the file list", text)
        self.assertIn("ls", text)
        self.assertNotIn("SECRET_OUTPUT", text)
        self.assertIn("two files", text)
        self.assertIn("\033[1;32mfinal\033[0m", text)
        self.assertLess(text.index("ls"), text.index("final"))
        self.assertIn("now  $0  thinking", text)
        self.assertIn("now  $0  bash  ls", text)

    def test_expand_shows_tool_output_and_context(self):
        text = self._run(expand=True)

        self.assertIn("SECRET_OUTPUT", text)
        self.assertIn("list files", text)

    def test_plain_display_prints_json_and_does_not_wrap_the_agent(self):
        stream = io.StringIO()
        display = PlainDisplay(stream)

        class DoneModel:
            def call(self, messages, **kwargs):
                return {"role": "assistant", "content": "done"}

        model = DoneModel()
        agent = BaseAgent(model=model, tools=[], max_cost=1)
        agent.max_loop_count = 1
        attach_display(agent, display)
        result = agent.run("hi")
        display.finish({"result": result, "cost_usd": 0, "loops": 1, "tool_calls": []})

        self.assertIs(agent.model, model)
        payload = json.loads(stream.getvalue())
        self.assertEqual(payload["result"]["content"], "done")

    def test_diff_stdout_is_shown_as_a_diff(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=True)
        display.on_tool(
            "bash",
            {"command": "git diff"},
            {
                "stdout": "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n",
                "exit_code": 0,
            },
        )

        text = stream.getvalue()
        self.assertIn("\033[31m-old\033[0m", text)
        self.assertIn("\033[32m+new\033[0m", text)
        self.assertNotIn('"stdout"', text)

    def test_markdown_table_is_aligned(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_tool(
            "bash",
            {"command": "printf table"},
            {"stdout": "| name | role |\n| --- | --- |\n| clu | agent |\n", "exit_code": 0},
        )

        text = stream.getvalue()
        self.assertIn("name  role", text)
        self.assertIn("clu   agent", text)
        self.assertNotIn("| --- |", text)

    def test_mermaid_block_is_labeled_as_a_diagram(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.finish(
            {
                "result": {
                    "content": "Flow:\n```mermaid\nflowchart LR\n  A --> B\n```\n",
                },
                "cost_usd": 0.125,
                "loops": 2,
                "tool_calls": [],
            }
        )

        text = stream.getvalue()
        self.assertIn("diagram", text)
        self.assertIn("A --> B", text)
        self.assertNotIn("```", text)
        self.assertIn("$0.125", text)

    def test_steer_prompt_shows_the_cost_and_an_input_line(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.cost_usd = 0.125

        display.prompt_steer()

        text = stream.getvalue()
        self.assertIn("$0.125", text)
        self.assertTrue(text.endswith("steer › "))

    def test_tool_call_is_shown_before_the_tool_starts(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        seen = {}

        class SearchTool:
            name = "web_search"
            schema = {"type": "function", "name": "web_search"}

            def call(self, args):
                seen["before"] = stream.getvalue()
                return {"results": []}

        class Model:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    kwargs["on_tool_call"](
                        {
                            "name": "web_search",
                            "args": {"query": "maintenance ROI"},
                            "call_id": "c1",
                        }
                    )
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "name": "web_search",
                                "args": {"query": "maintenance ROI"},
                                "call_id": "c1",
                            }
                        ],
                    }
                return {"role": "assistant", "content": "done"}

        agent = BaseAgent(model=Model(), tools=[SearchTool()], max_cost=1)
        agent.max_loop_count = 3
        attach_display(agent, display)
        agent.run("search")

        self.assertIn("web_search", seen["before"])
        self.assertIn("maintenance ROI", seen["before"])
        self.assertNotIn("chars", seen["before"])

    def test_bash_output_is_shown_while_the_command_runs(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)

        class Model:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"name": "bash", "args": {"command": "printf 'hello-live\\n'"}}
                        ],
                    }
                return {"role": "assistant", "content": "done"}

        agent = BaseAgent(model=Model(), tools=[BashTool()], max_cost=1)
        agent.max_loop_count = 3
        attach_display(agent, display)
        agent.run("print")

        text = stream.getvalue()
        self.assertIn("│ hello-live", text)
        self.assertLess(text.index("│ hello-live"), text.index("chars"))

    def test_slow_tool_prints_still_running(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.pulse_seconds = 0.05

        class SlowTool:
            name = "bash"
            schema = {"type": "function", "name": "bash"}

            def call(self, args):
                time.sleep(0.5)
                return {"stdout": "", "exit_code": 0}

        class Model:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{"name": "bash", "args": {"command": "sleep"}}],
                    }
                return {"role": "assistant", "content": "done"}

        agent = BaseAgent(model=Model(), tools=[SlowTool()], max_cost=1)
        agent.max_loop_count = 3
        attach_display(agent, display)
        agent.run("wait")

        self.assertIn("still running", stream.getvalue())

    def test_subagent_tool_calls_are_shown_while_the_child_works(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.pulse_seconds = 30

        class ChildModel:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"name": "bash", "args": {"command": "printf 'from-child\\n'"}}
                        ],
                    }
                return {"role": "assistant", "content": "found it"}

        def factory():
            child = BaseAgent(model=ChildModel(), tools=[BashTool()], max_cost=1)
            child.max_loop_count = 3
            return child

        class ParentModel:
            def __init__(self):
                self.calls = 0

            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {"name": "subagent", "args": {"task": "find the parser"}}
                        ],
                    }
                return {"role": "assistant", "content": "ok"}

        parent = BaseAgent(model=ParentModel(), tools=[SubagentTool(factory)], max_cost=1)
        parent.max_loop_count = 3
        attach_display(parent, display)
        parent.run("go")

        text = stream.getvalue()
        self.assertIn("│ from-child", text)
        self.assertIn("printf 'from-child", text)
