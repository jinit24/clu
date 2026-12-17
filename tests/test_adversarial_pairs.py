import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from clu.agents.base_agent import BaseAgent
from clu.agents.mailbox import FileMailbox
from clu.agents.subagent import SubagentTool
from clu.agents.task_policy import (
    missing_pair_consensus_reason,
    nudge_for_reason,
    pair_outcome_present,
    pair_started_in_history,
)
from clu.prompts import (
    ADVERSARIAL_CHALLENGER_PROMPT,
    ADVERSARIAL_COMMUNICATION_PROTOCOL,
    ADVERSARIAL_SKEPTIC_PROMPT,
    ADVERSARIAL_VERIFIER_ADDENDUM,
    BASE_AGENT_SYSTEM_PROMPT,
)
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT
from clu.run.factory import build_agent
from clu.run.__main__ import build_parser


class AdversarialPromptTests(unittest.TestCase):
    def test_prompts_are_separate_from_defaults(self):
        self.assertNotIn("Adversarial pair mode", BASE_AGENT_SYSTEM_PROMPT)
        self.assertNotIn("Hostile pair communication", SUBAGENT_SYSTEM_PROMPT)
        self.assertIn("Adversarial pair mode", ADVERSARIAL_VERIFIER_ADDENDUM)
        self.assertIn(ADVERSARIAL_COMMUNICATION_PROTOCOL.strip(), ADVERSARIAL_CHALLENGER_PROMPT)
        self.assertIn(ADVERSARIAL_COMMUNICATION_PROTOCOL.strip(), ADVERSARIAL_SKEPTIC_PROMPT)

    def test_communication_protocol_covers_mailbox_debate_rules(self):
        for phrase in (
            "**same** question, scope, evidence standard",
            "Communicate **directly**",
            "Parallel disconnected solo reports",
            "Challenge with specific questions",
            "Answer those questions with new evidence",
            "Do not manufacture consensus",
            "CONSENSUS:",
            "UNRESOLVED:",
            "CONSENSUS: ACK",
            "reply_to",
            "do not busy-poll",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, ADVERSARIAL_COMMUNICATION_PROTOCOL)

    def test_verifier_addendum_covers_communication_rules(self):
        for phrase in (
            "start_pair",
            "**same** question, scope",
            "talk **to each other**",
            "disconnected solo reports",
            "CONSENSUS:",
            "UNRESOLVED:",
            "independently reviewing",
            "You execute",
            "Never spin in tight poll loops",
            "self-verified deliverable",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, ADVERSARIAL_VERIFIER_ADDENDUM)

    def test_role_prompts_split_execute_vs_verify(self):
        self.assertIn("parent owns final mutating", ADVERSARIAL_CHALLENGER_PROMPT.lower())
        self.assertIn("verify-oriented", ADVERSARIAL_SKEPTIC_PROMPT.lower())
        self.assertIn("Avoid mutating system state", ADVERSARIAL_SKEPTIC_PROMPT)


