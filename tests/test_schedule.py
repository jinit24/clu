import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from clu.run.factory import build_agent
from clu.schedule.jobs import add_job, initial_next_run, load_jobs, parse_every
from clu.schedule.tick import tick
from clu.tools import ScheduleTool


NOW = datetime.fromisoformat("2026-10-14T15:00:00+05:30")


def done(cost_usd=0.0, loops=1, role="assistant", content="done"):
    return {
        "result": {"role": role, "content": content},
        "cost_usd": cost_usd,
        "loops": loops,
        "error": None,
    }


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "schedules"
        self.cwd = Path(self.tmp.name) / "work"
        self.cwd.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, **overrides):
        payload = {
            "id": "daily",
            "task": "write the note",
            "every_seconds": 86400,
            "cwd": str(self.cwd),
            "model_provider": "demo",
            "model": "gpt-4o-mini",
            "api_key_env_var": "OPENAI_API_KEY",
            "max_loops": 5,
            "max_cost": 1.0,
            "next_run_at": NOW.isoformat(),
            "last_run_at": None,
            "last_status": None,
        }
        payload.update(overrides)
        return payload

    def test_parse_every_accepts_seconds_minutes_hours_and_days(self):
        self.assertEqual(parse_every("45s"), 45)
        self.assertEqual(parse_every("30m"), 1800)
        self.assertEqual(parse_every("6h"), 21600)
        self.assertEqual(parse_every("1d"), 86400)
        with self.assertRaises(ValueError):
            parse_every("tuesday")

    def test_initial_next_run_is_later_today_or_tomorrow(self):
        later_today = initial_next_run("16:30", NOW)
        self.assertEqual(later_today, datetime.fromisoformat("2026-10-14T16:30:00+05:30"))

        tomorrow = initial_next_run("02:00", NOW)
        self.assertEqual(tomorrow, datetime.fromisoformat("2026-10-15T02:00:00+05:30"))

    def test_schedule_tool_saves_lists_and_removes_a_task(self):
        tool = ScheduleTool(root=self.root, cwd=str(self.cwd), model_provider="demo", clock=lambda: NOW)

        saved = tool.call({"action": "add", "id": "note", "every": "1d", "task": "write the note"})
        self.assertEqual(saved["task"], "write the note")
        self.assertEqual(saved["next_run_at"], (NOW + timedelta(days=1)).isoformat())
        self.assertEqual(tool.call({"action": "list"})["jobs"][0]["id"], "note")

        removed = tool.call({"action": "remove", "id": "note"})
        self.assertEqual(removed["id"], "note")
        self.assertEqual(tool.call({"action": "list"})["jobs"], [])
        self.assertIn("error", tool.call({"action": "add", "id": "note"}))

    def test_agent_gets_the_schedule_tool_by_default_and_can_disable_it(self):
        plain = build_agent(
            model_provider="demo",
            model="gpt-4o-mini",
            cwd=str(self.cwd),
            max_cost=1,
            max_loops=1,
        )
        scheduled = build_agent(
            model_provider="demo",
            model="gpt-4o-mini",
            cwd=str(self.cwd),
            max_cost=1,
            max_loops=1,
            schedule_root=str(self.root),
        )

        expected = {"bash", "repo_bug_map", "memory", "web_search", "web_fetch", "schedule", "subagent"}
        self.assertEqual(set(plain.tools), expected)
        self.assertEqual(set(scheduled.tools), expected)
        disabled = build_agent(model_provider="demo", model="gpt-4o-mini", cwd=str(self.cwd),
                               max_cost=1, max_loops=1, schedule_root=None)
        self.assertNotIn("schedule", disabled.tools)
        self.assertIn("repo_bug_map", disabled.tools)

    def test_schedule_tool_uses_explicit_first_run_time(self):
        tool = ScheduleTool(root=self.root, cwd=str(self.cwd), model_provider="demo", clock=lambda: NOW)
        saved = tool.call({"action": "add", "id": "scheduled", "every": "1d",
                           "at": "16:30", "task": "review changes"})
        self.assertEqual(saved["next_run_at"], "2026-10-14T16:30:00+05:30")

    def test_tick_runs_a_due_job_and_schedules_the_next_interval(self):
        add_job(self.root, self.job())
        seen = []

        def runner(job, task):
            seen.append((job["id"], task))
            return done(cost_usd=0.2, loops=2)

        result = tick(self.root, clock=lambda: NOW, runner=runner)

        self.assertEqual(
            seen,
            [("daily", "Scheduled job daily at 2026-10-14T15:00:00+05:30.\n\nwrite the note")],
        )
        self.assertEqual(result["ran"], [{"id": "daily", "status": "ok", "cost_usd": 0.2, "loops": 2}])
        self.assertEqual(result["skipped"], [])
        saved = load_jobs(self.root)[0]
        self.assertEqual(saved["last_status"], "ok")
        self.assertEqual(saved["next_run_at"], "2026-10-15T15:00:00+05:30")
        record = json.loads((self.root / "runs" / "daily.jsonl").read_text())
        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["result"]["content"], "done")

    def test_tick_leaves_a_future_job_alone(self):
        later = (NOW + timedelta(hours=1)).isoformat()
        add_job(self.root, self.job(next_run_at=later))
        calls = []
        result = tick(self.root, clock=lambda: NOW, runner=lambda job, task: calls.append(task) or done())

        self.assertEqual(calls, [])
        self.assertEqual(result["ran"], [])
        self.assertEqual(load_jobs(self.root)[0]["next_run_at"], later)

    def test_missed_days_run_once_and_jump_forward(self):
        stale = datetime.fromisoformat("2026-10-04T02:00:00+05:30")
        add_job(self.root, self.job(next_run_at=stale.isoformat()))
        calls = []
        tick(self.root, clock=lambda: NOW, runner=lambda job, task: calls.append(task) or done())

        self.assertEqual(len(calls), 1)
        self.assertEqual(load_jobs(self.root)[0]["next_run_at"], "2026-10-15T02:00:00+05:30")

    def test_demo_runner_completes_a_job_without_an_api_key(self):
        add_job(self.root, self.job())
        result = tick(self.root, clock=lambda: NOW)

        self.assertEqual(result["ran"][0]["status"], "ok")
        self.assertEqual(result["ran"][0]["cost_usd"], 0.0)
        self.assertGreaterEqual(result["ran"][0]["loops"], 1)

    def test_agent_exit_is_an_error_and_still_advances(self):
        add_job(self.root, self.job())
        result = tick(
            self.root,
            clock=lambda: NOW,
            runner=lambda job, task: done(role="exit", content="CostLimitExceeded"),
        )

        self.assertEqual(result["ran"][0]["status"], "error")
        self.assertEqual(load_jobs(self.root)[0]["next_run_at"], "2026-10-15T15:00:00+05:30")

    def test_live_lock_skips_and_a_dead_pid_is_taken(self):
        add_job(self.root, self.job())
        locks = self.root / "locks"
        locks.mkdir(parents=True)
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(self.stop_process, sleeper)
        (locks / "daily.pid").write_text(str(sleeper.pid))
        calls = []
        skipped = tick(self.root, clock=lambda: NOW, runner=lambda job, task: calls.append(1) or done())

        self.assertEqual(calls, [])
        self.assertEqual(skipped["skipped"], [{"id": "daily", "reason": "running"}])
        self.assertEqual(load_jobs(self.root)[0]["next_run_at"], NOW.isoformat())

        sleeper.kill()
        sleeper.wait()
        ran = tick(self.root, clock=lambda: NOW, runner=lambda job, task: calls.append(1) or done())
        self.assertEqual(ran["ran"][0]["status"], "ok")
        self.assertFalse((locks / "daily.pid").exists())

    def stop_process(self, process):
        if process.poll() is None:
            process.kill()
            process.wait()


class ScheduleCliTest(unittest.TestCase):
    def test_add_list_and_tick_use_the_demo_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "schedules"
            work = Path(tmp) / "work"
            work.mkdir()
            add = self.run_cli(
                "add",
                "--root",
                str(root),
                "--id",
                "hello",
                "--every",
                "1d",
                "--at",
                "00:00",
                "--cwd",
                str(work),
                "--model-provider",
                "demo",
                "say hi",
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            listed = self.run_cli("list", "--root", str(root))
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertEqual(json.loads(listed.stdout)[0]["id"], "hello")

            fired = self.run_cli(
                "tick",
                "--root",
                str(root),
                "--now",
                "2030-01-02T00:00:00+00:00",
            )
            self.assertEqual(fired.returncode, 0, fired.stderr)
            payload = json.loads(fired.stdout)
            self.assertEqual(payload["ran"][0]["id"], "hello")
            self.assertEqual(payload["ran"][0]["status"], "ok")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "clu.schedule", *args],
            env={"PYTHONPATH": "src"},
            text=True,
            capture_output=True,
        )




if __name__ == "__main__":
    unittest.main()
