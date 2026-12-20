from __future__ import annotations

import os
import queue
import select
import subprocess
import shlex
import sys
import threading
import termios
import tty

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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._awaiting_new_task = False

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
            self._keep_going_nudges = 0
            self._stuck_nudges = 0
            self._oscillation_nudges = 0
            self._progress_nudges = 0
            self._goal_fade_last_loop = 0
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
        interrupt_event = getattr(source, "interrupt_event", None)
        if interrupt_event is None:
            interrupt_event = threading.Event()
            try:
                source.interrupt_event = interrupt_event
            except (AttributeError, TypeError):
                pass
        self.interrupt_event = interrupt_event
        for tool in self.tools.values():
            if hasattr(tool, "interrupt_event"):
                tool.interrupt_event = interrupt_event
        # Do not synthesize a checkpoint before any real work — that issues a
        # blocking model call on startup and looks like a hang.
        if self._run_started_at is None:
            self._begin_budget_clock()
        if self.spend_budget and task and not any(
            message.get("role") == "system" and "Spend-budget mode is on" in str(message.get("content") or "")
            for message in self.context.messages()
        ):
            self.add_to_context({"role": "system", "content": self._budget_briefing()})
        waiting_for_user = False
        result: dict | list = {}
        while True:
            # A previous Escape has already stopped the in-flight operation.
            # Clear it before waiting, so the next Escape can interrupt the
            # next task instead of remaining latched across user turns.
            if waiting_for_user and interrupt_event.is_set():
                interrupt_event.clear()
            budget_exit = self._budget_exit()
            if budget_exit is not None:
                self._save_checkpoint()
                return budget_exit
            self._set_steer_waiting(source, waiting_for_user)
            lines = self._read_turn(source, waiting_for_user)
            if lines is None:
                self._save_checkpoint()
                return _session_result(result)
            lines = self._handle_commands(lines, source)
            if lines is None:
                self._save_checkpoint()
                return _session_result(result)
            # Local commands such as /status are complete answers in their own
            # right. Do not turn them into an accidental extra model request
            # when the user was already waiting at the steer prompt.
            if waiting_for_user and not lines and not self._awaiting_new_task:
                # A local command (notably /status) already answered immediately.
                continue
            if self._awaiting_new_task:
                lines = []
            while self._awaiting_new_task and not lines:
                # A /new command resets the transcript; do not make a model
                # request until the user supplies the new task.
                self._set_steer_waiting(source, True)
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
            if lines:
                # Follow-up steers become the active task so persistence gates
                # apply to what the user just asked, not only the first prompt.
                self._active_task = lines[-1]
                self._early_exit_nudges = 0
                self._keep_going_nudges = 0
                self._stuck_nudges = 0
                self._oscillation_nudges = 0
                self._progress_nudges = 0
                self._goal_fade_last_loop = self.loop_count
            if not waiting_for_user:
                self._set_steer_waiting(source, False)
            result = self.step()
            interrupted = interrupt_event.is_set()
            if isinstance(result, dict) and result.get("role") == "exit" and not interrupted:
                self._save_checkpoint()
                return result
            # Spend remaining cost/time before waiting on the user again, unless
            # this is a verified/honest finish that should be respected.
            if (
                self.spend_budget
                and isinstance(result, dict)
                and result.get("role") != "exit"
                and self._budget_remaining()
                and not self._should_accept_finish(result)
                and not interrupted
            ):
                if on_result is not None:
                    on_result(result)
                self._inject_budget_keep_going()
                waiting_for_user = False
                continue
            waiting_for_user = interrupted or (
                isinstance(result, dict) and result.get("role") != "exit"
            )
            # Tool results from an interrupted step are not a user-facing answer.
            # Show dict-shaped assistant turns before checkpoint synthesis so a
            # slow handoff call cannot hide the answer.
            if waiting_for_user and isinstance(result, dict) and on_result is not None:
                on_result(result)
            if waiting_for_user and isinstance(result, dict) and not result.get("tool_calls"):
                self._save_checkpoint()


    def _handle_commands(self, lines: list[str], source) -> list[str] | None:
        kept = []
        for line in lines:
            command = line.strip()
            if command == "/help":
                print("Commands: /help, /status, /diff, /details [number], /compact, /checkpoint, /save, /resume [query], /new, /exit", file=sys.stderr)
                print("Resume from another terminal with: clu --resume-session [query]", file=sys.stderr)
            elif command == "/details" or command.startswith("/details "):
                display = getattr(self, "terminal_display", None)
                if display is None:
                    print("Details are only available in terminal display mode.", file=sys.stderr)
                else:
                    display.show_details(command[len("/details"):].strip())
            elif command == "/status":
                self._print_status()
            elif command in {"/checkpoint", "/save"}:
                self._save_checkpoint()
                print("Checkpoint saved.", file=sys.stderr)
            elif command == "/exit" or command == "/quit":
                return None
            elif command == "/new":
                self.context.clear()
                self._active_task = ""
                self._early_exit_nudges = 0
                self._keep_going_nudges = 0
                self._stuck_nudges = 0
                self._oscillation_nudges = 0
                self._progress_nudges = 0
                self._goal_fade_last_loop = 0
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

    def _print_status(self) -> None:
        """Report local progress without waiting for another model response."""
        latest = self.tool_call_history[-1] if self.tool_call_history else None
        last_action = ""
        if isinstance(latest, dict):
            name = str(latest.get("name") or "tool")
            args = latest.get("args")
            if name == "bash" and isinstance(args, dict) and args.get("command"):
                command = " ".join(str(args["command"]).split())
                if len(command) > 72:
                    command = command[:69] + "..."
                last_action = f"; last action: bash {command}"
            else:
                last_action = f"; last action: {name}"
        interrupted = self.interrupt_event is not None and self.interrupt_event.is_set()
        phase = "interrupted" if interrupted else "ready / between steps"
        print(
            f"Progress: {phase}; loops: {self.loop_count}; "
            f"cost: ${self.cost_usd:.4f}; tools: {len(self.tool_call_history)}{last_action}",
            file=sys.stderr,
            flush=True,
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

    def _set_steer_waiting(self, source, waiting: bool) -> None:
        if hasattr(source, "set_waiting"):
            source.set_waiting(waiting)
        display = getattr(self, "terminal_display", None)
        # StdinSteer paints through its display handle; don't double-print.
        if display is not None and getattr(source, "display", None) is display:
            return
        if display is not None and hasattr(display, "prompt_steer"):
            display.prompt_steer("idle" if waiting else "busy")


class StdinSteer:
    """Background stdin reader. ``drain`` is non-blocking; ``wait`` blocks.

    On a TTY, keystrokes are read in cbreak mode so the live ``steer ›`` line
    can be redrawn after status output. Press Escape while Clu is working to
    interrupt the current model/tool operation and return to the steer prompt.
    Piped input stays line-buffered.
    """

    def __init__(self, stream=None, prompt_stream=None, before_wait=None, display=None):
        self.stream = stream if stream is not None else sys.stdin
        self.prompt_stream = prompt_stream if prompt_stream is not None else sys.stderr
        self.display = display
        self.before_wait = before_wait
        self._queue: queue.Queue = queue.Queue()
        self.interrupt_event = threading.Event()
        self._closed = False
        self._waiting = False
        self._raw = bool(
            getattr(self.stream, "isatty", lambda: False)()
            and hasattr(self.stream, "fileno")
        )
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def set_waiting(self, waiting: bool) -> None:
        self._waiting = bool(waiting)
        state = "idle" if self._waiting else "busy"
        if self.display is not None and hasattr(self.display, "prompt_steer"):
            self.display.prompt_steer(state)
        elif self._waiting and self.before_wait is not None:
            self.before_wait()
        elif self._waiting:
            self.prompt_stream.write("steer › ")
            self.prompt_stream.flush()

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
        if not self._waiting:
            self.set_waiting(True)
        elif self.display is None:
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

    def _submit(self, line: str) -> None:
        text = line.rstrip("\n")
        if not self._waiting and text.strip():
            # A submitted line is a steer, not a request to wait for the current
            # model/tool step to finish. Stop that step now; the agent will put
            # this line into context before making its next model request.
            self.interrupt_event.set()
            if self.display is not None and hasattr(self.display, "note_steer_queued"):
                self.display.note_steer_queued(text.strip())
        elif self.display is not None and hasattr(self.display, "set_steer_draft"):
            self.display.set_steer_draft("")
        self._queue.put(text)

    def _set_draft(self, text: str) -> None:
        if self.display is not None and hasattr(self.display, "set_steer_draft"):
            self.display.set_steer_draft(text)

    def _read(self) -> None:
        if self._raw:
            try:
                self._read_raw()
                return
            except Exception:
                # Fall back to line-buffered reading if raw mode is unavailable.
                pass
        while True:
            line = self.stream.readline()
            if line == "":
                self._queue.put(None)
                return
            self._submit(line.rstrip("\n"))

    def _read_raw(self) -> None:
        fd = self.stream.fileno()
        old = termios.tcgetattr(fd)
        buf: list[str] = []
        try:
            tty.setcbreak(fd)
            while True:
                ready, _, _ = select.select([fd], [], [], 0.1)
                if not ready:
                    continue
                data = os.read(fd, 1)
                if data == b"":
                    self._queue.put(None)
                    return
                if data in (b"\n", b"\r"):
                    line = "".join(buf)
                    buf.clear()
                    self._submit(line)
                    continue
                if data == b"\x1b":
                    # Escape is an out-of-band stop only while Clu is working;
                    # at the idle prompt it must not consume the user's input.
                    if not self._waiting:
                        buf.clear()
                        self._set_draft("")
                        self.interrupt_event.set()
                    continue
                if data in (b"\x7f", b"\b"):
                    if buf:
                        buf.pop()
                        self._set_draft("".join(buf))
                    continue
                if data == b"\x04" and not buf:
                    self._queue.put(None)
                    return
                try:
                    char = data.decode(self.stream.encoding or "utf-8", errors="ignore")
                except Exception:
                    continue
                if char and char.isprintable():
                    buf.append(char)
                    self._set_draft("".join(buf))
        finally:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)
            except termios.error:
                pass


def _meaningful(lines) -> list[str]:
    return [line.strip() for line in lines if line.strip()]


def _is_exit(lines: list[str]) -> bool:
    return any(line in {"/exit", "/quit"} for line in lines)


def _session_result(result) -> dict:
    if isinstance(result, dict):
        return result
    return {"role": "exit", "content": "SessionEnded", "result": result}
