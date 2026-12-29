import unittest

from clu.agents.base_agent import BaseAgent


class ScriptedModel:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests = []

    def call(self, messages, **kwargs):
        self.requests.append((list(messages), kwargs))
        return next(self.replies)

def answer(text="Done."):
    return {"role": "assistant", "content": text}

def tool(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"name": name, "args": args}]}


class BashFixture:
    name = "bash"
    schema = {"type": "function", "name": "bash", "parameters": {"type": "object"}}

    def call(self, args):
        return {"exit_code": 0, "stdout": "ok", "stderr": ""}


class EffortTests(unittest.TestCase):
    def agent(self, replies, effort):
        model = ScriptedModel(replies)
        agent = BaseAgent(model, [BashFixture()], effort=effort)
        agent.max_loop_count = 12
        return agent, model

    def test_auto_accepts_simple_answer_in_one_round_without_tools(self):
        agent, model = self.agent([answer("Four.")], "auto")
        self.assertEqual(agent.run("What is two plus two?")["content"], "Four.")
        self.assertEqual(agent.effort_mode, "quick")
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(agent.tool_call_history, [])

    def test_normal_requires_a_check_after_the_edit(self):
        agent, _ = self.agent(
            [tool("bash", command="sed -i 's/one/two/' calc.py"), answer(),
             tool("bash", command="python -m unittest"), answer("Verified the fix.")],
            "normal",
        )
        self.assertEqual(agent.run("Fix the bug in calc.py")["content"], "Verified the fix.")
        self.assertEqual(agent.loop_count, 4)

    def test_deep_rejects_done_until_each_deliverable_has_a_real_receipt(self):
        agent, _ = self.agent(
            [tool("work_progress", action="plan", items=["Inspect parser", "Inspect formatter"]),
             tool("bash", command="cat parser.py"),
             tool("work_progress", action="verify", item=1, receipt=2, reason="Read parser.py"),
             answer("Verified all work."),
             tool("work_progress", action="verify", item=2, receipt=99),
             tool("bash", command="cat formatter.py"),
             tool("work_progress", action="verify", item=2, receipt=5, reason="Read formatter.py"),
             answer("Both areas inspected.")], "deep",
        )
        output = agent.run("Inspect parser and formatter")
        self.assertEqual(output["content"], "Both areas inspected.")
        self.assertEqual(agent.effort_status(), "Deep · 2/2 verified")
        self.assertEqual(agent.loop_count, 8)

    def test_deep_budget_interrupts_a_blocked_model_and_returns_open_work(self):
        import time

        class Model:
            calls = 0
            def call(self, messages, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return tool("work_progress", action="plan", items=["Verify parser"])
                cancel = kwargs.get("cancel_event")
                if cancel is not None and cancel.wait(1):
                    raise InterruptedError()
                time.sleep(0.4)
                return answer()

        agent = BaseAgent(model=Model(), tools=[], effort="deep", max_time_seconds=0.15)
        agent.max_loop_count = 10
        before = time.monotonic()
        result = agent.run("Verify parser")
        self.assertLess(time.monotonic() - before, 0.4)
        self.assertEqual(result["content"], "TimeLimitExceeded")
        self.assertEqual(result["work_progress"][0]["state"], "open")

    def test_quick_interactive_does_not_call_the_model_for_a_checkpoint(self):
        from clu.agents.interactive import InteractiveAgent
        class Input:
            def drain(self):
                return []
            def wait(self):
                return "/exit"

        class Checkpoint:
            updates = 0
            def load(self):
                return None
            def update(self, *_):
                self.updates += 1
                return {}, 0

        model = ScriptedModel([answer("Four.")])
        agent = InteractiveAgent(model, [], effort="quick")
        agent.checkpoint_store = Checkpoint()
        self.assertEqual(agent.run("What is two plus two?", source=Input())["content"], "Four.")
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(agent.checkpoint_store.updates, 0)

    def test_normal_accepts_a_successful_final_check_in_the_same_shell_call(self):
        agent, _ = self.agent(
            [tool("bash", command="touch example.py && python -m unittest"), answer("Verified.")],
            "normal",
        )
        self.assertEqual(agent.run("Fix example.py")["content"], "Verified.")
        self.assertEqual(agent.loop_count, 2)

    def test_normal_cannot_use_a_masked_shell_failure_as_verification(self):
        agent, _ = self.agent(
            [tool("bash", command="touch example.py && python -m unittest || true"),
             answer("Done."), tool("bash", command="python -m unittest"), answer("Verified.")],
            "normal",
        )
        self.assertEqual(agent.run("Fix example.py")["content"], "Verified.")
        self.assertEqual(agent.loop_count, 4)

    def test_deep_rejects_trivial_evidence_and_a_reused_receipt(self):
        from clu.agents.effort import WorkProgress
        history = [
            {"name": "bash", "args": {"command": "echo unrelated"}, "content": {"exit_code": 0, "stdout": "unrelated"}},
            {"name": "bash", "args": {"command": "cat parser.py"}, "content": {"exit_code": 0, "stdout": "ok"}},
        ]
        progress = WorkProgress(lambda: history)
        progress.call({"action": "plan", "items": ["Inspect parser", "Check other module"]})
        self.assertFalse(progress.call({"action": "verify", "item": 1, "receipt": 1, "reason": "unrelated"})["ok"])
        self.assertTrue(progress.call({"action": "verify", "item": 1, "receipt": 2, "reason": "Read the parser"})["ok"])
        self.assertFalse(progress.call({"action": "verify", "item": 2, "receipt": 2, "reason": "Same result"})["ok"])

    def test_interactive_deep_resume_retains_verified_and_open_outcomes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from clu.agents.interactive import InteractiveAgent
        from clu.context.jsonl import JsonlContext

        class Input:
            def __init__(self, *lines):
                self.lines = iter(lines)
            def drain(self):
                return []
            def wait(self):
                return next(self.lines, None)

        with TemporaryDirectory() as folder:
            path = Path(folder, "session.jsonl")
            class StopsEarly(ScriptedModel):
                def call(self, messages, **kwargs):
                    try:
                        return super().call(messages, **kwargs)
                    except StopIteration:
                        return {"role": "exit", "content": "ProviderUnavailable"}
            model = StopsEarly([
                tool("work_progress", action="plan", items=["Inspect parser", "Inspect formatter"]),
                tool("bash", command="cat parser.py"),
                tool("work_progress", action="verify", item=1, receipt=2, reason="Read parser.py"),
            ])
            first = InteractiveAgent(model, [BashFixture()], context=JsonlContext(path), effort="deep")
            self.assertEqual(first.run("Inspect parser and formatter", source=Input())["status"], "partial")
            model = ScriptedModel([
                tool("bash", command="cat formatter.py"),
                tool("work_progress", action="verify", item=2, receipt=4, reason="Read formatter.py"),
                answer("Both inspected."),
            ])
            resumed = InteractiveAgent(model, [BashFixture()], context=JsonlContext(path, resume=True), effort="auto")
            self.assertEqual(resumed.run(source=Input("Continue", "/exit"))["content"], "Both inspected.")
            self.assertEqual(resumed.effort_status(), "Deep · 2/2 verified")
