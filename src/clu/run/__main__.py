from __future__ import annotations

import argparse
import shlex
import os
import sys

from clu.agents.budget import parse_duration_seconds
from clu.agents.interactive import InteractiveAgent, StdinSteer
from clu.context import JsonlContext
from clu.context.sessions import SessionStore
from clu.context.checkpoints import CheckpointStore
from clu.run.display import PlainDisplay, TerminalDisplay, attach_display
from clu.run.factory import build_agent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Clu locally.", allow_abbrev=False)
    parser.add_argument("task", nargs="?", default=None, help="Task for the agent to run (omit to start an interactive session)")
    parser.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--mcp-config", default=None, help="JSON MCP stdio server config (or set CLU_MCP_CONFIG); servers execute with your OS permissions")
    parser.add_argument("--max-loops", type=int, default=None, help="One-shot model call cap (5, or 40 for Deep)")
    parser.add_argument("--effort", choices=["auto", "quick", "normal", "deep"], default="auto",
                        help="Choose how much work and verification the task needs")
    parser.add_argument("--subagent-max-loops", type=int,
                        help="Override the initial model turn cap for each subagent")
    parser.add_argument("--work-items", action="store_true",
                        help="Track and require acceptance of work items (one-shot only)")
    parser.add_argument("--max-cost", type=float, default=None, help="Stop after this USD spend (unlimited by default)")
    parser.add_argument(
        "--max-time",
        default=None,
        help="Stop after this wall-clock duration (seconds, or 30s/5m/1h)",
    )
    parser.add_argument(
        "--spend-budget",
        action="store_true",
        help="Keep working until --max-cost and/or --max-time is exhausted instead of stopping at the first answer",
    )
    parser.add_argument(
        "--adversarial-pairs",
        action="store_true",
        help="Opt in: main agent verifies; launch challenger+skeptic pairs via subagent start_pair (separate prompts)",
    )
    parser.add_argument("--schedule-root", default="schedules", help="Directory for scheduled jobs (default: ./schedules); set empty to disable scheduling")
    parser.add_argument("--session-file", default=None, help="Persist conversation messages as JSONL (advanced; use --session for named repo-local sessions)")
    parser.add_argument("--session", default=None, help="Resume a named session stored under .clu/sessions")
    parser.add_argument("--list-sessions", action="store_true", help="List saved repo-local sessions and exit")
    parser.add_argument("--version", action="version", version="clu 0.1.0")
    parser.add_argument("--search-sessions", metavar="QUERY", help="Search saved session names and summaries")
    parser.add_argument("--resume-latest", action="store_true", help="Resume the most recently updated session")
    parser.add_argument("--resume-session", "--resume", nargs="?", const="", dest="resume_session", metavar="QUERY", help="Find and resume a saved named session")
    parser.add_argument("--resume-file", dest="resume_file", action="store_true", help="Resume history from --session-file")
    parser.add_argument("--fresh", action="store_true", help="With no task, start a fresh interactive conversation")
    parser.add_argument("--debug", action="store_true")
    interactive = parser.add_mutually_exclusive_group()
    interactive.add_argument(
        "--interactive",
        dest="interactive",
        action="store_true",
        help="Keep the session open until /exit or end of input (default). --max-loops does not apply.",
    )
    interactive.add_argument(
        "--no-interactive",
        dest="interactive",
        action="store_false",
        help="Run one task and exit without waiting for follow-up input.",
    )
    parser.set_defaults(interactive=True)
    parser.add_argument("--display", choices=["plain", "terminal"], default="terminal", help="Output format (plain is JSON for scripts)")
    parser.add_argument("--verbosity", choices=["quiet", "normal", "verbose"], default="normal", help="Terminal output detail; default hides routine chatter")
    parser.add_argument(
        "--expand",
        action="store_true",
        help="With --display terminal, print context and tool output instead of one-line steps.",
    )
    return parser


def build_display(name: str, expand: bool, stream=None, verbosity: str = "normal", *, interactive=False):
    stream = stream or sys.stdout
    if name == "plain":
        return PlainDisplay(stream)
    if interactive:
        from clu.run.timeline import TimelineDisplay
        return TimelineDisplay(stream, expand=expand, verbosity=verbosity)
    return TerminalDisplay(stream, expand=expand, verbosity=verbosity)


