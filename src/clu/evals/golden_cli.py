from __future__ import annotations

import argparse
import json

from clu.evals.golden import run_golden_suite


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run local golden eval tasks.")
    parser.add_argument("--suite", default="evals/golden")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    parser.add_argument("--max-loops", type=int, default=30)
    parser.add_argument("--max-cost", type=float, default=0.75)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = run_golden_suite(
        suite_dir=args.suite,
        run_dir=args.run_dir,
        model_provider=args.model_provider,
        model=args.model,
        max_loops=args.max_loops,
        max_cost=args.max_cost,
        api_key_env_var=args.api_key_env_var,
    )
    print(json.dumps(result["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
