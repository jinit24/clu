import time
import unittest

from clu.run.factory import build_agent


class WorkItemsTest(unittest.TestCase):
    def setUp(self):
        self.agent = build_agent("demo", "demo", None, None, 3,
                                 schedule_root=None, enable_mailbox=False,
                                 enable_work_items=True)

    def call(self, action, **args):
        return self.agent.tool_registry.call("work_item", {"action": action, **args})

    def create(self, executor="lead", required=True):
        return self.call(
            "create", objective="Verify stable ordering", scope="sorting API",
            inputs="documented ordering", deliverable="test result",
            acceptance="equal keys keep their input order",
            executor=executor, required=required,
        )["item"]["id"]

    def test_returned_lead_work_requires_a_separate_decision(self):
        item = self.create()
        self.call("start", id=item)
        self.call("submit", id=item, evidence="Two equal keys retained their order.")
        response = {"role": "assistant", "content": "Done."}
        self.assertIsInstance(self.agent._process_model_response(response), list)
        result = self.call("resolve", id=item, decision="accept", evidence="Reviewed output.")
        self.assertEqual(result["item"]["state"], "accepted")

    def test_tool_failure_is_not_acceptance_and_can_be_retried(self):
        item = self.create("tool")
        failed = self.call("start", id=item, tool="bash", arguments='{"command":"exit 3"}')
        self.assertEqual(failed["item"]["state"], "blocked")
        self.assertEqual(failed["item"]["result"]["exit_code"], 3)
        self.assertFalse(self.call("resolve", id=item, decision="accept", evidence="Done")["ok"])
        passed = self.call("start", id=item, tool="bash", arguments='{"command":"true"}')
        self.assertEqual(passed["item"]["state"], "returned")
        self.assertTrue(self.call("resolve", id=item, decision="accept", evidence="Checked.")["ok"])

    def test_no_worker_does_not_silently_complete_a_delegated_item(self):
        item = self.create("subagent")
        self.assertFalse(self.call("start", id=item)["ok"])
        self.assertFalse(self.call("submit", id=item, evidence="A worker ran")["ok"])

    def test_early_exit_preserves_unresolved_runtime_status(self):
        result = self.agent.run("Say hello.")
        self.assertEqual(result["role"], "exit")
        self.assertEqual(result["work_items"]["status"], "incomplete")

    def test_optional_items_cannot_substitute_for_required_work(self):
        item = self.create(required=False)
        self.call("start", id=item)
        self.call("submit", id=item, evidence="Checked.")
        self.call("resolve", id=item, decision="accept", evidence="Reviewed.")
        self.assertEqual(self.call("list")["status"], "incomplete")

    def test_real_worker_result_requires_lead_acceptance(self):
        from clu.agents.base_agent import BaseAgent
        from clu.agents.subagent import SubagentTool

        class WorkerModel:
            def call(self, messages, **kwargs):
                return {"role": "assistant", "content": "Observed A before B."}

        worker_tool = SubagentTool(lambda: BaseAgent(
            WorkerModel(), tools=[], max_keep_going_nudges=0, max_early_exit_nudges=0,
        ), async_execution=True)
        self.addCleanup(worker_tool.shutdown)
        self.agent.tool_registry.register(worker_tool)
        item = self.create("subagent")
        running = self.call("start", id=item)["item"]
        self.assertEqual(running["state"], "running")
        deadline = time.monotonic() + 2
        returned = self.call("poll", id=item)["item"]
        while returned["state"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            returned = self.call("poll", id=item)["item"]
        self.assertEqual(returned["state"], "returned")
        self.assertEqual(returned["result"]["result"]["content"], "Observed A before B.")
        self.assertEqual(self.call("list")["status"], "incomplete")
        self.assertTrue(self.call("resolve", id=item, decision="accept", evidence="Reviewed output.")["ok"])
        self.assertEqual(self.call("list")["status"], "complete")

    def test_a_run_can_finish_after_accepting_lead_work(self):
        class ScriptedModel:
            actions = iter([
                {"action": "create", "objective": "Identify the entry point", "scope": "CLI",
                 "inputs": "", "deliverable": "path", "acceptance": "name the module",
                 "executor": "lead"},
                {"action": "start", "id": "w1"},
                {"action": "submit", "id": "w1", "evidence": "clu.run.__main__"},
                {"action": "resolve", "id": "w1", "decision": "accept", "evidence": "Module found."},
                None,
            ])

            def call(self, messages, **kwargs):
                action = next(self.actions)
                if action is None:
                    return {"role": "assistant", "content": "The entry point is clu.run.__main__."}
                return {"role": "assistant", "content": "",
                        "tool_calls": [{"name": "work_item", "args": action}]}

        self.agent.model = ScriptedModel()
        self.agent.compactor = None
        self.agent.max_loop_count = 8
        self.agent.max_keep_going_nudges = 0
        result = self.agent.run("What is the CLI entry point?")
        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["work_items"]["status"], "complete")

    def test_lead_can_record_a_blocker_after_starting(self):
        item = self.create()
        self.call("start", id=item)
        blocked = self.call("resolve", id=item, decision="block", evidence="Fixture unavailable.")
        self.assertEqual(blocked.get("item", {}).get("state"), "blocked")
        self.assertEqual(self.call("list")["unresolved_required"], [item])

    def test_work_item_guidance_is_sent_only_when_enabled(self):
        class PromptRecorder:
            def __init__(self):
                self.system_prompt = None

            def call(self, messages, **kwargs):
                self.system_prompt = messages[0]["content"]
                return {"role": "assistant", "content": "Done."}

        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                agent = build_agent("demo", "demo", None, None, 1,
                                    schedule_root=None, enable_mailbox=False,
                                    system_prompt="Custom task prompt.",
                                    enable_work_items=enabled)
                recorder = PromptRecorder()
                agent.model = recorder
                agent.run("Say hello.")
                self.assertTrue(recorder.system_prompt.startswith("Custom task prompt."))
                self.assertEqual("work_item" in recorder.system_prompt, enabled)
                self.assertEqual("work_item" in agent.tool_registry.names(), enabled)
