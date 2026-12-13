import json
import subprocess
import sys
import unittest


class CliTest(unittest.TestCase):
    def test_demo_model_cli_runs_without_api_key(self):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "clu.run",
                "say hi",
                "--model-provider",
                "demo",
                "--max-loops",
                "1",
            ],
            env={"PYTHONPATH": "src"},
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["result"]["role"], "assistant")
        self.assertEqual(payload["cost_usd"], 0.0)

    def test_interactive_session_file_can_be_resumed(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as directory:
            session = Path(directory) / "session.jsonl"
            for extra in ([], ["--resume"]):
                result = subprocess.run(
                    [
                        sys.executable, "-m", "clu.run", "say hi",
                        "--model-provider", "demo", "--interactive",
                        "--session-file", str(session), *extra,
                    ],
                    input="", env={"PYTHONPATH": "src"}, text=True,
                    capture_output=True, timeout=5,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"Session file: {session.resolve()}", result.stderr)
                self.assertIn("Resume later with: python -m clu.run --interactive", result.stderr)
            messages = [json.loads(line) for line in session.read_text().splitlines()]
            self.assertGreaterEqual(len(messages), 5)
            self.assertEqual(messages[0]["role"], "system")
            self.assertEqual(messages[-1]["role"], "assistant")

    def test_interactive_demo_answers_then_stops_on_eof(self):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "clu.run",
                "say hi",
                "--model-provider",
                "demo",
                "--interactive",
                "--max-loops",
                "2",
            ],
            input="",
            env={"PYTHONPATH": "src"},
            text=True,
            capture_output=True,
            timeout=5,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("Demo response", payload["result"]["content"])
        self.assertEqual(payload["loops"], 1)


if __name__ == "__main__":
    unittest.main()