def run_task_command(args, display) -> dict:
    if args.list_sessions or args.search_sessions is not None:
        sessions = SessionStore().list()
        if args.search_sessions is not None:
            query = args.search_sessions.lower()
            sessions = [(name, summary) for name, summary in sessions if query in name.lower() or query in summary.lower()]
        for name, summary in sessions:
            print(f"{name}\t{summary}")
        return {"result": {"role": "exit", "content": "SessionList"}, "cost_usd": 0, "loops": 0, "tool_calls": [], "turns_shown": True}
    if args.resume_session is not None and not args.session:
        matches = SessionStore().list()
        query = args.resume_session.strip().lower()
        if query:
            matches = [(n, s) for n, s in matches if query in n.lower() or query in s.lower()]
        if not matches:
            raise ValueError("No matching saved sessions; try `clu --list-sessions`")
        if len(matches) == 1:
            args.session = matches[0][0]
        else:
            for i, (name, summary) in enumerate(matches, 1):
                print(f"{i}. {name} — {summary}")
            if not sys.stdin.isatty():
                raise ValueError("Multiple sessions match; pass a search query or run `clu --resume-session` in a terminal to choose")
            while True:
                choice = input("Resume which session? (number, or q to cancel) ").strip()
                if choice.lower() in {"q", "quit", "exit"}:
                    return {"result": {"role": "exit", "content": "Cancelled"}, "cost_usd": 0, "loops": 0, "tool_calls": [], "turns_shown": True}
                if choice.isdigit() and 1 <= int(choice) <= len(matches):
                    args.session = matches[int(choice) - 1][0]
                    break
        args.interactive = True
        args.task = ""
    if args.resume_latest:
        sessions = SessionStore().list()
        if not sessions:
            raise ValueError("No saved Clu sessions found in this directory")
        args.session = sessions[0][0]
        args.interactive = True
        if args.task is None:
            args.task = ""
    if args.task is None:
        args.task = ""
    if getattr(args, "work_items", False) and args.interactive:
        raise ValueError("--work-items requires --no-interactive")
    if args.session and args.session_file:
        raise ValueError("Use either --session or --session-file, not both")
    if args.session and not args.interactive:
        raise ValueError("--session is available only with --interactive")
    if args.resume_file and not args.interactive:
        raise ValueError("--resume is available only with --interactive")
    if args.session_file and not args.interactive:
        raise ValueError("--session-file is available only with --interactive")
    if args.resume_file and not args.session_file:
        raise ValueError("--resume requires --session-file")
    store = SessionStore()
    session_name = None
    timeline_tty = hasattr(display, "show_session") and getattr(display, "_tty", False)
    if args.session:
        context = store.open(args.session)
        session_name = args.session
    elif args.interactive and not args.session_file:
        session_name, context = store.create(args.task)
        if timeline_tty:
            display.show_session(session_name)
        else:
            print(f"Session: {session_name} (saved in {store.directory})", file=sys.stderr, flush=True)
            print(f"Restore with: clu --interactive --session {shlex.quote(session_name)}", file=sys.stderr, flush=True)
    else:
        context = JsonlContext(args.session_file, resume=args.resume_file) if args.session_file else None
    if context is not None and session_name is None:
        session_path = str(context.path.resolve())
        if timeline_tty:
            display.show_session(context.path.name)
        else:
            print(f"Session file: {session_path}", file=sys.stderr, flush=True)
            print(
                f"Resume later with: python -m clu.run --interactive --session-file {shlex.quote(session_path)} --resume-file",
                file=sys.stderr, flush=True,
            )
    agent_kwargs = {"context": context} if context is not None else {}
    if args.interactive and context is not None:
        agent_kwargs["checkpoint_store"] = CheckpointStore(context.path)
    if args.interactive:
        agent_kwargs["agent_cls"] = InteractiveAgent
    max_time_seconds = None
    if getattr(args, "max_time", None):
        max_time_seconds = parse_duration_seconds(args.max_time)
    if args.spend_budget and args.max_cost is None and max_time_seconds is None:
        raise ValueError("--spend-budget requires --max-cost and/or --max-time")
    from clu.agents.effort import select_effort

    effort = "normal" if args.spend_budget and args.effort == "auto" else args.effort
    max_loops = args.max_loops
    if max_loops is None:
        max_loops = 40 if select_effort(args.task or "", effort) == "deep" else 5
    agent = build_agent(
        model_provider=args.model_provider,
        model=args.model,
        cwd=args.cwd,
        mcp_config=args.mcp_config or os.environ.get("CLU_MCP_CONFIG"),
        max_cost=args.max_cost,
        max_loops=max_loops,
        subagent_max_loops=args.subagent_max_loops,
        max_time_seconds=max_time_seconds,
        spend_budget=bool(args.spend_budget),
        adversarial_pairs=bool(args.adversarial_pairs),
        enable_work_items=getattr(args, "work_items", False),
        api_key_env_var=args.api_key_env_var,
        schedule_root=args.schedule_root or None,
        debug=args.debug,
        **agent_kwargs,
    )
    agent.effort_preference = effort
    attach_display(agent, display)
    if context is not None and hasattr(display, "bind_session"):
        display.bind_session(context.path, resume=bool(context.messages()))
    if context is not None:
        agent.resume_command = (
            f"clu --session {shlex.quote(session_name)}" if session_name
            else f"clu --interactive --session-file {shlex.quote(str(context.path.resolve()))} --resume-file"
        )
    shown = {"turns": 0}

    def on_result(result) -> None:
        if args.display != "terminal":
            return
        shown["turns"] += 1
        display.on_turn_result(
            result,
            cost_usd=agent.cost_usd,
            loops=agent.loop_count,
            tool_calls=agent.tool_call_history,
        )

    if args.interactive:
        steer_kwargs = {}
        if args.display == "terminal":
            steer_kwargs["display"] = display
            # Keep before_wait for plain/legacy callers; terminal uses display.
            steer_kwargs["before_wait"] = display.prompt_steer
        source = StdinSteer(local_command=getattr(agent, "run_local_command", None), **steer_kwargs)
        try:
            result = agent.run(args.task, source=source, on_result=on_result)
        finally:
            if hasattr(source, "close"):
                source.close()
    else:
        result = agent.run(args.task)
    return {
        "result": result,
        "cost_usd": agent.cost_usd,
        "loops": agent.loop_count,
        "tool_calls": agent.tool_call_history,
        "turns_shown": shown["turns"] > 0,
        "resume_command": getattr(agent, "resume_command", None),
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    # `clu /resume [query]` and `clu /help` are first-class interactive controls.
    if argv and argv[0] == "/resume":
        argv = ["--resume-session", *(argv[1:])]
    elif argv and argv[0] == "/help":
        parser.print_help()
        print("\nResume a saved conversation: clu --resume-session [search text]")
        return 0
    args = parser.parse_args(argv)
    if args.cwd is None:
        args.cwd = os.getcwd()
    # Interactive sessions are the default for a human at a terminal. When a
    # one-shot task is piped/non-TTY, don't unexpectedly start a steering loop.
    # Explicit --interactive opts back in, and --no-interactive always opts out.
    explicitly_interactive = "--interactive" in argv
    explicitly_one_shot = "--no-interactive" in argv
    has_persistent_session = bool(args.session or args.session_file or args.resume_file or args.resume_session or args.resume_latest or args.fresh)
    if args.task is not None and not sys.stdin.isatty() and not explicitly_interactive and not has_persistent_session:
        args.interactive = False
    if explicitly_one_shot:
        args.interactive = False
    display = build_display(args.display, args.expand, verbosity=args.verbosity, interactive=args.interactive)
    if args.interactive and args.display == "terminal" and not (args.list_sessions or args.search_sessions is not None):
        display.show_banner()
    payload = run_task_command(args, display)
    turns_shown = payload.pop("turns_shown", False)
    if hasattr(display, "close_composer"):
        display.close_composer()
    result = payload.get("result", {})
    if args.display == "terminal" and args.interactive and turns_shown:
        if result.get("role") == "exit" and result.get("content") not in {"SessionList", "Cancelled", "Session closed"}:
            display.finish(payload)
        display.finish_session(payload)
    elif not turns_shown:
        display.finish(payload)
    if result.get("status") == "partial" and hasattr(display, "show_work_progress"):
        display.show_work_progress(result)
    if args.work_items:
        if result.get("role") == "exit" or result.get("work_items", {}).get("status") != "complete":
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
