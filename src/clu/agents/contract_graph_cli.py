"""Command-line interface for repository contract graph creation and checks."""
from __future__ import annotations
import argparse
from pathlib import Path
import sys
import json
from clu.agents.contract_graph import (
    TERMINAL_VERDICTS,
    add_contract_proposals,
    build_contract_graph,
    discover_contract_proposals,
    graph_summary,
    hunt_closure_problems,
    hunt_is_closed,
    hunt_open_ids,
    load_contract_graph,
    save_contract_graph,
    set_contract_verdict,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or inspect a provisional repository business-contract graph.")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="Index repository evidence and create a reviewable starter graph")
    build.add_argument("root", nargs="?", default=".")
    build.add_argument("--task", default="")
    build.add_argument("--output")
    discover = sub.add_parser("discover", help="Review repository text and create source-cited, unaccepted contract proposals")
    discover.add_argument("root", nargs="?", default=".")
    discover.add_argument("--task", default="")
    discover.add_argument("--output", help="Proposal report path (default: stdout)")
    discover.add_argument("--graph", help="Optionally add proposals to this graph without accepting them")
    discover.add_argument("--max-files", type=int, default=80)
    check = sub.add_parser("check", help="Validate graph structure and evidence references")
    check.add_argument("graph", nargs="?", default=".clu/contract-graph.json")
    show = sub.add_parser("show", help="Summarize a graph")
    show.add_argument("graph", nargs="?", default=".clu/contract-graph.json")
    verdict = sub.add_parser("verdict", help="Record a hunt verdict on one cited contract (does not accept it)")
    verdict.add_argument("graph", nargs="?", default=".clu/contract-graph.json")
    verdict.add_argument("--id", required=True)
    verdict.add_argument("--verdict", required=True, choices=sorted(TERMINAL_VERDICTS))
    verdict.add_argument("--note", default="")
    closure = sub.add_parser("closure", help="Report whether cited contracts all have hunt verdicts")
    closure.add_argument("graph", nargs="?", default=".clu/contract-graph.json")
    closure.add_argument("--min-contracts", type=int, default=3)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            report = build_contract_graph(args.root, task=args.task, output=args.output)
            print(f"{'Created' if report.created else 'Preserved existing'} {report.path}")
            print(graph_summary(report.graph))
            if report.created:
                print("Review and replace proposed statements with source-backed expectations; do not treat generated claims as accepted business rules.")
        elif args.command == "discover":
            report = discover_contract_proposals(args.root, task=args.task, max_files=args.max_files)
            if args.graph:
                graph_path = Path(args.graph)
                graph = load_contract_graph(graph_path)
                updated = add_contract_proposals(graph, report["proposals"])
                save_contract_graph(graph_path, updated)
                print(f"Added/retained {len(report['proposals'])} proposals in {graph_path}; none accepted.")
            payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
            if args.output:
                Path(args.output).write_text(payload, encoding="utf-8")
                print(f"Wrote proposal report to {args.output}")
            else:
                print(payload, end="")
            print(f"Inspected {len(report['files_inspected'])}/{report['files_considered']} files; {len(report['proposals'])} proposed; truncated={report['truncated']}", file=sys.stderr)
            return 0
        elif args.command == "verdict":
            graph_path = Path(args.graph)
            updated = set_contract_verdict(
                load_contract_graph(graph_path),
                args.id,
                args.verdict,
                note=args.note,
            )
            save_contract_graph(graph_path, updated)
            print(graph_summary(updated))
        elif args.command == "closure":
            graph = load_contract_graph(args.graph)
            open_ids = hunt_open_ids(graph)
            closed = hunt_is_closed(graph, min_contracts=args.min_contracts)
            print(graph_summary(graph))
            print(f"closed={closed}")
            problems = hunt_closure_problems(graph, min_contracts=args.min_contracts)
            if problems:
                print("problems: " + ", ".join(problems))
            if open_ids:
                print("open:")
                for contract_id in open_ids:
                    print(f"- {contract_id}")
            return 0 if closed else 1
        else:
            graph = load_contract_graph(args.graph)
            if args.command == "check":
                print(f"Valid: {args.graph}")
            else:
                print(graph_summary(graph))
                for contract in graph["contracts"]:
                    verdict = contract.get("verdict", "open")
                    print(
                        f"- [{contract['status']}/{contract['confidence']}/{verdict}] "
                        f"{contract['id']}: {contract['statement']}"
                    )
        return 0
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
