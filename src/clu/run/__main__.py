from __future__ import annotations

import argparse
import shlex
import sys

from clu.agents.interactive import InteractiveAgent, StdinSteer
from clu.context import JsonlContext
from clu.context.sessions import SessionStore
from clu.context.checkpoints import CheckpointStore
from clu.run.display import PlainDisplay, TerminalDisplay, attach_display
from clu.run.factory import build_agent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Clu locally.")
    parser.add_argument("task", help="Task for the agent to run")
    parser.add_argument("--model-provider", choices=["openai", "demo"], default="openai")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--api-key-env-var", default="OPENAI_API_KEY")
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--max-loops", type=int, default=5)
    parser.add_argument("--max-cost", type=float, default=1.0)
    parser.add_argument("--schedule-root", default="schedules", help="Directory for scheduled jobs (default: ./schedules); set empty to disable scheduling")
    parser.add_argument("--session-file", default=None, help="Persist conversation messages as JSONL (advanced; use --session for named repo-local sessions)")
    parser.add_argument("--session", default=None, help="Resume a named session stored under .clu/sessions")
    parser.add_argument("--list-sessions", action="store_true", help="List saved repo-local sessions and exit")
    parser.add_argument("--resume", action="store_true", help="Resume history from --session-file")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Keep the session open until /exit or end of input. --max-loops does not apply. Lines typed during a tool call are added before the next model call.",
    )
    parser.add_argument("--display", choices=["plain", "terminal"], default="plain")
    parser.add_argument(
        "--expand",
        action="store_true",
        help="With --display terminal, print context and tool output instead of one-line steps.",
    )
    return parser


def build_display(name: str, expand: bool, stream=None):
    stream = stream or sys.stdout
    if name == "plain":
        return PlainDisplay(stream)
    return TerminalDisplay(stream, expand=expand)


def run_task_command(args, display) -> dict:
    if args.list_sessions:
        for name, summary in SessionStore().list():
            print(f"{name}\t{summary}")
        return {"result": {"role": "exit", "content": "SessionList"}, "cost_usd": 0, "loops": 0, "tool_calls": [], "turns_shown": True}
    if args.session and args.session_file:
        raise ValueError("Use either --session or --session-file, not both")
    if args.session and not args.interactive:
        raise ValueError("--session is available only with --interactive")
    if args.resume and not args.interactive:
        raise ValueError("--resume is available only with --interactive")
    if args.session_file and not args.interactive:
        raise ValueError("--session-file is available only with --interactive")
    if args.resume and not args.session_file:
        raise ValueError("--resume requires --session-file")
    store = SessionStore()
    session_name = None
    if args.session:
        context = store.open(args.session)
        session_name = args.session
    elif args.interactive and not args.session_file:
        session_name, context = store.create(args.task)
        print(f"Session: {session_name} (saved in {store.directory})", file=sys.stderr, flush=True)
        print(f"Restore with: python -m clu.run --interactive --session {session_name} Continue", file=sys.stderr, flush=True)
    else:
        context = JsonlContext(args.session_file, resume=args.resume) if args.session_file else None
    if context is not None and session_name is None:
        session_path = str(context.path.resolve())
        print(f"Session file: {session_path}", file=sys.stderr, flush=True)
        resume_path = shlex.quote(session_path)
        print(
            f"Resume later with: python -m clu.run --interactive "
            f"--session-file {resume_path} --resume Continue",
            file=sys.stderr,
            flush=True,
        )
    agent_kwargs = {"context": context} if context is not None else {}
    if args.interactive and context is not None:
        agent_kwargs["checkpoint_store"] = CheckpointStore(context.path)
    if args.interactive:
        agent_kwargs["agent_cls"] = InteractiveAgent
    agent = build_agent(
        model_provider=args.model_provider,
        model=args.model,
        cwd=args.cwd,
        max_cost=args.max_cost,
        max_loops=args.max_loops,
        api_key_env_var=args.api_key_env_var,
        schedule_root=args.schedule_root or None,
        debug=args.debug,
        **agent_kwargs,
    )
    attach_display(agent, display)
    shown = {"turns": 0}

    def on_result(result) -> None:
        if args.display != "terminal":
            return
        shown["turns"] += 1
        display.finish(
            {
                "result": result,
                "cost_usd": agent.cost_usd,
                "loops": agent.loop_count,
                "tool_calls": agent.tool_call_history,
            }
        )

    if args.interactive:
        steer_kwargs = {}
        if args.display == "terminal":
            steer_kwargs["before_wait"] = display.prompt_steer
        result = agent.run(args.task, source=StdinSteer(**steer_kwargs), on_result=on_result)
    else:
        result = agent.run(args.task)
    return {
        "result": result,
        "cost_usd": agent.cost_usd,
        "loops": agent.loop_count,
        "tool_calls": agent.tool_call_history,
        "turns_shown": shown["turns"] > 0,
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    display = build_display(args.display, args.expand)
    payload = run_task_command(args, display)
    turns_shown = payload.pop("turns_shown", False)
    if not turns_shown:
        display.finish(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
