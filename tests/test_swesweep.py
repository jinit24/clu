import unittest
from pathlib import Path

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
    def test_localized_instruction_requires_business_contract_audit(self):
        text = swesweep.localize_instruction("Inspect the repository.", "/repo", Path("/tmp/repo"))
        self.assertIn("Required contract-first investigation", text)
        self.assertIn("behavioral contract ledger", text)
        self.assertIn("Required completion gate", text)
        self.assertIn("not the definition of correctness", text)

    def test_missing_root_raises(self):
        with self.assertRaises(FileNotFoundError):
            swesweep.resolve_swesweep_root("/tmp/clu-no-such-swe-sweep")


if __name__ == "__main__":
    unittest.main()
