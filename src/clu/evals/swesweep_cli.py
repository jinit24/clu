from __future__ import annotations

import argparse
import json

from clu.agents.budget import parse_duration_seconds
from clu.evals.swesweep import (
    DEFAULT_CHECKOUT_ROOT,
    DEFAULT_SWESWEEP_ROOT,
    PYTHON_SMOKE_TASKS,
    generate_patch,
    list_tasks,
    load_task,
    resolve_swesweep_root,
    score_with_sweep,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Clu adapter for facebookresearch/SWE-sweep (host generate + Harbor score)."
    )
    parser.add_argument(
        "--swesweep-root",
        default=str(DEFAULT_SWESWEEP_ROOT),
        help="Clone of https://github.com/facebookresearch/swe-sweep",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_p = sub.add_parser("list", help="List SWE-sweep Harbor tasks")
    list_p.add_argument("--smoke", action="store_true", help="Only Python smoke allowlist")

    info_p = sub.add_parser("info", help="Show task.toml metadata")
    info_p.add_argument("task")

    gen_p = sub.add_parser("generate", help="Run Clu on a task checkout; write model.patch")
    gen_p.add_argument("task")
    gen_p.add_argument("--run-dir", required=True)
    gen_p.add_argument("--checkout-root", default=str(DEFAULT_CHECKOUT_ROOT))
    gen_p.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    gen_p.add_argument("--model", default="gpt-5.6-luna")
    gen_p.add_argument("--max-loops", type=int, default=200)
    gen_p.add_argument("--max-time", type=parse_duration_seconds,
                       help="Wall-clock limit (seconds, or 30s/5m/1h)")
    gen_p.add_argument("--subagent-max-loops", type=int,
                       help="Override the initial model turn cap for each subagent")
    gen_p.add_argument("--max-cost", type=float, default=10.0)
    gen_p.add_argument("--work-items", action="store_true",
                       help="Require work item acceptance before exporting model.patch")
    gen_p.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    gen_p.add_argument(
        "--enable-subagents",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Delegate independent module audits (default: on)",
    )

    score_p = sub.add_parser("score", help="Score a patch with official sweep eval (needs Docker)")
    score_p.add_argument("task")
    score_p.add_argument("patch")
    score_p.add_argument("--jobs-dir", default="evals/runs/swe-sweep-jobs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = resolve_swesweep_root(args.swesweep_root)

    if args.command == "list":
        tasks = list_tasks(root)
        if args.smoke:
            allow = set(PYTHON_SMOKE_TASKS)
            tasks = [t for t in tasks if t.name in allow]
        for task_dir in tasks:
            meta = load_task(task_dir)
            print(f"{meta['name']}\tbugs={meta['n_subtasks']}\t{meta['clone_url']}")
        return 0

    if args.command == "info":
        meta = load_task(root / "tasks" / args.task)
        print(
            json.dumps(
                {
                    "name": meta["name"],
                    "n_subtasks": meta["n_subtasks"],
                    "clone_url": meta["clone_url"],
                    "base_ref": meta["base_ref"],
                    "workdir": meta["container_workdir"],
                },
                indent=2,
            )
        )
        return 0

    if args.command == "generate":
        result = generate_patch(
            args.task,
            swesweep_root=root,
            checkout_root=args.checkout_root,
            run_dir=args.run_dir,
            model_provider=args.model_provider,
            model=args.model,
            max_loops=args.max_loops,
            max_time_seconds=args.max_time,
            subagent_max_loops=args.subagent_max_loops,
            max_cost=args.max_cost,
            api_key_env_var=args.api_key_env_var,
            enable_subagents=args.enable_subagents,
            enable_work_items=args.work_items,
        )
        print(json.dumps({k: result[k] for k in result if k != "agent_result"}, indent=2))
        return 0 if result.get("submission_ready", True) else 1

    if args.command == "score":
        result = score_with_sweep(
            args.task,
            args.patch,
            swesweep_root=root,
            jobs_dir=args.jobs_dir,
        )
        print(json.dumps(result, indent=2))
        return result["returncode"]

    raise AssertionError(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
