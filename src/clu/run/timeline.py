"""A compact interactive transcript with a live step and expandable history."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from clu.agents.effort import tool_outcome
from clu.run.display import TerminalDisplay, _render_markdown


def safe_text(value) -> str:
    # Model text and process output are data, never terminal control sequences.
    return "".join(
        char for char in str(value)
        if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cf", "Cs"}
    )


def short(value, limit=150) -> str:
    value = " ".join(safe_text(value).split())
    return value if len(value) <= limit else value[:max(0, limit - 1)] + "…"


class TimelineDisplay(TerminalDisplay):
    """One scrollback timeline with a live footer; no split panes."""

    def __init__(self, stream, **kwargs):
        super().__init__(stream, **kwargs)
        self._lock = threading.RLock()
        self._tty = bool(getattr(stream, "isatty", lambda: False)())
        self._sidecar = None
        self._steps = []
        self._active = None
        self._model_start = None
        self._pending = []
        self._footer_lines = 0
        self._quick = False
        self._cursor = 0
        self._live_intent = ""
        self._effort = ""

    def bind_session(self, path: Path, *, resume: bool = False):
        self._sidecar = Path(path).with_suffix(".timeline.json")
        if not resume:
            self._sidecar.unlink(missing_ok=True)
            return
        try:
            saved = json.loads(self._sidecar.read_text())
            self._steps = [
                row for row in saved[-100:] if isinstance(row, dict)
                and type(row.get("id")) is int and isinstance(row.get("title"), str)
            ] if isinstance(saved, list) else []
        except (OSError, ValueError):
            return
        for row in self._steps:
            if row.get("state") == "running":
                row.update(state="interrupted", result="Previous session ended during this step.")
        if self._steps and self.verbosity != "quiet":
            self._write(f"Resumed · {len(self._steps)} earlier steps")
            self.show_timeline(last=5)

    def _persist(self):
        if self._sidecar is None:
            return
        path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=self._sidecar.parent, encoding="utf-8", delete=False) as out:
                path = Path(out.name)
                json.dump(self._steps, out, ensure_ascii=False, default=str)
            os.replace(path, self._sidecar)
        except OSError:
            pass
        finally:
            if path is not None:
                path.unlink(missing_ok=True)

    def reset_timeline(self):
        with self._lock:
            self._steps.clear()
            self._persist()

    def show_banner(self):
        if self.verbosity != "quiet":
            self._write("Clu  ·  /help for commands")

    def show_session(self, label):
        if self.verbosity != "quiet":
            self._write(self._dim(f"Session · {short(label)}"))

    def close_composer(self):
        with self._lock:
            self._clear_steer_line_unlocked()
            self._steer_live = False
            self.stream.flush()

    def show_resumed(self, messages):
        if self.verbosity == "quiet":
            return
        latest = next((
            message.get("content") for message in reversed(messages)
            if message.get("role") == "user" and isinstance(message.get("content"), str)
        ), None)
        if latest:
            self._write("Resumed request  " + short(latest))

    def show_request(self, task):
        if self.verbosity != "quiet" and task.strip():
            self._write("\nYou  " + short(task))

    def begin_model(self, effort):
        with self._lock:
            self._quick = effort == "quick"
            self._effort = effort or ""
            self._live_intent = ""
            self._model_start = time.monotonic()
            self._refresh()

    def on_step_intent(self, text):
        with self._lock:
            self._live_intent = short(text)
            self._refresh()

    def begin_step(self, message):
        calls = [call for call in message.get("tool_calls", []) if call.get("name") not in {"work_progress"}]
        if not calls:
            return
        with self._lock:
            text = self._live_intent or message.get("step_intent") or message.get("content")
            title = short(text) if isinstance(text, str) else ""
            if not title:
                title = self._fallback(calls)
            ident = (self._steps[-1]["id"] if self._steps else 0) + 1
            self._active = {
                "id": ident, "title": title, "state": "running", "result": "",
                "actions": [self._action(call, {}, "queued") for call in calls[:32]],
            }
            self._steps.append(self._active)
            self._steps = self._steps[-100:]
            self._persist()
            self._refresh()

    @staticmethod
    def _fallback(calls):
        if all(call.get("name") == "bash" for call in calls):
            commands = " ".join(str(call.get("args", {}).get("command", "")) for call in calls)
            if re.search(r"\b(?:pytest|unittest|cargo test|go test|npm test|make test)\b", commands):
                return "Run tests"
            if all(re.match(r"\s*(?:rg|grep|ls|cat|sed -n|head|tail|git (?:diff|status|log))\b",
                            str(call.get("args", {}).get("command", ""))) for call in calls):
                return "Inspect the workspace"
            return "Run shell commands" if len(calls) > 1 else "Run a shell command"
        return f"Use {calls[0].get('name', 'tool')}" if len(calls) == 1 else f"Run {len(calls)} actions"

    def end_step(self, actions, *, interrupted=False, timed_out=False):
        with self._lock:
            row, self._active = self._active, None
            elapsed = time.monotonic() - self._model_start if self._model_start is not None else 0
            self._model_start = None
            self._live_intent = ""
            if row is None:
                if not interrupted and not timed_out:
                    self._refresh()
                    return
                ident = (self._steps[-1]["id"] if self._steps else 0) + 1
                row = {"id": ident, "title": "Prepare the next step", "actions": []}
                self._steps = [*self._steps[-99:], row]
            counts = {}
            completed = []
            for entry in actions:
                if entry.get("name") == "work_progress":
                    continue
                content = entry.get("content")
                if not isinstance(content, dict):
                    content = {"output": content}
                outcome = tool_outcome(content)
                counts[outcome] = counts.get(outcome, 0) + 1
                if len(completed) < 32:
                    completed.append(self._action(entry, content, outcome))
            if completed:
                row["actions"] = completed
            else:
                for action in row["actions"]:
                    action["outcome"] = "skipped"
            if timed_out:
                state = "timed out"
            elif interrupted:
                state = "interrupted"
            elif not counts:
                state = "skipped"
            else:
                state = next((value for value in ("interrupted", "timed out", "failed", "pending") if value in counts), "complete")
            descriptions = []
            for outcome, count in counts.items():
                label = "completed" if outcome == "complete" else outcome
                descriptions.append(f"{count} {'action' if count == 1 else 'actions'} {label}")
            result = " · ".join(descriptions) or ("Interrupted" if interrupted else "No actions executed")
            if len(completed) == 1 and state == "complete":
                test_summary = self._test_summary(completed[0])
                if test_summary:
                    result = test_summary
            if timed_out:
                result = "Time limit reached"
            elif interrupted and "interrupted" not in counts:
                result = "Interrupted · " + result
            row.update(state=state, result=result, elapsed=round(elapsed, 1))
            self._persist()
            if self.verbosity != "quiet":
                self._write(self._row_text(row))
                if self.expand:
                    self.show_details(str(row["id"]))

    @staticmethod
    def _test_summary(action):
        if action["name"] != "bash" or not re.search(r"\b(?:pytest|unittest)\b", action["input"]):
            return None
        output = action["output"]
        matches = re.findall(r"(?:^|\s)(\d+) passed(?:\s|,|$)", output, re.M)
        if matches:
            return f"{matches[-1]} tests passed"
        matches = re.findall(r"^Ran (\d+) tests? in ", output, re.M)
        if matches and re.search(r"^OK(?:\s|$)", output, re.M):
            return f"{matches[-1]} tests passed"
        return None

    def _action(self, call, content, outcome):
        args = call.get("args") or {}
        command = args.get("command") if isinstance(args, dict) else None
        return {
            "name": short(call.get("name", "tool")),
            "input": safe_text(command if isinstance(command, str) else json.dumps(args, default=str))[:4000],
            "output": self._tool_output(content) if content else "",
            "outcome": outcome,
            "exit_code": content.get("exit_code"),
        }

    @staticmethod
    def _tool_output(content):
        streams = [safe_text(content[key]) for key in ("stdout", "stderr") if content.get(key)]
        if streams:
            output = "\n".join(streams)
        else:
            output = safe_text(json.dumps(content, ensure_ascii=False, default=str))
        return output[:6000] + ("\n… output shortened" if len(output) > 6000 else "")

    def _row_text(self, row):
        icons = {"complete": "✓", "interrupted": "■", "failed": "!", "timed out": "!", "pending": "○", "running": "●"}
        glyph = icons.get(row.get("state"), "–") if self.unicode else "*"
        heading = short(row["title"], max(12, self._width() - 8))
        tail = f"  {row.get('result') or 'Running'} · /details {row['id']}"
        return f"{glyph} {heading}\n" + self._dim(short(tail, self._width()))

    def status_text(self):
        with self._lock:
            if self._active is not None:
                return f"{self._active['title']} · {self._elapsed():.0f}s"
            if self._model_start is not None:
                return f"{self._live_intent or 'Preparing the next step'} · {self._elapsed():.0f}s"
            return ""

    def _elapsed(self):
        return time.monotonic() - self._model_start if self._model_start is not None else 0

    def show_timeline(self, *, last=10):
        with self._lock:
            rows = [self._row_text(row) for row in self._steps[-last:]]
        self._write("\n".join(rows) if rows else "No steps recorded yet.")

    def show_details(self, query=""):
        with self._lock:
            if not query.strip():
                row = self._steps[-1] if self._steps else None
            elif query.strip().isdecimal():
                row = next((item for item in self._steps if str(item["id"]) == query.strip()), None)
            else:
                self._write("Usage: /details [step number]")
                return
            if row is None:
                self._write("No details for that step.")
                return
            lines = [self._row_text(row)]
            for action in row.get("actions", []):
                status = action["outcome"]
                if action["exit_code"] is not None:
                    status += f" · exit {action['exit_code']}"
                lines.extend((f"  {action['name']} · {status}", f"  {action['input']}", action["output"]))
            self._write("\n".join(lines))

    def on_activity(self, activity):
        pass

    def on_context(self, messages):
        pass

    def on_tool_call(self, tool_call):
        with self._lock:
            if self._active is not None:
                for action in self._active["actions"]:
                    if action["name"] == tool_call.get("name") and action["outcome"] == "queued":
                        action["outcome"] = "running"
                        break

    def on_tool_output(self, stream_name, line):
        with self._lock:
            for action in self._active["actions"] if self._active is not None else ():
                if action["outcome"] == "running":
                    action["output"] = (action["output"] + safe_text(line).rstrip("\n") + "\n")[-6000:]
                    break

    def on_tool(self, name, args, content):
        with self._lock:
            for index, action in enumerate(self._active["actions"] if self._active is not None else ()):
                if action["name"] == name and action["outcome"] == "running":
                    result = content if isinstance(content, dict) else {"output": content}
                    self._active["actions"][index] = self._action({"name": name, "args": args}, result, tool_outcome(result))
                    break

    def on_status(self, text):
        # Provider/retry details stay out of the primary transcript. A pulse
        # merely refreshes elapsed time instead of leaving repeating log lines.
        with self._lock:
            self._refresh()

    def on_local_output(self, message):
        self._write(safe_text(message))

    def show_pending(self, pending):
        with self._lock:
            self._pending = pending
            self._refresh()

    def note_steer_queued(self, text):
        self._write("Stopping current step · next: " + short(text))

    def note_stopping(self):
        self._write("Stopping current step…")

    def show_applied(self, text):
        if self.verbosity != "quiet":
            self._write("→ Follow-up  " + short(text))

    def set_steer_draft(self, text: str, cursor=None):
        self._cursor = len(text) if cursor is None else cursor
        super().set_steer_draft(text)

    def on_turn_result(self, result, **kwargs):
        content = safe_text(result.get("content", ""))
        if result.get("role") == "interrupted":
            self._write("■ " + content)
        else:
            heading = "" if self.verbosity == "quiet" else "\nClu\n"
            self._write(heading + _render_markdown(content, color=self.color, width=self._width()))
        if result.get("work_progress"):
            self.show_work_progress(result)

    def finish_session(self, payload):
        self.close_composer()
        if self.verbosity != "quiet":
            self._write("Session closed · clu --resume-latest")

    def show_work_progress(self, result):
        for item in result.get("work_progress", []):
            tail = f" · {item['next_action']}" if item.get("next_action") else ""
            self._write(f"  {item['state'].capitalize()}: {safe_text(item['outcome'] + tail)}")
        if result.get("next_step"):
            self._write("  Next: " + safe_text(result["next_step"]))

    def _refresh(self):
        if self._tty and self._steer_live:
            self._draw_steer_unlocked(with_hint=False)

    def _clear_steer_line_unlocked(self):
        if not self._tty:
            return
        if self._steer_on_line:
            self.stream.write("\r\033[2K")
            for _ in range(self._footer_lines):
                self.stream.write("\033[1A\r\033[2K")
        self._steer_on_line = False
        self._footer_lines = 0

    def _draw_steer_unlocked(self, *, with_hint):
        if not self._tty:
            return
        self._clear_steer_line_unlocked()
        width = self._width()
        if self.verbosity != "quiet" and self._pending:
            ident, value = self._pending[0]
            more = f" (+{len(self._pending)-1})" if len(self._pending) > 1 else ""
            self.stream.write(self._dim(short(f"Next up #{ident}{more} · {value}", width - 1)) + "\n")
            self._footer_lines += 1
        if self.verbosity != "quiet" and self._model_start is not None and not self._quick:
            action = self._active["title"] if self._active else (self._live_intent or "Preparing the next step")
            self.stream.write(self._dim(short(f"● {action} · {self._elapsed():.0f}s", width - 1)) + "\n")
            self._footer_lines += 1
        label = "› " if self.unicode else "> "
        draft = safe_text(self._steer_draft).replace("\n", "↵")
        offset = max(0, self._cursor - max(1, (width - len(label) - 4) // 2)) if len(draft) >= width - len(label) else 0
        visible = draft[offset:offset + max(1, width - len(label) - 2)]
        self.stream.write(self._encode_stream_text(label + visible))
        back = max(0, len(visible) - (self._cursor - offset))
        if back:
            self.stream.write(f"\033[{back}D")
        self.stream.flush()
        self._steer_on_line = True