class AdversarialOptInWiringTests(unittest.TestCase):
    def test_cli_flag_defaults_off(self):
        args = build_parser().parse_args(["hello"])
        self.assertFalse(args.adversarial_pairs)
        args = build_parser().parse_args(["--adversarial-pairs", "hello"])
        self.assertTrue(args.adversarial_pairs)

    def test_factory_default_leaves_base_prompt_and_hides_start_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = build_agent("demo", "test", directory, 1.0, 2, schedule_root=None)
            self.assertFalse(agent.adversarial_pairs)
            self.assertNotIn("Adversarial pair mode", agent.system_prompt)
            self.assertIn("share a durable mailbox", agent.system_prompt)
            schema = agent.tools["subagent"].schema
            self.assertNotIn("start_pair", schema["parameters"]["properties"]["action"]["enum"])

    def test_factory_opt_in_appends_verifier_and_role_prompts(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = build_agent(
                "demo",
                "test",
                directory,
                1.0,
                100,
                schedule_root=None,
                adversarial_pairs=True,
            )
            self.assertTrue(agent.adversarial_pairs)
            self.assertTrue(agent.adversarial_require_consensus)
            self.assertIn("Adversarial pair mode", agent.system_prompt)
            self.assertIn("start_pair", agent.system_prompt)
            self.assertIn("You own mutating work", agent.system_prompt)
            self.assertIn(BASE_AGENT_SYSTEM_PROMPT[:40], agent.system_prompt)
            sub = agent.tools["subagent"]
            self.assertTrue(sub.adversarial_pairs)
            self.assertEqual(sub.max_followup_rounds, 6)
            self.assertEqual(sub.max_followup_steps, 8)
            self.assertGreater(sub.min_poll_interval_sec, 0)
            self.assertIn("start_pair", sub.schema["parameters"]["properties"]["action"]["enum"])

            challenger = sub.agent_factory("w1", role="challenger")
            skeptic = sub.agent_factory("w2", role="skeptic")
            plain = sub.agent_factory("w3")
            self.assertIn("challenger", challenger.system_prompt.lower())
            self.assertIn("CONSENSUS:", challenger.system_prompt)
            self.assertGreaterEqual(challenger.max_loop_count, 20)
            self.assertIn("skeptic", skeptic.system_prompt.lower())
            self.assertIn("CONSENSUS: ACK", skeptic.system_prompt)
            self.assertTrue(skeptic.tools["bash"].read_only)
            self.assertIn("mailbox", skeptic.tools)
            self.assertIn("mailbox", challenger.tools)
            participants = skeptic.tools["mailbox"].call({"action": "participants"})["participants"]
            self.assertIn("w1", [participant["agent_id"] for participant in participants])
            sent = skeptic.tools["mailbox"].call({
                "action": "send", "recipient": "w1", "content": "challenge", "thread_id": "pair-test"
            })
            self.assertEqual(sent["status"], "sent")
            received = challenger.tools["mailbox"].call({
                "action": "receive", "after_id": 0, "limit": 10
            })["messages"]
            self.assertTrue(any(message["content"] == "challenge" for message in received))
            self.assertNotIn("memory", skeptic.tools)
            self.assertNotIn("subagent", skeptic.tools)
            self.assertFalse(challenger.tools["bash"].read_only)
            self.assertEqual(plain.max_loop_count, 5)
            self.assertIn("bounded Clu worker", plain.system_prompt)
            self.assertNotIn("Hostile pair", plain.system_prompt)


class StartPairTests(unittest.TestCase):
    def test_start_pair_requires_opt_in(self):
        tool = SubagentTool(lambda: Mock(), mailbox=Mock(), mailbox_id="m")
        result = tool.call({"action": "start_pair", "task": "investigate", "session_id": None, "reply_to": None})
        self.assertEqual(result["status"], "error")
        self.assertIn("adversarial", result["error"])

    def test_start_pair_launches_challenger_and_skeptic(self):
        children = []

        def factory(worker_id=None, role=None):
            child = Mock()
            child.run.return_value = {"role": "assistant", "content": f"ok-{role}"}
            child.cost_usd = 0.01
            child.loop_count = 1
            child.max_cost_usd = None
            children.append((worker_id, role, child))
            return child

        with tempfile.TemporaryDirectory() as directory:
            mailbox = FileMailbox(Path(directory) / "mail")
            tool = SubagentTool(
                factory,
                mailbox=mailbox,
                mailbox_id="pair-box",
                adversarial_pairs=True,
            )
            result = tool.call(
                {"action": "start_pair", "task": "find the bug", "session_id": None, "reply_to": None}
            )

        self.assertEqual(result["status"], "pair_started")
        self.assertEqual(result["challenger"]["role"], "challenger")
        self.assertEqual(result["skeptic"]["role"], "skeptic")
        self.assertEqual({role for _, role, _ in children}, {"challenger", "skeptic"})
        self.assertEqual(tool.calls, 2)
        self.assertEqual(len(tool._pairs), 1)
        for _, role, child in children:
            task = child.run.call_args.args[0]
            self.assertIn("find the bug", task)
            self.assertIn(role.upper(), task)


class ConsensusGateTests(unittest.TestCase):
    def test_pair_started_and_outcome_helpers(self):
        history = [
            {
                "name": "subagent",
                "args": {"action": "start_pair", "task": "x"},
                "content": {"status": "pair_started"},
            }
        ]
        self.assertTrue(pair_started_in_history(history))
        self.assertFalse(pair_outcome_present([{"role": "assistant", "content": "done"}]))
        self.assertTrue(pair_outcome_present([{"role": "tool", "content": "CONSENSUS: ok"}]))
        self.assertTrue(
            pair_outcome_present(
                [],
                {"role": "assistant", "content": "UNRESOLVED: need more logs"},
            )
        )

    def test_missing_consensus_nudge_is_opt_in_and_light(self):
        history = [{"name": "subagent", "args": {"action": "start_pair"}, "content": {}}]
        message = {"role": "assistant", "content": "Here is the answer."}
        self.assertIsNone(
            missing_pair_consensus_reason(
                adversarial_pairs=False,
                tool_call_history=history,
                messages=[],
                message=message,
                nudge_count=0,
                max_nudges=3,
            )
        )
        self.assertIsNone(
            missing_pair_consensus_reason(
                adversarial_pairs=True,
                tool_call_history=history,
                messages=[],
                message=message,
                nudge_count=0,
                max_nudges=3,
                require_consensus=False,
            )
        )
        reason = missing_pair_consensus_reason(
            adversarial_pairs=True,
            tool_call_history=history,
            messages=[],
            message=message,
            nudge_count=0,
            max_nudges=3,
        )
        self.assertEqual(reason, "no_pair_consensus")
        self.assertIn("CONSENSUS:", nudge_for_reason(reason))

    def test_agent_nudges_when_pair_lacks_outcome(self):
        model = Mock()
        model.call.side_effect = [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"name": "subagent", "args": {"action": "start_pair", "task": "x"}}],
                "extra": {"cost_usd": 0.0},
            },
            {"role": "assistant", "content": "Final answer without pair outcome.", "extra": {"cost_usd": 0.0}},
            {
                "role": "assistant",
                "content": "CONSENSUS: both sides agree on the fix.",
                "extra": {"cost_usd": 0.0},
            },
        ]
        sub = Mock()
        sub.name = "subagent"
        sub.schema = {"type": "function", "name": "subagent"}
        sub.call.return_value = {"status": "pair_started", "cost_usd": 0.0}
        agent = BaseAgent(model=model, tools=[sub], max_early_exit_nudges=3, max_keep_going_nudges=0)
        agent.adversarial_pairs = True
        agent.adversarial_require_consensus = True
        agent.max_loop_count = 5
        result = agent.run("investigate auth")
        self.assertIn("CONSENSUS:", result["content"])
        self.assertEqual(model.call.call_count, 3)
        nudged = any(
            "CONSENSUS:" in (msg.get("content") or "")
            for call in model.call.call_args_list
            for msg in call.args[0]
            if msg.get("role") == "user"
        )
        self.assertTrue(nudged)


if __name__ == "__main__":
    unittest.main()
