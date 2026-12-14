import contextlib
import io
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path

from clu.sre.agent import _inspect_jsonl, observe, run_forever, _run_maintenance_agent


class SreObserverTests(unittest.TestCase):
    def test_inspection_detects_bad_json_failed_perf_and_crashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text('{broken\n{"ok":false}\n{"op":"crash"}\n')
            findings = []
            _inspect_jsonl(path, "performance", findings)
            _inspect_jsonl(path, "crash", findings)
            titles = [f["title"] for f in findings]
            self.assertIn("Malformed performance telemetry records", titles)
            self.assertIn("Failed performance events recorded", titles)
            self.assertIn("Crash records in crash telemetry", titles)

    def test_observe_journals_test_results_without_modifying_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "tests").mkdir(parents=True)
            (root / ".git").mkdir()
            state = Path(tmp) / "state"
            commands = []

            def runner(command, cwd):
                commands.append(command)
                if command[:2] == ["git", "status"]:
                    return {"returncode": 0, "stdout": "## main\n", "stderr": ""}
                return {"returncode": 1, "stdout": "", "stderr": "test failure"}

            result = observe(root, state, now=datetime(2026, 12, 15, tzinfo=timezone.utc), runner=runner)
            journal = Path(result["journal"]).read_text()
            self.assertEqual(result["finding_count"], 3)  # failed tests + both absent telemetry files
            self.assertIn("Check failed: focused tests", journal)
            self.assertIn("exit 1", journal)
            self.assertNotIn("test failure", journal)
            self.assertEqual(len(commands), 2)
            self.assertFalse((root / "tests" / "modified").exists())

    def test_maintenance_gate_is_off_by_default(self):
        findings = []
        _run_maintenance_agent(Path("."), Path("/tmp"), "run maintenance agent", findings)
        self.assertEqual(findings, [])

    def test_run_forever_retries_transient_observe_failure_with_bounded_backoff(self):
        calls = []
        sleeps = []
        stopped = {"value": False}

        def observe_once(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("sensitive details")
            return {"finding_count": 0}

        def fake_sleep(seconds):
            sleeps.append(seconds)
            stopped["value"] = True

        output = io.StringIO()
        with (
            patch("clu.sre.agent.observe", side_effect=observe_once),
            patch("clu.sre.agent.time.sleep", side_effect=fake_sleep),
            patch("clu.sre.agent.time.monotonic", side_effect=[0, 0, 0, 60]),
            contextlib.redirect_stdout(output),
        ):
            run_forever(".", ".", 60, stop=lambda: stopped["value"])
        lines = output.getvalue().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertIn("RuntimeError", lines[0])
        self.assertNotIn("sensitive details", lines[0])
        self.assertEqual(sleeps, [1])

    def test_run_forever_requires_reasonable_poll_interval(self):
        with self.assertRaises(ValueError):
            run_forever(".", ".", 10)


if __name__ == "__main__":
    unittest.main()
