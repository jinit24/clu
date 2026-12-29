import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from clu.evals import swesweep


ROOT = Path(__file__).resolve().parents[1]
SWEEP = ROOT / "evals" / "swe-sweep"


@unittest.skipUnless(SWEEP.is_dir(), "evals/swe-sweep not cloned")
class SweSweepAdapterTest(unittest.TestCase):
    def test_list_includes_click(self):
        names = [t.name for t in swesweep.list_tasks(SWEEP)]
        self.assertIn("swe-sweep__click", names)
        self.assertGreaterEqual(len(names), 50)

    def test_load_click_metadata(self):
        meta = swesweep.load_task(SWEEP / "tasks" / "swe-sweep__click")
        self.assertEqual(meta["name"], "swe-sweep__click")
        self.assertGreaterEqual(meta["n_subtasks"], 1)
        self.assertIn("github.com", meta["clone_url"])
        self.assertTrue(meta["instruction"])

    def test_localize_instruction_rewrites_workdir(self):
        meta = swesweep.load_task(SWEEP / "tasks" / "swe-sweep__click")
        host = Path("/tmp/clu-click-checkout")
        text = swesweep.localize_instruction(
            meta["instruction"], meta["container_workdir"], host
        )
        self.assertIn(str(host), text)
        self.assertNotIn("`/click`", text)


class SweSweepUnitTest(unittest.TestCase):
    def test_collect_tracked_patch_ignores_untracked_editor_files(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.run(
                    ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                ).stdout

            git("init")
            source = repo / "module.py"
            source.write_text("value = 0\n")
            git("add", "module.py")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-m", "baseline")
            git("tag", "baseline")
            source.write_text("value = 1\n")
            scratch = repo / "editor-tmp"
            scratch.touch(mode=0)
            try:
                patch = swesweep.collect_patch(repo, include_untracked=False)
            finally:
                scratch.chmod(0o600)

            self.assertIn("+value = 1", patch)
            self.assertNotIn("editor-tmp", patch)
            self.assertEqual(git("diff", "--cached"), "")

    def test_localized_instruction_requests_contract_evidence(self):
        text = swesweep.localize_instruction("Inspect the repository.", "/repo", Path("/tmp/repo"))
        self.assertIn("Investigation notes", text)
        self.assertIn("public docs/API contracts", text)
        self.assertIn("focused tests or a small probe", text)

    def test_missing_root_raises(self):
        with self.assertRaises(FileNotFoundError):
            swesweep.resolve_swesweep_root("/tmp/clu-no-such-swe-sweep")


if __name__ == "__main__":
    unittest.main()
