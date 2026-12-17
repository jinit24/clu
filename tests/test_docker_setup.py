from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DockerSetupTests(unittest.TestCase):
    def test_docker_setup_documents_local_agent_workflow(self):
        dockerfile = ROOT / "Dockerfile"
        dockerignore = ROOT / ".dockerignore"
        compose = ROOT / "docker-compose.yml"
        readme = ROOT / "README.md"

        self.assertTrue(dockerfile.exists())
        self.assertTrue(dockerignore.exists())
        self.assertTrue(compose.exists())

        dockerfile_text = dockerfile.read_text()
        self.assertIn("python:3.12-slim", dockerfile_text)
        self.assertIn("PYTHONPATH=/app/src", dockerfile_text)

        dockerignore_text = dockerignore.read_text()
        self.assertIn(".env", dockerignore_text)
        self.assertIn(".venv/", dockerignore_text)
        self.assertIn("evals/runs/", dockerignore_text)
        self.assertNotIn("evals/checkouts/", dockerignore_text)

        compose_text = compose.read_text()
        self.assertIn("env_file:", compose_text)
        self.assertIn(".:/app", compose_text)

        readme_text = readme.read_text()
        self.assertIn("docker compose run --rm clu", readme_text)
        self.assertIn("evals/golden", readme_text)

    def test_ci_runs_unit_tests_and_builds_docker_image(self):
        workflow = ROOT / ".github" / "workflows" / "ci.yml"

        self.assertTrue(workflow.exists())

        workflow_text = workflow.read_text()
        self.assertIn("actions/setup-python", workflow_text)
        self.assertIn("python -m unittest discover -s tests", workflow_text)
        self.assertIn("docker build", workflow_text)
        self.assertNotIn("swebench_cli", workflow_text)
        self.assertNotIn("run_demo_swebench", workflow_text)


if __name__ == "__main__":
    unittest.main()
