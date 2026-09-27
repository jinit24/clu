from __future__ import annotations

import argparse
import json
from pathlib import Path

from clu.adapters.swebench import prepare_swebench_checkout, run_swebench_instance
from clu.run.factory import build_agent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Clu on one SWE-bench instance.")
    parser.add_argument("--instance-json", required=True)
    repo_group = parser.add_mutually_exclusive_group(required=True)
    repo_group.add_argument("--repo-dir")
    repo_group.add_argument("--checkout-root")
    parser.add_argument("--predictions-path", default=None)
    parser.add_argument("--model-name-or-path", default="clu")
    parser.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    parser.add_argument("--max-loops", type=int, default=5)
    parser.add_argument("--max-cost", type=float, default=1.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    instance = json.loads(Path(args.instance_json).read_text())
    repo_dir = (
        Path(args.repo_dir)
        if args.repo_dir
        else prepare_swebench_checkout(instance, args.checkout_root)
    )

    agent = build_agent(
        model_provider=args.model_provider,
        model=args.model,
        cwd=str(repo_dir),
        max_cost=args.max_cost,
        max_loops=args.max_loops,
        api_key_env_var=args.api_key_env_var,
    )
    result = run_swebench_instance(
        instance=instance,
        repo_dir=repo_dir,
        agent=agent,
        predictions_path=args.predictions_path,
        model_name_or_path=args.model_name_or_path,
    )

    print(
        json.dumps(
            {
                "agent_result": result["agent_result"],
                "prediction": result["prediction"],
                "cost_usd": agent.cost_usd,
                "loops": agent.loop_count,
                "tool_calls": agent.tool_call_history,
                "repo_dir": str(repo_dir),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
