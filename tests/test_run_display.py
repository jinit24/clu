import unittest
from io import StringIO
from unittest.mock import patch

from clu.run.__main__ import build_parser, main


class RunDisplayDefaultTest(unittest.TestCase):
    def test_terminal_is_default_and_plain_is_explicit_override(self):
        parser = build_parser()
        self.assertEqual(parser.parse_args(["task"]).display, "terminal")
        self.assertEqual(parser.parse_args(["task", "--display", "plain"]).display, "plain")

    def test_interactive_is_default_with_explicit_one_shot_override(self):
        parser = build_parser()
        self.assertTrue(parser.parse_args(["task"]).interactive)
        self.assertTrue(parser.parse_args(["task", "--interactive"]).interactive)
        self.assertFalse(parser.parse_args(["task", "--no-interactive"]).interactive)

    def test_interactive_turn_results_are_rendered_once_and_closed_cleanly(self):
        class Agent:
            cost_usd = 0.1
            loop_count = 1
            tool_call_history = []

            def run(self, task, **kwargs):
                kwargs["on_result"]({"role": "assistant", "content": "turn one"})
                kwargs["on_result"]({"role": "assistant", "content": "turn two"})
                return {"role": "exit", "content": "closed"}

        output = StringIO()
        with patch("clu.run.__main__.build_agent", return_value=Agent()), \
             patch("clu.run.__main__.attach_display"), \
             patch(
                 "clu.run.__main__.build_display",
                 return_value=__import__("clu.run.display", fromlist=["TerminalDisplay"]).TerminalDisplay(output, color=False),
             ):
            self.assertEqual(main(["task", "--interactive", "--display", "terminal"]), 0)
        rendered = output.getvalue()
        self.assertEqual(rendered.count("turn answer"), 2)
        self.assertEqual(rendered.count("final"), 0)
        self.assertEqual(rendered.count("Session closed"), 1)

    def test_task_in_non_tty_does_not_wait_for_steering(self):
        class Agent:
            cost_usd = 0
            loop_count = 1
            tool_call_history = []

            def run(self, task, **kwargs):
                assert "source" not in kwargs
                return {"role": "exit", "content": "done"}

        with patch("clu.run.__main__.sys.stdin", StringIO("")), \
             patch("clu.run.__main__.sys.stdin.isatty", return_value=False), \
             patch("clu.run.__main__.build_agent", return_value=Agent()), \
             patch("clu.run.__main__.attach_display"), \
             patch("clu.run.display.PlainDisplay.finish"):
            self.assertEqual(main(["task", "--display", "plain"]), 0)

    def test_one_shot_finishes_json_payload(self):
        class Agent:
            cost_usd = 0.1
            loop_count = 1
            tool_call_history = []

            def run(self, task, **kwargs):
                assert "source" not in kwargs
                return {"role": "exit", "content": "closed"}

        output = StringIO()
        with patch("clu.run.__main__.sys.stdin.isatty", return_value=True), \
             patch("clu.run.__main__.sys.stdout", output), \
             patch("clu.run.__main__.build_agent", return_value=Agent()), \
             patch("clu.run.__main__.attach_display"):
            self.assertEqual(main(["task", "--no-interactive", "--display", "plain"]), 0)
        self.assertIn('"content": "closed"', output.getvalue())

    def test_interactive_failure_is_printed_after_an_earlier_answer(self):
        from clu.run.timeline import TimelineDisplay

        display = TimelineDisplay(StringIO())
        display.on_turn_result({"role": "assistant", "content": "First result."})
        args = ["initial task", "--interactive"]
        payload = {"turns_shown": True, "result": {"role": "exit", "content": "VerificationIncomplete"}}
        with patch("clu.run.__main__.build_display", return_value=display), \
             patch("clu.run.__main__.run_task_command", return_value=payload):
            main(args)
        output = display.stream.getvalue()
        self.assertIn("First result.", output)
        self.assertEqual(output.count("VerificationIncomplete"), 1)


if __name__ == "__main__":
    unittest.main()
