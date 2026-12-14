import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.perf import (
    JsonlRecorder,
    describe_model,
    load_events,
    render_report,
    time_tool,
    wrap_call,
)
from clu.perf.__main__ import main
from clu.run.factory import build_agent, build_model


class Widget:
    def __init__(self):
        self.context_window_tokens = 10
        self.on_output = None

    def call(self, messages, **kwargs):
        return {
            "role": "assistant",
            "content": "ok",
            "tool_calls": [{"name": "bash"}, {"name": "web_search"}],
            "extra": {
                "model": "gpt-6-luna",
                "usage": {
                    "input_tokens": 21,
                    "output_tokens": 4,
                    "output_tokens_details": {"reasoning_tokens": 15},
                },
            },
        }


class PerfRecordTest(unittest.TestCase):
    def test_model_call_records_the_fields_that_explain_its_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            recorder = JsonlRecorder(path, run="a1b2")
            widget = Widget()
            wrapped = wrap_call(widget, recorder, "model.call", describe_model)

            wrapped.on_output = "sink"
            result = wrapped.call([{"role": "user", "content": "hi"}])

            self.assertEqual(result["content"], "ok")
            self.assertEqual(wrapped.context_window_tokens, 10)
            self.assertEqual(wrapped.on_output, "sink")
            event = json.loads(path.read_text().strip())
            self.assertEqual(event["name"], "model.call")
            self.assertTrue(event["ok"])
            self.assertEqual(event["run"], "a1b2")
            self.assertEqual(event["pid"], os.getpid())
            self.assertGreaterEqual(event["ms"], 0)
            self.assertTrue(event["t"].endswith("Z"))
            self.assertEqual(
                event["attrs"],
                {
                    "model": "gpt-6-luna",
                    "messages": 1,
                    "input_chars": 35,
                    "input_tokens": 21,
                    "output_tokens": 4,
                    "reasoning_tokens": 15,
                    "output_chars": 2,
                    "tool_calls": ["bash", "web_search"],
                },
            )

    def test_failed_call_records_the_error_and_reraises(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            recorder = JsonlRecorder(path, run="a1b2")

            def boom():
                raise RuntimeError("nope")

            with self.assertRaises(RuntimeError):
                time_tool(recorder, "bash", {"command": "explode-now"}, boom)

            event = json.loads(path.read_text().strip())
            self.assertFalse(event["ok"])
            self.assertEqual(event["name"], "bash")
            self.assertNotIn("preview", event["attrs"])
            self.assertEqual(event["attrs"]["argument_count"], 1)
            self.assertEqual(event["attrs"]["error_type"], "RuntimeError")

    def test_a_log_write_failure_does_not_change_the_call_result(self):
        recorder = JsonlRecorder(Path("/no/such/dir/events.jsonl"), run="a1b2")
        blocked = Path("/no/such/dir")
        self.assertFalse(blocked.exists())

        result = time_tool(recorder, "bash", {"command": "true"}, lambda: {"exit_code": 0})

        self.assertEqual(result, {"exit_code": 0})
        self.assertFalse(blocked.exists())


class PerfReportTest(unittest.TestCase):
    def test_report_shows_where_time_went_the_slowest_calls_and_failures(self):
        events = [
            {
                "t": "2026-12-13T12:00:00Z",
                "name": "model.call",
                "ms": 8000,
                "ok": True,
                "run": "a1b2",
                "pid": 9,
                "attrs": {
                    "model": "gpt-6-luna",
                    "messages": 4,
                    "input_chars": 1000,
                    "reasoning_tokens": 500,
                    "tool_calls": ["bash"],
                },
            },
            {
                "t": "2026-12-13T12:00:08Z",
                "name": "bash",
                "ms": 2000,
                "ok": True,
                "run": "a1b2",
                "pid": 9,
                "attrs": {
                    "argument_count": 1,
                    "output_chars": 40,
                    "exit_code": 0,
                },
            },
            {
                "t": "2026-12-13T12:00:10Z",
                "name": "bash",
                "ms": 100,
                "ok": False,
                "run": "a1b2",
                "pid": 9,
                "attrs": {"argument_count": 1, "error_type": "TimeoutExpired"},
            },
        ]

        self.assertEqual(
            render_report(events),
            "\n".join(
                [
                    "Where the time went",
                    "model.call  count=1  total=8.0s  share=79%  median=8.0s  p95=8.0s",
                    "bash        count=2  total=2.1s  share=21%  median=1.1s  p95=2.0s",
                    "",
                    "Slowest calls",
                    "8.0s  model.call  run=a1b2 pid=9  model=gpt-6-luna messages=4 input_chars=1000 reasoning_tokens=500 tool_calls=bash",
                    "2.0s  bash        run=a1b2 pid=9  argument_count=1 exit_code=0 output_chars=40",
                    "100ms  bash        run=a1b2 pid=9  argument_count=1 error_type=TimeoutExpired",
                    "",
                    "Failures",
                    "100ms  bash        run=a1b2 pid=9  argument_count=1 error_type=TimeoutExpired",
                    "",
                ]
            ),
        )

    def test_report_command_reads_the_local_log_and_skips_a_corrupt_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            path.write_text(
                "not-json\n"
                + json.dumps(
                    {
                        "name": "bash",
                        "ms": 10,
                        "ok": True,
                        "run": "a1b2",
                        "pid": 3,
                        "attrs": {"preview": "true"},
                    }
                )
                + "\n"
            )

            self.assertEqual(len(load_events(path)), 1)
            with patch("sys.stdout") as stdout:
                code = main(["--dir", directory, "--run", "a1b2"])

            self.assertEqual(code, 0)
            written = "".join(call.args[0] for call in stdout.write.call_args_list)
            self.assertIn("Where the time went", written)
            self.assertIn("preview=true", written)


class PerfDefaultTest(unittest.TestCase):
    def test_agent_records_model_and_tool_calls_without_an_env_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {"CLU_PERF_DIR": directory, "CLU_PERF_RUN": "a1b2"}
            with patch.dict(os.environ, env, clear=False):
                model = build_model("demo", "gpt-6-luna")
                model.call([{"role": "user", "content": "hi"}])
                agent = build_agent(
                    model_provider="demo",
                    model="gpt-6-luna",
                    cwd=directory,
                    max_cost=1,
                    max_loops=1,
                    schedule_root=None,
                    enable_subagents=False,
                    enable_web=False,
                )
                agent.tool_registry.call("bash", {"command": "printf ok"})

            events = [json.loads(line) for line in Path(directory, "events.jsonl").read_text().splitlines()]
            self.assertEqual([event["name"] for event in events], ["model.call", "bash"])
            self.assertEqual(events[0]["attrs"]["messages"], 1)
            self.assertEqual(events[0]["attrs"]["input_chars"], 35)
            self.assertNotIn("preview", events[1]["attrs"])
            self.assertEqual(events[1]["attrs"]["argument_count"], 1)
            self.assertEqual(events[1]["attrs"]["exit_code"], 0)
            self.assertGreater(events[1]["attrs"]["output_chars"], 0)

    def test_clu_perf_zero_leaves_no_log(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {"CLU_PERF": "0", "CLU_PERF_DIR": directory, "CLU_PERF_RUN": "a1b2"}
            with patch.dict(os.environ, env, clear=False):
                model = build_model("demo", "gpt-6-luna")
                result = model.call([{"role": "user", "content": "hi"}])

            self.assertIn("Demo response", result["content"])
            self.assertFalse(Path(directory, "events.jsonl").exists())


if __name__ == "__main__":
    unittest.main()


def test_tool_events_are_namespaced_and_structured_failure_is_counted(tmp_path, monkeypatch):
    import json
    from clu.perf import JsonlRecorder, time_tool

    monkeypatch.setenv("CLU_PERF_RUN", "test-run")
    log = JsonlRecorder(tmp_path / "events.jsonl", "test-run")
    result = time_tool(log, "shell", {}, lambda: {"ok": False, "error": "failed"})
    assert result["ok"] is False
    event = json.loads((tmp_path / "events.jsonl").read_text().splitlines()[0])
    assert event["name"] == "shell"
    assert event["ok"] is False
