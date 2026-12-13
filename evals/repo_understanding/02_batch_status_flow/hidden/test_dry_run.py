import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import app.batch as batch_module
from app.cli import build_parser, main
from app.queue import JobQueue


class DryRunTests(unittest.TestCase):
    def test_documentation_mentions_dry_run(self):
        self.assertIn("--dry-run", Path("README.md").read_text())

    def test_parser_has_dry_run_flag(self):
        args = build_parser().parse_args(["batch", "jobs.txt", "--dry-run"])
        self.assertTrue(args.dry_run)

    def test_dry_run_calculates_without_dispatch_or_queue_mutation(self):
        queue = JobQueue(["one", "two"])
        queue.pop = lambda: self.fail("dry-run popped a job")
        queue.complete = lambda job: self.fail("dry-run completed a job")
        old_dispatch = batch_module.dispatch
        batch_module.dispatch = lambda job: self.fail("dry-run dispatched a job")
        try:
            self.assertEqual(batch_module.process_batch(queue, dry_run=True), ["would-run:one", "would-run:two"])
            self.assertEqual(queue.pending, ["one", "two"])
            self.assertEqual(queue.completed, [])
        finally:
            batch_module.dispatch = old_dispatch

    def test_cli_flag_is_wired_into_batch_processor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.txt"
            path.write_text("one\ntwo\n")
            self.assertEqual(main(["batch", str(path), "--dry-run"]), ["would-run:one", "would-run:two"])

    def test_ordinary_mode_still_dispatches(self):
        queue = JobQueue(["one"])
        self.assertEqual(batch_module.process_batch(queue), ["done:one"])
        self.assertEqual(queue.completed, ["one"])


if __name__ == "__main__":
    unittest.main()
