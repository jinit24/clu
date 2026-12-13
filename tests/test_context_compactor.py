import json
import unittest

from clu.context.compactor import CLEARED_TOOL_OUTPUT, ContextCompactor


class FakeModel:
    def __init__(self, responses=()):
        self.responses = list(responses)
        self.seen_messages = []
        self.context_window_tokens = None
        self.max_input_tokens = None

    def call(self, messages, **kwargs):
        self.seen_messages.append(list(messages))
        return self.responses.pop(0)


def _bash(index: int, stdout: str) -> list[dict]:
    return [
        {"role": "assistant", "content": f"turn {index}"},
        {
            "role": "tool",
            "name": "bash",
            "content": {"command": f"cmd {index}", "stdout": stdout, "stderr": "", "exit_code": 0},
        },
    ]


class ContextCompactorTest(unittest.TestCase):
    def test_microcompact_clears_bash_output_past_the_last_five(self):
        model = FakeModel()
        stored = [{"role": "user", "content": "task"}]
        for index in range(6):
            stored.extend(_bash(index, f"OUT{index}"))

        request = ContextCompactor(model).compact(stored)

        self.assertEqual(request[2]["content"]["stdout"], CLEARED_TOOL_OUTPUT)
        self.assertEqual(request[2]["content"]["command"], "cmd 0")
        self.assertEqual(request[-1]["content"]["stdout"], "OUT5")
        self.assertEqual(stored[2]["content"]["stdout"], "OUT0")
        self.assertEqual(model.seen_messages, [])

    def test_microcompact_keeps_the_last_five_bash_results(self):
        stored = [{"role": "user", "content": "task"}]
        for index in range(5):
            stored.extend(_bash(index, f"OUT{index}"))

        request = ContextCompactor(FakeModel()).compact(stored)

        self.assertEqual(request[2]["content"]["stdout"], "OUT0")
        self.assertEqual(request[-1]["content"]["stdout"], "OUT4")

    def test_under_the_window_does_not_call_the_model(self):
        model = FakeModel()
        model.context_window_tokens = 1000
        model.max_input_tokens = 100_000
        stored = [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "task"},
            *_bash(0, "short"),
        ]
        compactor = ContextCompactor(model)

        request = compactor.compact(stored)

        self.assertEqual(compactor.cost_usd, 0.0)
        self.assertEqual(model.seen_messages, [])
        self.assertEqual(request[3]["content"]["stdout"], "short")
        self.assertIn("Context window is 1000 tokens", request[-1]["content"])

    def test_near_the_window_replaces_history_with_a_handoff(self):
        model = FakeModel(
            [
                {
                    "role": "assistant",
                    "content": "Handoff: keep the task.",
                    "extra": {"cost_usd": 0.01},
                }
            ]
        )
        model.context_window_tokens = 2000
        model.max_input_tokens = 400
        old_output = "OLD" * 2000
        stored = [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "fix the typo"},
        ]
        stored.extend(_bash(0, old_output))
        stored[-1]["content"]["command"] = "pytest -q"
        compactor = ContextCompactor(model)

        request = compactor.compact(stored)

        self.assertEqual(compactor.cost_usd, 0.01)
        self.assertTrue(any("Context handoff:" in message.get("content", "") and "Handoff: keep the task." in message.get("content", "") for message in request))
        self.assertTrue(any(message.get("role") == "user" and message.get("content") == "fix the typo" for message in request))
        self.assertFalse(any(message.get("role") == "tool" for message in request))
        self.assertNotIn(old_output, json.dumps(request))
        self.assertNotIn(old_output, json.dumps(model.seen_messages))
        self.assertIn("pytest -q", json.dumps(model.seen_messages))
        self.assertEqual(stored[-1]["content"]["stdout"], old_output)

    def test_user_text_over_the_budget_raises_without_a_model_call(self):
        model = FakeModel()
        model.max_input_tokens = 5

        with self.assertRaisesRegex(ValueError, "exceeds the model input budget"):
            ContextCompactor(model).compact([{"role": "user", "content": "a task that cannot fit"}])

        self.assertEqual(model.seen_messages, [])


if __name__ == "__main__":
    unittest.main()
