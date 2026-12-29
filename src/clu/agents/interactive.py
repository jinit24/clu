from __future__ import annotations

import codecs
import os
from collections import deque
import select
import subprocess
import shlex
import sys
import threading
import termios
import tty

from clu.agents.base_agent import BaseAgent
from clu.agents.effort import load_handoff, progress_path, save_handoff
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
        self._in_step = False
        self._checkpoint_length = None

    def run(self, task: str = "", source=None, on_result=None) -> dict:
        owned_source = source is None
        source = source if source is not None else StdinSteer(local_command=self.run_local_command)
        try:
            return self._run_session(task, source, on_result)
        finally:
            if owned_source:
                source.close()

    def _run_session(self, task, source, on_result) -> dict:
        # A JSONL context resumes its loaded transcript. Do not clear it on
        # startup; in-memory sessions still begin empty.
        resuming = isinstance(self.context, JsonlContext) and bool(self.context.messages())
        if not resuming:
            self.context.clear()
        self.tool_call_history = []
        self.loop_count = 0
        restoring_work = False
        if resuming and (not task or task.strip().casefold() == "continue"):
            try:
                saved_task = load_handoff(self.context, self.work_progress)
            except (OSError, ValueError) as exc:
                self._local_output(f"Could not reopen Deep progress: {exc}")
                saved_task = ""
            if saved_task:
                self._active_task = saved_task
                self._restored_deep_task = True
                restoring_work = True
                self._local_output("Resumed Deep progress · type Continue to pick up the remaining work.")
        if task and not restoring_work:
            self._clear_handoff()
            self.begin_task(task)
            self._early_exit_nudges = 0
            self._keep_going_nudges = 0
            self._stuck_nudges = 0
            self._oscillation_nudges = 0
            self._progress_nudges = 0
            self._goal_fade_last_loop = 0
            self._awaiting_new_task = False
        self._restore_checkpoint()
        display = getattr(self, "terminal_display", None)
        if resuming and not task and display is not None and hasattr(display, "show_resumed"):
            display.show_resumed(self.context.messages())
        if not resuming:
            self.add_to_context({"role": "system", "content": self.system_prompt})
            if task:
                self.add_to_context({"role": "user", "content": task})
        elif task:
            self.add_to_context({"role": "user", "content": task})
        if not resuming:
            self._load_agent_memory()
        self._replay_crash_lesson()
        self._apply_effort()
        interrupt_event = getattr(source, "interrupt_event", None)
        if interrupt_event is None:
            interrupt_event = threading.Event()
            try:
                source.interrupt_event = interrupt_event
            except (AttributeError, TypeError):
                pass
        self.interrupt_event = interrupt_event
        self._steer_source = source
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
        waiting_for_user = not task
        result: dict | list = {}
        while True:
            # A previous Escape has already stopped the in-flight operation.
            # Clear it before waiting, so the next Escape can interrupt the
            # next task instead of remaining latched across user turns.
            if waiting_for_user and interrupt_event.is_set():
                interrupt_event.clear()
            budget_exit = self._budget_exit()
            if budget_exit is not None:
                return self._partial_result(budget_exit)
            if self.effort_mode == "deep" and not waiting_for_user and self.loop_count - self._task_loop_start >= 40:
                return self._partial_result({"role": "exit", "content": "DeepStepLimitExceeded"})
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
                continue_work = self._restored_deep_task and lines[-1].strip().casefold() == "continue"
                if (waiting_for_user or not self._active_task or self.effort_mode is None) and not continue_work:
                    self._clear_handoff()
                    self.begin_task(lines[-1])
                else:
                    self._active_task += "\nFollow-up: " + "\n".join(lines)
                    if display is not None and hasattr(display, "show_applied"):
                        display.show_applied(lines[-1])
                self._early_exit_nudges = 0
                self._keep_going_nudges = 0
                self._stuck_nudges = 0
                self._oscillation_nudges = 0
                self._progress_nudges = 0
                self._goal_fade_last_loop = self.loop_count
            self._set_steer_waiting(source, False)
            self._in_step = True
            try:
                result = self.step()
            finally:
                self._in_step = False
            if self.effort_mode == "deep":
                if isinstance(result, dict) and result.get("role") == "assistant":
                    # This answer already passed the Deep evidence gate.
                    self._clear_handoff()
                else:
                    try:
                        save_handoff(self.context, self._active_task, self.work_progress)
                    except OSError as exc:
                        self._local_output(f"Could not save Deep progress: {exc}")
            budget_exit = self._budget_exit()
            if budget_exit is not None:
                if isinstance(result, dict) and result.get("role") == "assistant" and on_result is not None:
                    on_result(result)
                return self._partial_result(budget_exit)
            interrupted = interrupt_event.is_set()
            if isinstance(result, dict) and result.get("role") == "exit" and not interrupted:
                self._save_checkpoint()
                return self._partial_result(result)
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
            if waiting_for_user and isinstance(result, dict) and on_result is not None and (
                not interrupted or result.get("role") == "interrupted"
            ):
                on_result(result)
            if waiting_for_user and not interrupted and isinstance(result, dict) and not result.get("tool_calls"):
                self._save_checkpoint()


    def _local_output(self, message: str) -> None:
        display = getattr(self, "terminal_display", None)
        if display is not None and hasattr(display, "on_local_output"):
            display.on_local_output(message)
        else:
            print(message, file=sys.stderr, flush=True)

    def run_local_command(self, command: str) -> None:
        if command == "/diff":
            threading.Thread(target=self._run_git_diff, daemon=True, name="clu-diff-view").start()
        else:
            self._handle_commands([command], None)

    def _handle_commands(self, lines: list[str], source) -> list[str] | None:
        kept = []
        for line in lines:
            command = line.strip()
            if "\n" in command:
                kept.append(line)
            elif command == "/help":
                self._local_output(
                    "Inspect: /status, /timeline, /details [number], /diff\n"
                    "Steer: /queue, /steer now MESSAGE, /effort MODE\n"
                    "Sessions: /compact, /checkpoint, /save, /resume [query], /new, /exit"
                )
            elif command == "/details" or command.startswith("/details "):
                display = getattr(self, "terminal_display", None)
                if display is None:
                    print("Details are only available in terminal display mode.", file=sys.stderr)
                else:
                    display.show_details(command[len("/details"):].strip())
            elif command == "/effort" or command.startswith("/effort "):
                mode = command.partition(" ")[2].strip()
                if mode:
                    try:
                        self.request_effort(mode)
                    except ValueError as exc:
                        self._local_output(str(exc))
                    else:
                        self._local_output(f"Effort → {mode} at the next step.")
                else:
                    self._local_output(self.effort_status())
            elif command == "/timeline":
                display = getattr(self, "terminal_display", None)
                if display is not None and hasattr(display, "show_timeline"):
                    display.show_timeline()
                else:
                    self._local_output("Timeline is available in terminal mode.")
            elif command == "/status":
                self._print_status()
            elif command in {"/checkpoint", "/save"}:
                if self._save_checkpoint(force=True):
                    self._local_output("Checkpoint saved.")
            elif command == "/exit" or command == "/quit":
                return None
            elif command == "/new":
                self._clear_handoff()
                self.context.clear()
                display = getattr(self, "terminal_display", None)
                if display is not None and hasattr(display, "reset_timeline"):
                    display.reset_timeline()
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
                command = getattr(self, "resume_command", None) if not query else None
                if command is None:
                    command = "clu --resume-session" + (f" {shlex.quote(query)}" if query else "")
                self._local_output(f"Resume with: {command}")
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
        phase = "stopping current step" if interrupted else ("working" if self._in_step else "ready / between steps")
        display = getattr(self, "terminal_display", None)
        if display is not None and hasattr(display, "status_text"):
            active = display.status_text()
            if active:
                last_action = f"; current: {active}"
        source = getattr(self, "_steer_source", None)
        queued = len(source.pending()) if hasattr(source, "pending") else 0
        self._local_output(
            f"Status · {phase} · {self.effort_status()} · {queued} queued"
            + (f"\n{last_action[2:]}" if last_action else "")
            + f"\n{self.loop_count} model calls · {len(self.tool_call_history)} actions · ${self.cost_usd:.4f}"
        )

    def _run_git_diff(self) -> None:
        cwd = self._workspace() or os.getcwd()
        try:
            tracked = subprocess.run(["git", "diff", "--stat", "--", "."], cwd=cwd, capture_output=True, text=True, timeout=2, check=True)
            staged = subprocess.run(["git", "diff", "--cached", "--stat", "--", "."], cwd=cwd, capture_output=True, text=True, timeout=2, check=True)
            untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=cwd, capture_output=True, text=True, timeout=2, check=True)
            parts = [part for part in (staged.stdout.strip(), tracked.stdout.strip()) if part]
            if untracked.stdout.strip():
                parts.append("Untracked files:\n" + untracked.stdout.strip())
            output = "\n".join(parts)
        except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
            reason = getattr(exc, "stderr", None) or str(exc)
            self._local_output(f"Could not read git diff: {reason.strip()}")
            return
        self._local_output(output or "No workspace changes.")

    def _clear_handoff(self):
        target = progress_path(self.context)
        if target is not None:
            try:
                target.unlink(missing_ok=True)
            except OSError as exc:
                self._local_output(f"Could not clear old Deep progress: {exc}")

    def _save_checkpoint(self, *, force=False) -> bool:
        store = getattr(self, "checkpoint_store", None)
        length = len(self.context.messages())
        if not force and self.effort_mode is not None and (
            self.effort_mode == "quick" or not self.loop_count or length == self._checkpoint_length
        ):
            return False
        if store is None:
            return False
        try:
            checkpoint, cost = store.update(self.model, self.context.messages(), store.load())
            self.cost_usd += cost
            self._checkpoint_length = length
            return True
        except Exception as exc:
            self._local_output(f"Could not update session checkpoint: {exc}")
            return False

    def _restore_checkpoint(self) -> None:
        store = getattr(self, "checkpoint_store", None)
        if store is None:
            return
        try:
            checkpoint = store.load()
        except (OSError, ValueError) as exc:
            self._local_output(f"Could not read checkpoint; using the saved transcript: {exc}")
            return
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

    def __init__(self, stream=None, prompt_stream=None, before_wait=None, display=None, local_command=None):
        self.stream = stream if stream is not None else sys.stdin
        self.prompt_stream = prompt_stream if prompt_stream is not None else sys.stderr
        self.display = display
        self.before_wait = before_wait
        self._pending = deque()
        self._condition = threading.Condition()
        self._next_id = 1
        self._history = deque(maxlen=100)
        self._eof = False
        self._stop = threading.Event()
        self.local_command = local_command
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

    def pending(self) -> list[tuple[int, str]]:
        with self._condition:
            return list(self._pending)

    def _show_pending(self) -> None:
        if self.display is not None and hasattr(self.display, "show_pending"):
            self.display.show_pending(self.pending())

    def _pop(self) -> str | None:
        if not self._pending:
            if self._eof:
                self._closed = True
            return None
        _, value = self._pending.popleft()
        # A redirect submitted between steps should still run; the previous
        # step has already returned by the time we consume this message.
        if self.interrupt_event.is_set():
            self.interrupt_event.clear()
        return value

    def drain(self) -> list[str]:
        with self._condition:
            value = self._pop()
        if value is not None:
            self._show_pending()
        return [value] if value is not None else []

    def wait(self) -> str | None:
        if not self._waiting:
            self.set_waiting(True)
        with self._condition:
            self._condition.wait_for(lambda: self._pending or self._eof)
            value = self._pop()
        self._show_pending()
        return value

    def _mark_eof(self) -> None:
        with self._condition:
            self._eof = True
            self._condition.notify_all()

    def close(self) -> None:
        self._stop.set()
        self._mark_eof()
        if self._raw:
            self._thread.join(timeout=0.5)

    def _queue_command(self, command: str) -> None:
        parts = command.split(maxsplit=3)
        message = "Usage: /queue [edit ID MESSAGE | remove ID]"
        with self._condition:
            if len(parts) == 1:
                message = "\n".join(f"{ident}  {value}" for ident, value in self._pending) or "No queued follow-ups."
            elif len(parts) >= 3 and parts[2].isdecimal():
                ident = int(parts[2])
                for index, (item_id, _) in enumerate(self._pending):
                    if item_id != ident:
                        continue
                    if parts[1] == "remove" and len(parts) == 3:
                        del self._pending[index]
                        message = f"Removed follow-up {ident}."
                    elif parts[1] == "edit" and len(parts) == 4 and parts[3].strip():
                        self._pending[index] = (ident, parts[3].strip())
                        message = f"Updated follow-up {ident}."
                    break
                else:
                    message = f"No queued follow-up {ident}."
        self._feedback(message)
        self._show_pending()

    def _feedback(self, message: str) -> None:
        if self.display is not None and hasattr(self.display, "on_local_output"):
            self.display.on_local_output(message)
        else:
            print(message, file=self.prompt_stream, flush=True)

    def _submit(self, line: str) -> None:
        text = line.rstrip("\n")
        command = text.strip()
        if not command:
            return
        name, _, arguments = command.partition(" ") if "\n" not in command else ("", "", "")
        self._set_draft("")
        if name == "/queue":
            self._queue_command(command)
            return
        if self.local_command is not None and name in {"/help", "/status", "/diff", "/details", "/effort", "/timeline"}:
            self.local_command(command)
            return
        redirect = name == "/steer" and arguments.startswith("now ") and bool(arguments[4:].strip())
        if name == "/steer" and not redirect:
            self._feedback("Usage: /steer now MESSAGE")
            return
        with self._condition:
            if redirect:
                text = arguments[4:].strip()
            if not name.startswith("/"):
                self._history.append(text)
            item = (self._next_id, text)
            self._next_id += 1
            if redirect or name in {"/exit", "/quit"}:
                self._pending.appendleft(item)
                if not self._waiting:
                    self.interrupt_event.set()
            else:
                self._pending.append(item)
            self._condition.notify()
        if redirect and not self._waiting and self.display is not None:
            self.display.note_steer_queued(text)
        self._show_pending()

    def _set_draft(self, text: str, cursor=None) -> None:
        if self.display is not None and hasattr(self.display, "set_steer_draft"):
            if cursor is not None and hasattr(self.display, "show_pending"):
                self.display.set_steer_draft(text, cursor=cursor)
            else:
                self.display.set_steer_draft(text)

    def _read(self) -> None:
        if self._raw:
            try:
                self._read_raw()
                return
            except Exception:
                # Fall back to line-buffered reading if raw mode is unavailable.
                pass
        try:
            while not self._stop.is_set():
                line = self.stream.readline()
                if line == "":
                    break
                self._submit(line.rstrip("\n"))
        except OSError:
            pass
        finally:
            self._mark_eof()

    @staticmethod
    def _escape_sequence(fd):
        data = b""
        while len(data) < 32 and select.select([fd], [], [], 0.04)[0]:
            first = os.read(fd, 1)
            if not first:
                break
            data += first
            if data[0] not in b"[O" or (len(data) > 1 and 0x40 <= data[-1] <= 0x7e):
                break
        return data

    def _read_raw(self) -> None:
        fd = self.stream.fileno()
        old = termios.tcgetattr(fd)
        buf: list[str] = []
        cursor = 0
        paste = False
        history_pos = None
        saved_draft = ""
        decoder = codecs.getincrementaldecoder(self.stream.encoding or "utf-8")(errors="replace")
        paste_output = self.display.stream if self.display is not None and hasattr(self.display, "stream") else self.prompt_stream
        paste_mode = getattr(paste_output, "isatty", lambda: False)()
        try:
            tty.setcbreak(fd)
            if paste_mode:
                paste_output.write("\x1b[?2004h")
                paste_output.flush()
            while not self._stop.is_set():
                ready, _, _ = select.select([fd], [], [], 0.1)
                if not ready:
                    continue
                data = os.read(fd, 1)
                if not data:
                    return
                if data == b"\x1b":
                    sequence = self._escape_sequence(fd)
                    if sequence == b"[200~":
                        paste = True
                    elif sequence == b"[201~":
                        paste = False
                    elif not paste:
                        if not sequence and not self._waiting:
                            self.interrupt_event.set()
                            if self.display is not None and hasattr(self.display, "note_stopping"):
                                self.display.note_stopping()
                        elif sequence in (b"[D", b"OD"):
                            cursor = max(0, cursor - 1)
                        elif sequence in (b"[C", b"OC"):
                            cursor = min(len(buf), cursor + 1)
                        elif sequence in (b"[H", b"OH", b"[1~"):
                            cursor = 0
                        elif sequence in (b"[F", b"OF", b"[4~"):
                            cursor = len(buf)
                        elif sequence == b"[3~" and cursor < len(buf):
                            del buf[cursor]
                        elif sequence in (b"[A", b"OA", b"[B", b"OB"):
                            with self._condition:
                                history = list(self._history)
                            if history:
                                if history_pos is None:
                                    saved_draft = "".join(buf)
                                    history_pos = len(history)
                                backwards = sequence.endswith(b"A")
                                history_pos = min(len(history), max(0, history_pos + (-1 if backwards else 1)))
                                buf = list(history[history_pos] if history_pos < len(history) else saved_draft)
                                cursor = len(buf)
                elif data in (b"\n", b"\r") and not paste:
                    self._submit("".join(buf))
                    buf.clear()
                    cursor = 0
                    history_pos = None
                elif data in (b"\x7f", b"\b") and not paste:
                    if cursor:
                        cursor -= 1
                        del buf[cursor]
                elif data == b"\x04" and not paste:
                    if not buf:
                        return
                    if cursor < len(buf):
                        del buf[cursor]
                elif data in (b"\x01", b"\x05") and not paste:
                    cursor = 0 if data == b"\x01" else len(buf)
                elif data == b"\x15" and not paste:
                    del buf[:cursor]
                    cursor = 0
                else:
                    value = decoder.decode(data)
                    value = value.replace("\r", "\n") if paste else value
                    chars = [char for char in value if char.isprintable() or (paste and char in "\n\t")]
                    buf[cursor:cursor] = chars
                    cursor += len(chars)
                    if paste:
                        continue
                self._set_draft("".join(buf), cursor)
        finally:
            if paste_mode:
                paste_output.write("\x1b[?2004l")
                paste_output.flush()
            try:
                termios.tcsetattr(fd, termios.TCSANOW, old)
            except termios.error:
                pass
            self._mark_eof()


def _meaningful(lines) -> list[str]:
    return [line.strip() for line in lines if line.strip()]


def _is_exit(lines: list[str]) -> bool:
    return any(line in {"/exit", "/quit"} for line in lines)


def _session_result(result) -> dict:
    if isinstance(result, dict):
        return result
    return {"role": "exit", "content": "SessionEnded", "result": result}
