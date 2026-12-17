"""Bounded, deterministic CLI-level checkpoint resume test."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CheckpointResumeCliTest(unittest.TestCase):
    def test_resume_uses_saved_checkpoint_and_reports_it(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            session_dir = cwd / ".clu" / "sessions"
            session_dir.mkdir(parents=True)
            name = "research-task"
            transcript = session_dir / f"{name}.jsonl"
            transcript.write_text("\n".join([
                json.dumps({"role": "system", "content": "original system"}),
                json.dumps({"role": "user", "content": "research task"}),
                json.dumps({"role": "assistant", "content": "first-stage response"}),
            ]) + "\n", encoding="utf-8")
            checkpoint = {
                "goal": "Find the current rule",
                "progress": ["Reviewed the initial sources"],
                "verified_findings": [{"claim": "A final rule exists", "evidence": ["message_index:2"]}],
                "open_questions": ["Check implementation status"],
                "next_steps": ["Consult the regulator's final order"],
            }
            checkpoint_path = session_dir / f"{name}.checkpoint.json"
            checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")

            # Exercise argument parsing, named-session loading, factory wiring,
            # checkpoint restoration, one agent turn, and transcript persistence.
            script = r'''
import json
from unittest.mock import patch
import clu.run.factory as factory
import clu.run.__main__ as cli

class ControlledModel:
    def call(self, messages, **kwargs):
        first = messages[0].get("content", "") if messages else ""
        if "continuation checkpoint" in first:
            return {"role": "assistant", "content": json.dumps({
                "goal": "Find the current rule",
                "progress": ["Resumed and checked the open question"],
                "verified_findings": [],
                "open_questions": [],
                "next_steps": ["Continue source review"],
            }), "extra": {"cost_usd": 0.0}}
        contents = "\n".join(str(m.get("content", "")) for m in messages)
        assert "Durable task checkpoint (model-generated handoff" in contents
        assert "Check implementation status" in contents
        return {"role": "assistant", "content": "Resumed from the checkpoint; implementation status remains open. Next, consult the regulator's final order.", "extra": {"cost_usd": 0.0}}

class EndImmediately:
    def drain(self): return []
    def wait(self): return "/exit"

factory.build_model = lambda **kwargs: ControlledModel()
cli.StdinSteer = lambda **kwargs: EndImmediately()
args = cli.build_parser().parse_args([
    "Continue with the implementation-status question", "--interactive",
    "--session", "research-task", "--model-provider", "demo", "--schedule-root", "",
])
payload = cli.run_task_command(args, cli.build_display("plain", False))
print(json.dumps(payload))
'''
            env = os.environ.copy()
            env.pop("CLU_ROOT", None)
            env["PYTHONPATH"] = str(repo / "src")
            env["CLU_HOME"] = str(Path(cwd) / ".clu-home")
            completed = subprocess.run(
                [sys.executable, "-c", script], cwd=cwd, env=env,
                text=True, capture_output=True, timeout=10,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(completed.stdout.strip().splitlines()[-1])
            self.assertIn("checkpoint", payload["result"]["content"].lower())
            self.assertIn("implementation status", payload["result"]["content"].lower())
            saved_messages = [json.loads(line) for line in transcript.read_text().splitlines()]
            handoffs = [m for m in saved_messages if m.get("role") == "system" and "model-generated handoff" in m.get("content", "")]
            self.assertEqual(len(handoffs), 1)
            self.assertIn("Check implementation status", handoffs[0]["content"])
            updated_checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            self.assertIn("Resumed and checked the open question", updated_checkpoint["progress"])


if __name__ == "__main__":
    unittest.main()
