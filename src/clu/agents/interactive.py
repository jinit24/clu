from __future__ import annotations

import os
import queue
import subprocess
import shlex
import sys
import threading

from clu.agents.base_agent import BaseAgent
from clu.context.jsonl import JsonlContext
from clu.context.checkpoints import CheckpointStore, format_handoff


class InteractiveAgent(BaseAgent):
    """Same loop as BaseAgent, with a turn boundary for a person.

    Tool calls already in progress finish. Lines typed during that work are
    added before the next model call. A final answer leaves the context in
    place and waits for the next line. ``/exit`` or end of input stops.
    The session does not stop at ``max_loop_count``. ``BaseAgent.run`` stays
    the one-shot path and does not read input.
    """

    def run(self, task: str = "", source=None, on_result=None) -> dict:
        # A JSONL context resumes its loaded transcript. Do not clear it on
        # startup; in-memory sessions still begin empty.
        resuming = isinstance(self.context, JsonlContext) and bool(self.context.messages())
        if not resuming:
            self.context.clear()
        self.tool_call_history = []
        self.loop_count = 0
        if task:
            self._active_task = task
            self._early_exit_nudges = 0
        self._awaiting_new_task = False
        self._restore_checkpoint()
        if not resuming:
            self.add_to_context({"role": "system", "content": self.system_prompt})
            if task:
                self.add_to_context({"role": "user", "content": task})
        elif task:
            self.add_to_context({"role": "user", "content": task})
        if not resuming:
            self._load_agent_memory()
        self._replay_crash_lesson()
        source = source if source is not None else StdinSteer()
        if not resuming and getattr(self, "checkpoint_store", None) is not None:
            self._save_checkpoint()
        waiting_for_user = False
        result: dict | list = {}
        while True:
            if self.max_cost_usd is not None and self.cost_usd >= self.max_cost_usd:
                self._save_checkpoint()
                # Return the standard terminal status so the CLI reports why
                # the interactive session stopped, even after an answer.
                return {"role": "exit", "content": "CostLimitExceeded", "cost_usd": self.cost_usd}
            lines = self._read_turn(source, waiting_for_user)
            if lines is None:
                self._save_checkpoint()
                return _session_result(result)
            lines = self._handle_commands(lines, source)
            if lines is None:
                self._save_checkpoint()
                return _session_result(result)
            if self._awaiting_new_task:
                lines = []
            while self._awaiting_new_task and not lines:
                # A /new command resets the transcript; do not make a model
                # request until the user supplies the new task.
                line = source.wait()
                if line is None:
                    self._save_checkpoint()
                    return _session_result(result)
                incoming = _meaningful([line])
                if _is_exit(incoming):
                    self._save_checkpoint()
                    return _session_result(result)
                lines = self._handle_commands(incoming, source)
                if lines is None:
                    self._save_checkpoint()
                    return _session_result(result)
            if self._awaiting_new_task and lines:
                self._awaiting_new_task = False
            for line in lines:
                self.add_to_context({"role": "user", "content": line})
            result = self.step()
            waiting_for_user = isinstance(result, dict) and result.get("role") != "exit"
            if isinstance(result, dict) and result.get("role") == "exit":
                self._save_checkpoint()
                return result
            if waiting_for_user and not result.get("tool_calls"):
                self._save_checkpoint()
            if waiting_for_user and on_result is not None:
                on_result(result)


    def _handle_commands(self, lines: list[str], source) -> list[str] | None:
        kept = []
        for line in lines:
            command = line.strip()
            if command == "/help":
                print("Commands: /help, /status, /diff, /details [number], /feedback [text] [--fix], /compact, /checkpoint, /save, /resume [query], /new, /exit", file=sys.stderr)
                print("Resume from another terminal with: clu --resume-session [query]", file=sys.stderr)
            elif command == "/details" or command.startswith("/details "):
                display = getattr(self, "terminal_display", None)
                if display is None:
                    print("Details are only available in terminal display mode.", file=sys.stderr)
                else:
                    display.show_details(command[len("/details"):].strip())
            elif command == "/feedback" or command.startswith("/feedback "):
                feedback = command[len("/feedback"):].strip()
                fix = feedback.endswith(" --fix")
                if fix:
                    feedback = feedback[:-6].rstrip()
                if not feedback:
                    try:
                        feedback = input("Feedback (blank cancels): ").strip()
                    except EOFError:
                        feedback = ""
                if feedback:
                    from clu.feedback import FeedbackStore
                    store = FeedbackStore(self._feedback_directory())
                    item = store.add(feedback, session=getattr(self.context, "path", None))
                    print(f"Feedback saved: {item['id']} ({store.path})", file=sys.stderr)
                    if fix:
                        subagent = next((t for t in self.tools if getattr(t, "name", None) == "subagent"), None)
                        if subagent is None:
                            print("No sub-agent configured; feedback remains saved.", file=sys.stderr)
                        else:
                            result = subagent.call({"task": self._feedback_fix_task(item)})
                            print("Sub-agent result:\n" + str(result), file=sys.stderr)
                else:
                    print("Feedback cancelled.", file=sys.stderr)
            elif command == "/status":
                print(f"Loops this run: {self.loop_count}; cost: ${self.cost_usd:.4f}; tools: {len(self.tool_call_history)}", file=sys.stderr)
            elif command in {"/checkpoint", "/save"}:
                self._save_checkpoint()
                print("Checkpoint saved.", file=sys.stderr)
            elif command == "/exit" or command == "/quit":
                return None
            elif command == "/new":
                self.context.clear()
                self._active_task = ""
                self._early_exit_nudges = 0
                self._awaiting_new_task = True
                self.add_to_context({"role": "system", "content": self.system_prompt})
                print("Started a fresh conversation. What should we work on?", file=sys.stderr)
            elif command == "/diff":
                self._run_git_diff()
            elif command == "/compact":
                if self.compactor is None:
                    print("Context compaction is unavailable.", file=sys.stderr)
                else:
                    before = len(self.context.messages())
                    try:
                        compacted = self.compactor.compact(self.context.messages(), force=True)
                    except Exception as exc:
                        print(f"Could not compact context: {exc}", file=sys.stderr)
                    else:
                        self.context.clear()
                        self.context.add(*compacted)
                        self.cost_usd += getattr(self.compactor, "cost_usd", 0.0)
                        print(f"Compacted context ({before} messages → {len(compacted)}).", file=sys.stderr)
            elif command.startswith("/resume"):
                query = command[len("/resume"):].strip()
                command = "clu --resume-session" + (f" {shlex.quote(query)}" if query else "")
                print(f"Start a new terminal and run: {command}", file=sys.stderr)
            elif command.startswith("/"):
                print(f"Unknown command: {command}. Type /help for commands.", file=sys.stderr)
            else:
                kept.append(line)
        return kept

    def _feedback_directory(self):
        from pathlib import Path
        cwd = next((getattr(tool, "cwd", None) for tool in self.tools if getattr(tool, "cwd", None)), os.getcwd())
        root = Path(cwd).expanduser().resolve()
        while not (root / ".git").exists() and root.parent != root:
            root = root.parent
        return root / ".clu" / "feedback"

    @staticmethod
    def _feedback_fix_task(item: dict) -> str:
        return (
            "Address the following user feedback as a small, focused fix. Inspect and reproduce it if possible, "
            "make a minimal code and regression-test change, run focused checks, and report paths and evidence. "
            "Do not commit, push, or perform destructive unrelated changes.\n\nFeedback:\n" + item["text"]
        )

    def _run_git_diff(self) -> None:
        cwd = next((getattr(tool, "cwd", None) for tool in self.tools if getattr(tool, "cwd", None)), os.getcwd())
        try:
            tracked = subprocess.run(["git", "diff", "--stat", "--", "."], cwd=cwd, capture_output=True, text=True, timeout=10, check=False)
            staged = subprocess.run(["git", "diff", "--cached", "--stat", "--", "."], cwd=cwd, capture_output=True, text=True, timeout=10, check=False)
            untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=cwd, capture_output=True, text=True, timeout=10, check=False)
            parts = [part for part in (staged.stdout.strip(), tracked.stdout.strip()) if part]
            if untracked.stdout.strip():
                parts.append("Untracked files:\n" + untracked.stdout.strip())
            output = "\n".join(parts)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"Could not read git diff: {exc}", file=sys.stderr)
            return
        print(output or "No workspace changes.", file=sys.stderr)

    def _save_checkpoint(self) -> None:
        store = getattr(self, "checkpoint_store", None)
        if store is None:
            return
        try:
            checkpoint, cost = store.update(self.model, self.context.messages(), store.load())
            self.cost_usd += cost
        except Exception as exc:
            # A checkpoint failure must not discard or block the durable transcript.
            self.logger.warning("Could not update session checkpoint: %s", exc)

    def _restore_checkpoint(self) -> None:
        store = getattr(self, "checkpoint_store", None)
        if store is None:
            return
        checkpoint = store.load()
        if checkpoint is None:
            return
        handoff = format_handoff(checkpoint)
        if not any(m.get("content") == handoff for m in self.context.messages()):
            self.add_to_context({"role": "system", "content": handoff})

    def _read_turn(self, source, waiting_for_user: bool) -> list[str] | None:
        lines = _meaningful(source.drain())
        if _is_exit(lines):
            return None
        if lines or not waiting_for_user:
            return lines
        line = source.wait()
        if line is None:
            return None
        lines = _meaningful([line])
        if _is_exit(lines):
            return None
        return lines


