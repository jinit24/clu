import tempfile
import unittest
from pathlib import Path

from clu.agents.base_agent import BaseAgent
from clu.evals.golden import list_tasks, reset_workspace, run_golden_suite, run_golden_task, run_verify
from clu.tools import BashTool

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "evals" / "golden"


class OffByOneModel:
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
                        "args": {
                            "command": "printf '%s\\n' 'def take_all(items):' '    return list(items)' > util.py"
                        },
                    }
                ],
                "extra": {"cost_usd": 0.0},
            }
        return {"role": "assistant", "content": "done", "extra": {"cost_usd": 0.0}}


class GoldenEvalTest(unittest.TestCase):
    def test_list_tasks_has_fifty(self):
        tasks = list_tasks(SUITE)
        self.assertEqual(len(tasks), 50)
        names = [task.name for task in tasks]
        self.assertEqual(names[0], "01_off_by_one_slice")
        self.assertEqual(names[-1], "50_sweep_hard_mini_service")

    def test_unfixed_fixtures_fail_verify(self):
        for task in list_tasks(SUITE):
            workspace = reset_workspace(task)
            result = run_verify(task, workspace)
            self.assertFalse(
                result["passed"],
                msg=f"{task.name} should fail before a fix; stdout={result['stdout']!r} stderr={result['stderr']!r}",
            )

    def test_run_golden_task_off_by_one(self):
        task = SUITE / "01_off_by_one_slice"
        workspace = reset_workspace(task)
        agent = BaseAgent(
            model=OffByOneModel(),
            tools=[BashTool(cwd=str(workspace))],
            max_cost=1.0,
        )
        result = run_golden_task(task, agent)
        self.assertTrue(result["passed"])

    def test_run_golden_suite_demo_writes_summary(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = run_golden_suite(
                suite_dir=SUITE,
                run_dir=tmpdir,
                model_provider="demo",
                max_loops=1,
            )
            self.assertEqual(result["summary"]["total"], 50)
            self.assertTrue(Path(result["summary_path"]).exists())


if __name__ == "__main__":
    unittest.main()
