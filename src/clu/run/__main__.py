from __future__ import annotations

import argparse
import json

from clu.run.factory import build_agent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Clu locally.")
    parser.add_argument("task", help="Task for the agent to run")
    parser.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--max-loops", type=int, default=5)
    parser.add_argument("--max-cost", type=float, default=1.0)
    return parser


def run_task_command(args) -> dict:
    agent = build_agent(
        model_provider=args.model_provider,
        model=args.model,
        cwd=args.cwd,
        max_cost=args.max_cost,
        max_loops=args.max_loops,
        api_key_env_var=args.api_key_env_var,
    )
    result = agent.run(args.task)
    return {
        "result": result,
        "cost_usd": agent.cost_usd,
        "loops": agent.loop_count,
        "tool_calls": agent.tool_call_history,
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = run_task_command(args)

    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