class StdinSteer:
    """Background stdin reader. ``drain`` is non-blocking; ``wait`` blocks."""

    def __init__(self, stream=None, prompt_stream=None, before_wait=None):
        self.stream = stream if stream is not None else sys.stdin
        self.prompt_stream = prompt_stream if prompt_stream is not None else sys.stderr
        self.before_wait = before_wait
        self._queue: queue.Queue = queue.Queue()
        self._closed = False
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def drain(self) -> list[str]:
        lines = []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return lines
            if item is None:
                self._closed = True
                return lines
            lines.append(item)

    def wait(self) -> str | None:
        if self._closed:
            return None
        if self.before_wait is not None:
            self.before_wait()
        else:
            self.prompt_stream.write("steer › ")
            self.prompt_stream.flush()
        item = self._queue.get()
        if item is None:
            self._closed = True
            return None
        return item

    def _read(self) -> None:
        while True:
            line = self.stream.readline()
            if line == "":
                self._queue.put(None)
                return
            self._queue.put(line.rstrip("\n"))


def _meaningful(lines) -> list[str]:
    return [line.strip() for line in lines if line.strip()]


def _is_exit(lines: list[str]) -> bool:
    return any(line in {"/exit", "/quit"} for line in lines)


def _session_result(result) -> dict:
    if isinstance(result, dict):
        return result
    return {"role": "exit", "content": "SessionEnded", "result": result}
