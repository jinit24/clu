import unittest
from clu.run.__main__ import build_parser


class RunDisplayDefaultTest(unittest.TestCase):
    def test_terminal_is_default_and_plain_is_explicit_override(self):
        parser = build_parser()
        self.assertEqual(parser.parse_args(["task"]).display, "terminal")
        self.assertEqual(parser.parse_args(["task", "--display", "plain"]).display, "plain")

    def test_interactive_turn_results_are_rendered_once_and_closed_cleanly(self):
        from io import StringIO
        from unittest.mock import patch
        from clu.run.__main__ import main

        class Agent:
            cost_usd = 0.1
            loop_count = 1
            tool_call_history = []
            def run(self, task, **kwargs):
                kwargs["on_result"]({"role": "assistant", "content": "turn one"})
                kwargs["on_result"]({"role": "assistant", "content": "turn two"})
                return {"role": "exit", "content": "closed"}

        output = StringIO()
        with patch("clu.run.__main__.build_agent", return_value=Agent()), patch("clu.run.__main__.attach_display"), patch("clu.run.__main__.build_display", return_value=__import__("clu.run.display", fromlist=["TerminalDisplay"]).TerminalDisplay(output, color=False)):
            self.assertEqual(main(["task", "--interactive", "--display", "terminal"]), 0)
        rendered = output.getvalue()
        self.assertEqual(rendered.count("turn answer"), 2)
        self.assertEqual(rendered.count("final"), 0)
        self.assertEqual(rendered.count("Session closed"), 1)
