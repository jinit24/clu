import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class SwebenchCliTest(unittest.TestCase):
    def test_swebench_single_demo_writes_prediction_from_existing_checkout(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            repo = tmp_path / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "app.txt").write_text("content")
            subprocess.run(["git", "add", "app.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)

            instance_path = tmp_path / "instance.json"
            instance_path.write_text(
                json.dumps(
                    {
                        "instance_id": "repo__issue-1",
                        "repo": "owner/repo",
                        "problem_statement": "Fix app.txt.",
                    }
                )
            )
            predictions_path = tmp_path / "predictions.jsonl"

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clu.adapters.swebench_cli",
                    "--instance-json",
                    str(instance_path),
                    "--repo-dir",
                    str(repo),
                    "--predictions-path",
                    str(predictions_path),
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
            self.assertEqual(payload["prediction"]["instance_id"], "repo__issue-1")
            self.assertEqual(json.loads(predictions_path.read_text())["model_patch"], "")

    def test_swebench_single_can_prepare_checkout_from_instance(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            origin = tmp_path / "origin"
            origin.mkdir()
            subprocess.run(["git", "init"], cwd=origin, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=origin, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=origin, check=True)
            (origin / "app.txt").write_text("base")
            subprocess.run(["git", "add", "app.txt"], cwd=origin, check=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=origin, check=True, capture_output=True)
            base_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=origin, text=True).strip()

            instance_path = tmp_path / "instance.json"
            instance_path.write_text(
                json.dumps(
                    {
                        "instance_id": "repo__issue-1",
                        "repo": str(origin),
                        "base_commit": base_commit,
                        "problem_statement": "Fix app.txt.",
                    }
                )
            )
            predictions_path = tmp_path / "predictions.jsonl"

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clu.adapters.swebench_cli",
                    "--instance-json",
                    str(instance_path),
                    "--checkout-root",
                    str(tmp_path / "checkouts"),
                    "--predictions-path",
                    str(predictions_path),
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
            self.assertEqual(Path(payload["repo_dir"]).name, "repo__issue-1")
            self.assertTrue(predictions_path.exists())


if __name__ == "__main__":
    unittest.main()
