from __future__ import annotations

import argparse
from pathlib import Path

from clu.perf import events_path, load_events, render_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize local Clu call timings.")
    parser.add_argument(
        "--dir",
        default=None,
        help="Directory containing events.jsonl (default: ~/.clu/perf, or CLU_PERF_DIR)",
    )
    parser.add_argument("--run", default=None, help="Limit the report to one run id")
    args = parser.parse_args(argv)
    path = events_path() if args.dir is None else Path(args.dir).expanduser() / "events.jsonl"
    events = load_events(path)
    if args.run is not None:
        events = [event for event in events if event.get("run") == args.run]
    print(render_report(events), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
