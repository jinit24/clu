"""Generate a static HTML website for a repository bug map."""
from __future__ import annotations

import argparse
from pathlib import Path

from clu.agents.repo_bug_map_web import render_repo_bug_map
from clu.tools.repo_bug_map import RepoBugMapTool


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a human-readable HTML repository bug map.")
    parser.add_argument("root", nargs="?", default=".", help="Repository root to map")
    parser.add_argument("--output", "-o", default="repo-bug-map.html", help="HTML output path")
    parser.add_argument("--include-evals", action="store_true", help="Include eval trees and checkouts in the scan")
    args = parser.parse_args(argv)
    result = RepoBugMapTool(cwd=args.root).call({"include_evals": args.include_evals})
    if "error" in result:
        parser.error(result["error"])
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_repo_bug_map(result["repository_bug_map"]), encoding="utf-8")
    print(f"Repository bug map written to {output}")
    print("Open this file in a browser to view the map.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
