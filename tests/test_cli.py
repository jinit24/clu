import json
from pathlib import Path
import subprocess
import sys
import unittest


class CliTest(unittest.TestCase):
    def _env(self, cwd: Path | None = None, **extra) -> dict:
        from tempfile import TemporaryDirectory
        # Mailbox state lives under CLU_HOME; keep CLI tests off the real home dir.
        home = getattr(self, "_clu_home", None)
        if home is None:
            self._clu_home_dir = TemporaryDirectory()
            self.addCleanup(self._clu_home_dir.cleanup)
            self._clu_home = self._clu_home_dir.name
            home = self._clu_home
        env = {
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "CLU_HOME": home,
            **extra,
        }
        return env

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
                "2",
                "--display",
                "plain",
                "--no-interactive",
            ],
            env=self._env(),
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
            for extra in ([], ["--resume-file"]):
                result = subprocess.run(
                    [
                        sys.executable, "-m", "clu.run", "say hi",
                        "--model-provider", "demo", "--interactive",
                        "--session-file", str(session), *extra,
                    ],
                    input="", env=self._env(), text=True,
                    capture_output=True, timeout=5,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"Session file: {session.resolve()}", result.stderr)
                self.assertIn("Resume later with: python -m clu.run --interactive", result.stderr)
            messages = [json.loads(line) for line in session.read_text().splitlines()]
            self.assertGreaterEqual(len(messages), 3)
            self.assertEqual(messages[0]["role"], "system")
            self.assertEqual(messages[-1]["role"], "assistant")

    def test_named_repo_session_is_created_listed_and_resumed(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as directory:
            env = self._env(PYTHONPATH=str(Path.cwd() / "src"))
            first = subprocess.run(
                [sys.executable, "-m", "clu.run", "say hello world", "--model-provider", "demo", "--interactive"],
                input="", env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            name = next(line.split(": ", 1)[1].split(" ", 1)[0] for line in first.stderr.splitlines() if line.startswith("Session:"))
            restore_command = next(line for line in first.stderr.splitlines() if line.startswith("Restore with:"))
            self.assertIn("clu --interactive --session ", restore_command)
            self.assertNotIn("Restore with: clu --session ", restore_command)
            stored = Path(directory) / ".clu" / "sessions" / f"{name}.jsonl"
            self.assertTrue(stored.is_file())
            listing = subprocess.run(
                [sys.executable, "-m", "clu.run", "unused", "--list-sessions"],
                env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(listing.returncode, 0, listing.stderr)
            self.assertIn(name, listing.stdout)
            resumed = subprocess.run(
                [sys.executable, "-m", "clu.run", "follow up", "--model-provider", "demo", "--interactive", "--session", name],
                input="", env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            messages = [json.loads(line) for line in stored.read_text().splitlines()]
            self.assertTrue(any(m.get("content") == "follow up" for m in messages))

    def test_resume_session_query_uses_existing_session_with_default_interactive(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as directory:
            env = self._env(PYTHONPATH=str(Path.cwd() / "src"))
            first = subprocess.run(
                [sys.executable, "-m", "clu.run", "resume needle", "--model-provider", "demo", "--interactive"],
                input="", env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            name = next(line.split(": ", 1)[1].split(" ", 1)[0] for line in first.stderr.splitlines() if line.startswith("Session:"))
            session_file = Path(directory) / ".clu" / "sessions" / f"{name}.jsonl"
            before = session_file.read_text()

            resumed = subprocess.run(
                [sys.executable, "-m", "clu.run", "--resume-session", "resume needle", "--model-provider", "demo"],
                input="", env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertNotIn("Session: resume-needle-", resumed.stderr)
            self.assertEqual(len(list((Path(directory) / ".clu" / "sessions").glob("*.jsonl"))), 1)
            self.assertIn("resume needle", session_file.read_text())
            self.assertEqual(session_file.read_text(), before)
            self.assertIn("Resumed request", resumed.stdout)

    def test_resume_latest_uses_existing_session_with_default_interactive(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as directory:
            env = self._env(PYTHONPATH=str(Path.cwd() / "src"))
            first = subprocess.run(
                [sys.executable, "-m", "clu.run", "latest needle", "--model-provider", "demo", "--interactive"],
                input="", env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            name = next(line.split(": ", 1)[1].split(" ", 1)[0] for line in first.stderr.splitlines() if line.startswith("Session:"))
            session_file = Path(directory) / ".clu" / "sessions" / f"{name}.jsonl"
            before = session_file.read_text()

            resumed = subprocess.run(
                [sys.executable, "-m", "clu.run", "--resume-latest", "--model-provider", "demo"],
                input="", env=env, text=True, capture_output=True, timeout=5, cwd=directory,
            )
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertEqual(len(list((Path(directory) / ".clu" / "sessions").glob("*.jsonl"))), 1)
            self.assertEqual(session_file.read_text(), before)
            self.assertIn("Resumed request", resumed.stdout)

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
                "--display",
                "plain",
            ],
            input="",
            env=self._env(),
            text=True,
            capture_output=True,
            timeout=5,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("Demo response", payload["result"]["content"])
        # Auto chooses Quick for a greeting and accepts a complete tool-free reply.
        self.assertEqual(payload["loops"], 1)


if __name__ == "__main__":
    unittest.main()
