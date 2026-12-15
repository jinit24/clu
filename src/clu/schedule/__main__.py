from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

from clu.schedule.jobs import add_job, initial_next_run, load_jobs, parse_every, remove_job
from clu.schedule.tick import tick


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default="schedules")

    parser = argparse.ArgumentParser(description="Schedule Clu tasks.")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", parents=[common], help="Add a job")
    add.add_argument("--id", required=True)
    add.add_argument("--every", required=True, help="Interval such as 30m, 6h, or 1d")
    add.add_argument("--at", required=True, help="First run time as HH:MM in local time")
    add.add_argument("--cwd", required=True)
    add.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    add.add_argument("--model", default="gpt-6-luna")
    add.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    add.add_argument("--max-loops", type=int, default=5)
    add.add_argument("--max-cost", type=float, default=None, help="Stop after this USD spend (unlimited by default)")
    add.add_argument("task")

    sub.add_parser("list", parents=[common], help="List jobs")

    remove = sub.add_parser("remove", parents=[common], help="Remove a job")
    remove.add_argument("--id", required=True)

    tick_parser = sub.add_parser("tick", parents=[common], help="Run jobs that are due")
    tick_parser.add_argument("--now")

    run = sub.add_parser("run", parents=[common], help="Tick on an interval")
    run.add_argument("--poll", type=int, default=60)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        payload = _dispatch(args)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    if payload is not None:
        print(json.dumps(payload, indent=2))
    return 0


def _dispatch(args):
    if args.command == "add":
        return add_job(args.root, _job_from_args(args))
    if args.command == "list":
        return load_jobs(args.root)
    if args.command == "remove":
        return remove_job(args.root, args.id)
    if args.command == "tick":
        return tick(args.root, clock=_clock(args.now))
    if args.command == "run":
        _run_until_interrupted(args)
        return None
    raise ValueError(f"unknown command: {args.command}")


def _run_until_interrupted(args) -> None:
    clock = _clock(None)
    try:
        while True:
            print(json.dumps(tick(args.root, clock=clock), indent=2))
            time.sleep(args.poll)
    except KeyboardInterrupt:
        return


def _clock(now: str | None):
    if now is None:
        return lambda: datetime.now().astimezone()
    parsed = datetime.fromisoformat(now)
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return lambda: parsed


def _job_from_args(args) -> dict:
    return {
        "id": args.id,
        "task": args.task,
        "every_seconds": parse_every(args.every),
        "cwd": args.cwd,
        "model_provider": args.model_provider,
        "model": args.model,
        "api_key_env_var": args.api_key_env_var,
        "max_loops": args.max_loops,
        "max_cost": args.max_cost,
        "next_run_at": initial_next_run(args.at, datetime.now().astimezone()).isoformat(),
        "last_run_at": None,
        "last_status": None,
    }


if __name__ == "__main__":
    raise SystemExit(main())
