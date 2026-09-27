import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from clu.adapters.swebench import (
    build_swebench_task,
    collect_patch,
    checkout_repo,
    github_repo_url,
    prepare_swebench_checkout,
    run_swebench_instance,
    write_prediction,
)
from clu.agents.base_agent import BaseAgent
from clu.tools import BashTool


class FakeModel:
    def __init__(self):
        self.calls = 0

    def call(self, messages, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "name": "bash",
                        "args": {"command": "printf fixed > app.txt"},
                    }
                ],
                "extra": {"cost_usd": 0.0},
            }
        return {"role": "assistant", "content": "done", "extra": {"cost_usd": 0.0}}


class SwebenchAdapterTest(unittest.TestCase):
    def test_build_swebench_task_includes_instance_fields(self):
        task = build_swebench_task(
            {
                "instance_id": "repo__issue-1",
                "repo": "owner/repo",
                "problem_statement": "Fix the bug.",
            }
        )

        self.assertIn("repo__issue-1", task)
        self.assertIn("owner/repo", task)
        self.assertIn("Fix the bug.", task)

    def test_write_prediction_appends_swebench_jsonl(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "predictions.jsonl"

            write_prediction(
                path=path,
                instance_id="repo__issue-1",
                model_name_or_path="clu",
                model_patch="diff --git a/app.txt b/app.txt\n",
            )

            payload = json.loads(path.read_text())
            self.assertEqual(payload["instance_id"], "repo__issue-1")
            self.assertEqual(payload["model_name_or_path"], "clu")
            self.assertTrue(payload["model_patch"].startswith("diff --git"))

    def test_run_swebench_instance_collects_patch_and_prediction(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "app.txt").write_text("broken")
            subprocess.run(["git", "add", "app.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)

            predictions_path = Path(tmpdir) / "predictions.jsonl"
            agent = BaseAgent(model=FakeModel(), tools=[BashTool(cwd=str(repo))])
            result = run_swebench_instance(
                instance={
                    "instance_id": "repo__issue-1",
                    "repo": "owner/repo",
                    "problem_statement": "Fix app.txt.",
                },
                repo_dir=repo,
                agent=agent,
                predictions_path=predictions_path,
            )

            self.assertIn("+fixed", result["model_patch"])
            self.assertEqual(result["prediction"]["instance_id"], "repo__issue-1")
            self.assertEqual(json.loads(predictions_path.read_text())["model_patch"], result["model_patch"])

    def test_collect_patch_requires_git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaises(RuntimeError):
                collect_patch(Path(tmpdir))

    def test_github_repo_url_converts_repo_slug(self):
        self.assertEqual(
            github_repo_url("django/django"),
            "https://github.com/django/django.git",
        )
        self.assertEqual(github_repo_url("https://example.com/repo.git"), "https://example.com/repo.git")

    def test_checkout_repo_clones_local_repo_and_checks_out_commit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            origin = tmp_path / "origin"
            origin.mkdir()
            subprocess.run(["git", "init"], cwd=origin, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=origin, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=origin, check=True)
            (origin / "app.txt").write_text("v1")
            subprocess.run(["git", "add", "app.txt"], cwd=origin, check=True)
            subprocess.run(["git", "commit", "-m", "v1"], cwd=origin, check=True, capture_output=True)
            base_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=origin, text=True).strip()
            (origin / "app.txt").write_text("v2")
            subprocess.run(["git", "commit", "-am", "v2"], cwd=origin, check=True, capture_output=True)

            checkout = checkout_repo(str(origin), base_commit, tmp_path / "checkout")

            self.assertEqual(checkout, tmp_path / "checkout")
            self.assertEqual((checkout / "app.txt").read_text(), "v1")

    def test_prepare_swebench_checkout_uses_instance_repo_and_base_commit(self):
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

            checkout = prepare_swebench_checkout(
                {"repo": str(origin), "base_commit": base_commit},
                tmp_path / "worktrees",
            )

            self.assertEqual((checkout / "app.txt").read_text(), "base")


if __name__ == "__main__":
    unittest.main()
