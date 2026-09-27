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


if __name__ == "__main__":
    unittest.main()
