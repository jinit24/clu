import unittest
from unittest.mock import patch

from clu.agents.base_agent import BaseAgent
from clu.agents.budget import format_duration, parse_duration_seconds


class FakeModel:
    def __init__(self, responses=None, cost=0.4):
        self.responses = list(responses or [])
        self.cost = cost
        self.calls = 0

    def call(self, messages, **kwargs):
        self.calls += 1
        if self.responses:
            message = dict(self.responses.pop(0))
        else:
            message = {"role": "assistant", "content": f"pass {self.calls}"}
        extra = dict(message.get("extra") or {})
        extra["cost_usd"] = self.cost
        message["extra"] = extra
        return message


class BudgetHelpersTest(unittest.TestCase):
    def test_parse_duration_suffixes(self):
        self.assertEqual(parse_duration_seconds("30"), 30.0)
        self.assertEqual(parse_duration_seconds("30s"), 30.0)
        self.assertEqual(parse_duration_seconds("5m"), 300.0)
        self.assertEqual(parse_duration_seconds("1h"), 3600.0)
        self.assertEqual(format_duration(125), "2m05s")

    def test_parse_duration_rejects_junk(self):
        with self.assertRaises(ValueError):
            parse_duration_seconds("nope")


class SpendBudgetTest(unittest.TestCase):
    def test_cost_limited_run_warns_once_before_exiting(self):
        agent = BaseAgent(model=FakeModel(cost=0), tools=[], max_cost=1.0)
        estimates = iter((0.55, 0.84, 0.93, 1.01))
        observed = []

        def step():
            observed.append(sum(
                "Cost budget is nearly exhausted" in message["content"]
                for message in agent.context.messages()
            ))
            agent.cost_usd = next(estimates)
            return []

        agent.step = step
        result = agent.run("Validate the changes")

        self.assertEqual(result["content"], "CostLimitExceeded")
        self.assertEqual(observed, [0, 0, 1, 1])

    def test_timed_run_warns_once_before_the_deadline(self):
        clock = 0
        observed = []
        agent = BaseAgent(model=FakeModel(cost=0), tools=[], max_time_seconds=100)

        def step():
            observed.append([
                message["content"] for message in agent.context.messages()
                if "Time budget is nearly exhausted" in message["content"]
            ])
            nonlocal clock
            clock = {0: 68, 68: 76, 76: 85, 85: 100}[clock]
            return []

        agent.step = step
        with patch("clu.agents.base_agent.time.monotonic", side_effect=lambda: clock):
            result = agent.run("Validate the changes")

        self.assertEqual(result["content"], "TimeLimitExceeded")
        self.assertEqual([len(messages) for messages in observed], [0, 0, 1, 1])

    def test_keeps_going_until_cost_budget_is_spent(self):
        model = FakeModel(cost=0.4)
        agent = BaseAgent(
            model=model,
            tools=[],
            max_cost=1.0,
            spend_budget=True,
            max_keep_going_nudges=1,
        )
        agent.max_loop_count = 3

        result = agent.run("Investigate deeply")

        self.assertEqual(result["content"], "CostLimitExceeded")
        self.assertGreaterEqual(model.calls, 3)
        self.assertGreaterEqual(agent.cost_usd, 1.0)
        nudge_texts = [
            message["content"]
            for message in agent.context.messages()
            if message.get("role") == "user"
        ]
        self.assertTrue(any("budget remains" in text.lower() for text in nudge_texts))

    def test_time_budget_exit_helper(self):
        import time

        agent = BaseAgent(
            model=FakeModel(cost=0.0),
            tools=[],
            max_time_seconds=10,
            spend_budget=True,
        )
        agent._run_started_at = time.monotonic() - 20
        agent._run_deadline = agent._run_started_at + 10
        exit_status = agent._budget_exit()
        self.assertIsNotNone(exit_status)
        self.assertEqual(exit_status["content"], "TimeLimitExceeded")

    def test_spend_budget_run_stops_after_deadline(self):
        model = FakeModel(cost=0.0)
        agent = BaseAgent(
            model=model,
            tools=[],
            max_time_seconds=60,
            spend_budget=True,
        )
        agent.max_loop_count = 2
        original_step = agent.step

        def step_and_expire():
            result = original_step()
            agent._run_deadline = agent._run_started_at - 1
            return result

        agent.step = step_and_expire  # type: ignore[method-assign]
        result = agent.run("Investigate deeply")
        self.assertEqual(result["content"], "TimeLimitExceeded")
        self.assertGreaterEqual(model.calls, 1)

    def test_spend_budget_requires_a_limit(self):
        with self.assertRaises(ValueError):
            BaseAgent(model=FakeModel(), tools=[], spend_budget=True)

    def test_respects_verified_finish_while_budget_remains(self):
        class Tool:
            name = "echo"

            def call(self, args):
                return {"ok": True}

        model = FakeModel(
            responses=[
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"name": "echo", "args": {"value": "check"}}],
                },
                {
                    "role": "assistant",
                    "content": (
                        "Completed the fix. Verified with the targeted suite "
                        "(tests passed). Remaining limitations: none for this ask."
                    ),
                },
            ],
            cost=0.1,
        )
        agent = BaseAgent(
            model=model,
            tools=[Tool()],
            max_cost=10.0,
            spend_budget=True,
        )
        agent.max_loop_count = 5

        result = agent.run("Fix the retry bug")

        self.assertIn("Completed the fix", result["content"])
        self.assertEqual(result.get("role"), "assistant")
        self.assertEqual(model.calls, 2)
        self.assertLess(agent.cost_usd, 10.0)


class RespectableFinishPolicyTest(unittest.TestCase):
    def test_policy_accepts_verified_and_rejects_give_up(self):
        from clu.agents.task_policy import is_respectable_finish

        history = [{"name": "bash", "args": {"command": "pytest"}, "content": {"ok": True}}]
        self.assertTrue(
            is_respectable_finish(
                "fix it",
                {"role": "assistant", "content": "Verified. Tests passed. Remaining limitations: none."},
                history,
            )
        )
        self.assertFalse(
            is_respectable_finish(
                "fix it",
                {"role": "assistant", "content": "I can't do that. You'll need to run it."},
                history,
            )
        )
        self.assertFalse(
            is_respectable_finish(
                "fix it",
                {"role": "assistant", "content": "Done."},
                [],
            )
        )


if __name__ == "__main__":
    unittest.main()
