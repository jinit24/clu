import io
import json
import time
import unittest

from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.run.display import PlainDisplay, TerminalDisplay, attach_display, render_rich_text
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
        agent = BaseAgent(model=ScriptedModel(), tools=[ScriptedTool()], max_cost=1, max_keep_going_nudges=0)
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

        self.assertNotIn("Reasoning summary: Need the file list", text)
        self.assertIn("ls", text)
        self.assertNotIn("SECRET_OUTPUT", text)
        self.assertIn("two files", text)
        self.assertIn("\033[1;32mfinal\033[0m", text)
        self.assertLess(text.index("ls"), text.index("final"))
        self.assertIn("now  $0  thinking", text)

    def test_normal_view_hides_routine_tool_and_reasoning_chatter(self):
        text = self._run(expand=False)
        self.assertNotIn("Reasoning summary", text)
        self.assertNotIn("Completed bash", text)
        self.assertIn("two files", text)

    def test_quiet_view_shows_only_the_answer(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, verbosity="quiet")
        display.on_activity("thinking")
        display.on_tool_call({"name": "bash", "args": {"command": "ls"}})
        display.on_tool("bash", {}, {"stdout": "noise", "exit_code": 0})
        display.finish({"result": {"role": "assistant", "content": "done"}, "cost_usd": 0, "loops": 1, "tool_calls": []})
        self.assertEqual(stream.getvalue(), "done\n")

    def test_banner_prints_blocky_clu_and_tagline(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.show_banner()
        text = stream.getvalue()
        self.assertIn("#####", text)
        self.assertRegex(text, r"(?m)^#")
        self.assertIn("local coding agent", text)
        self.assertIn("/help", text)

    def test_banner_is_skipped_when_quiet(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, verbosity="quiet")
        display.show_banner()
        self.assertEqual(stream.getvalue(), "")

    def test_plain_display_banner_is_a_noop(self):
        stream = io.StringIO()
        display = PlainDisplay(stream)
        display.show_banner()
        self.assertEqual(stream.getvalue(), "")

    def test_model_and_tool_callbacks_deduplicate_by_call_id(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        model_call = {"call_id": "call-1", "name": "bash", "args": {"command": "printf hello"}}
        display.on_tool_call(model_call)
        display.on_tool_call({"name": "bash", "args": model_call["args"]})
        display.on_tool_output("stdout", "hello")
        display.on_tool("bash", model_call["args"], {"stdout": "hello", "exit_code": 0})

        transcript = stream.getvalue()
        self.assertEqual(transcript.count("$ printf hello"), 1)
        display.show_details("1")
        details = stream.getvalue().split("--- details 1:", 1)[1]
        self.assertIn("output:\nhello", details)
        self.assertIn("exit code: 0", details)

    def test_tool_command_detail_is_retrievable_by_its_visible_id(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_tool_call({"name": "bash", "args": {"command": "printf hello"}})
        display.on_tool_output("stdout", "hello")
        display.on_tool("bash", {}, {"stdout": "hello", "exit_code": 0})

        transcript = stream.getvalue()
        command_id = transcript.split("[/details ", 1)[1].split("]", 1)[0]
        display.show_details(command_id)
        details = stream.getvalue().split("--- details ", 1)[1]
        self.assertIn("command:\nprintf hello", details)
        self.assertIn('"command": "printf hello"', details)
        self.assertIn('output:\nhello', details)
        self.assertIn('exit code: 0', details)

    def test_details_are_bounded_and_evicted_ids_explain_the_limit(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display._max_details = 2
        ids = [display._store_detail(f"Tool: {i}", {"args": {"i": i}}) for i in range(3)]

        display.show_details(str(ids[0]))
        self.assertIn("history is bounded", stream.getvalue())
        self.assertNotIn("Tool: 0", stream.getvalue())
        self.assertEqual(len(display._command_details), 2)

    def test_invalid_verbosity_is_rejected(self):
        with self.assertRaises(ValueError):
            TerminalDisplay(io.StringIO(), verbosity="noisy")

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
        agent = BaseAgent(model=model, tools=[], max_cost=1, max_keep_going_nudges=0)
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

    def test_verbose_tool_error_is_visible_and_linked_to_details(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False, verbosity="verbose")
        display.on_tool("bash", {"command": "false"}, {"exit_code": 1, "stderr": "failed"})
        text = stream.getvalue()
        self.assertIn("Tool error: bash", text)
        self.assertIn("exit code 1", text)
        self.assertIn("/details 1", text)

    def test_successful_bash_result_stays_collapsed_after_call_card(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_tool_call({"name": "bash", "args": {"command": "printf ok"}})
        display.on_tool("bash", {"command": "printf ok"}, {"exit_code": 0, "stdout": "ok"})
        text = stream.getvalue()
        self.assertEqual(text.count("$ printf ok"), 1)
        self.assertIn("[/details 1]", text)
        self.assertNotIn("Completed bash", text)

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

    def test_busy_steer_prompt_says_applies_after_this_step(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.cost_usd = 0.05

        display.prompt_steer("busy")

        text = stream.getvalue()
        self.assertIn("applies after this step", text)
        self.assertIn("$0.05", text)
        self.assertTrue(text.endswith("steer › "))

    def test_status_write_redraws_busy_steer_with_draft(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.prompt_steer("busy")
        display.set_steer_draft("look at tests")

        display.on_status("waiting for model")

        text = stream.getvalue()
        self.assertIn("waiting for model", text)
        self.assertTrue(text.endswith("steer › look at tests"))

    def test_queued_steer_prints_confirmation_and_clears_draft(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.prompt_steer("busy")
        display.set_steer_draft("look at tests")

        display.note_steer_queued("look at tests")

        text = stream.getvalue()
        self.assertIn("queued", text.lower())
        self.assertIn("look at tests", text)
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
        self.assertIn("after bash", text)
        self.assertLess(text.index("│ hello-live"), text.index("after bash"))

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

        def factory(*_args, **_kwargs):
            child = BaseAgent(model=ChildModel(), tools=[BashTool()], max_cost=1, max_keep_going_nudges=0)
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

        parent = BaseAgent(
            model=ParentModel(),
            tools=[SubagentTool(factory)],
            max_cost=1,
            max_keep_going_nudges=0,
        )
        parent.max_loop_count = 3
        attach_display(parent, display)
        parent.run("go")

        text = stream.getvalue()
        self.assertIn("│ from-child", text)
        self.assertIn("printf 'from-child", text)

    def test_final_answer_is_not_repeated_and_unknown_cost_is_not_zero(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_model_message({"role": "assistant", "extra": {"usage": {"input_tokens": 12, "output_tokens": 4, "input_tokens_details": {"cached_tokens": 7}}}})
        display.finish({"result": {"role": "assistant", "content": "# Done\n- yes"}, "loops": 1})
        text = stream.getvalue()
        self.assertEqual(text.count("final"), 1)
        self.assertIn("cost n/a", text)
        self.assertIn("12 in / 4 out tokens", text)
        self.assertIn("DONE", text)
        self.assertIn("- yes", text)
        self.assertNotIn("cached_tokens", text)

    def test_interactive_turn_answers_and_close_have_distinct_labels(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_turn_result({"role": "assistant", "content": "first"}, cost_usd=0.2, loops=1, tool_calls=[])
        display.finish_session({"resume_command": "clu continue"})
        text = stream.getvalue()
        self.assertEqual(text.count("turn answer"), 1)
        self.assertEqual(text.count("final"), 0)
        self.assertIn("session to date", text)
        self.assertIn("Session closed", text)
        self.assertIn("Continue with: clu continue", text)

    def test_labeled_mermaid_and_embedded_diagram(self):
        from clu.run.display import render_rich_text
        text = render_rich_text("```mermaid\nflowchart LR\n A[Input] --> B[Output]\n```", color=False)
        self.assertIn("Input --> Output", text)
        mixed = render_rich_text("Flow:\n```mermaid\nflowchart TD\n A --> B\n```\nDone", color=False)
        self.assertIn("diagram", mixed)
        self.assertIn("Done", mixed)

    def test_image_fallback_is_plain_text_and_safe(self):
        from clu.run.display import render_rich_text
        text = render_rich_text("Look at ./chart.png", color=False)
        self.assertIn("chart.png [image reference; not previewed in this terminal]", text)
        self.assertNotIn("\x1b", text)

    def test_narrow_table_stays_within_width_and_wraps(self):
        from clu.run.display import render_rich_text
        text = render_rich_text("| First | Second |\n| --- | --- |\n| a-very-long-value | another-very-long-value |", color=False, width=24)
        self.assertIn("value", text)
        self.assertTrue(all(len(line) <= 24 for line in text.splitlines()))


class TerminalUXRegressionTest(unittest.TestCase):
    def test_cost_usage_and_unknown_cost_are_truthful(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_model_message({"extra": {"usage": {"input_tokens": 12, "output_tokens": 4, "input_tokens_details": {"cached_tokens": 3}}}})
        display.finish({"result": {"content": "# Done\n- yes"}, "loops": 1})
        text = stream.getvalue()
        self.assertIn("cost n/a", text)
        self.assertIn("12 in / 4 out tokens", text)
        self.assertIn("DONE", text)
        self.assertNotIn("cached_tokens", text)
        self.assertEqual(text.count("final"), 1)

    def test_mermaid_keeps_labeled_nodes_and_embedded_prose(self):
        text = render_rich_text("Flow:\n```mermaid\nflowchart LR\nA[Input] --> B[Output]\n```\nDone", color=False)
        self.assertIn("Input --> Output", text)
        self.assertIn("Flow:", text)
        self.assertIn("Done", text)

    def test_images_get_safe_reference_not_terminal_escape(self):
        text = render_rich_text("See ./chart.png", color=False)
        self.assertIn("chart.png", text)
        self.assertIn("not previewed", text)
        self.assertNotIn("\x1b", text)

    def test_narrow_table_is_bounded(self):
        text = render_rich_text("| First | Second |\n| --- | --- |\n| long-value-one | long-value-two |", color=False, width=24)
        self.assertTrue(all(len(line) <= 24 for line in text.splitlines()))
        self.assertIn("two", text)

    def test_interactive_turn_does_not_use_final_run_heading(self):
        stream = io.StringIO()
        display = TerminalDisplay(stream, color=False)
        display.on_turn_result({"content": "answer"}, cost_usd=0.2, loops=1, tool_calls=[])
        display.finish_session({"resume_command": "clu continue"})
        text = stream.getvalue()
        self.assertEqual(text.count("turn answer"), 1)
        self.assertNotIn("final", text)
        self.assertIn("session to date", text)
        self.assertIn("Continue with: clu continue", text)

    def test_ascii_only_stream_uses_ascii_prompt_and_progress(self):
        class AsciiStream(io.StringIO):
            encoding = "ascii"
        stream = AsciiStream()
        display = TerminalDisplay(stream, color=False)
        display.on_tool_call({"name": "search", "args": {"query": "hello"}})
        display.prompt_steer()
        text = stream.getvalue()
        text.encode("ascii")
        self.assertIn("-> search", text)
        self.assertTrue(text.endswith("steer > "))
