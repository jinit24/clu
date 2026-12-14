from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from clu.sre.agent import DEFAULT_INTERVAL, interactive_chat, observe, run_forever


def main(argv=None):
    parser = argparse.ArgumentParser(description="Clu observe-only SRE watcher")
    parser.add_argument("command", choices=("once", "run", "chat"), nargs="?", default="once")
    parser.add_argument("--root", default=".", help="Clu checkout to observe")
    parser.add_argument("--state", default="~/.clu/sre", help="Local durable state directory")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL, help="Seconds between checks (minimum 60)")
    parser.add_argument("--maintenance-agent", action="store_true", help="Enable bounded autonomous agent turn after each check")
    parser.add_argument("--resume", help="Resume an existing chat session name")
    parser.add_argument("--list-sessions", action="store_true", help="List recent saved interactive sessions")
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    state = Path(args.state).expanduser()
    if not root.is_dir():
        parser.error(f"repository does not exist: {root}")
    try:
        if args.command == "once":
            print(json.dumps(observe(root, state), indent=2))
        elif args.command == "chat":
            if args.list_sessions:
                from clu.context.sessions import SessionStore
                for name, summary in SessionStore(state / "chat-sessions").list():
                    print(f"{name}\t{summary}")
            else:
                interactive_chat(root, state, resume=args.resume)
        else:
            run_forever(root, state, args.interval, run_agent=args.maintenance_agent)
    except KeyboardInterrupt:
        return 0
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
