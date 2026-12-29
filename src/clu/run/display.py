from __future__ import annotations

"""Terminal and machine-readable presentations for a Clu run.

The terminal view is intentionally a transcript, not a full-screen TUI: output
is stable in terminals, logs, and copy/paste. Intermediate activity is brief;
the final answer is visibly separated and printed exactly once per run/turn.
"""

import inspect
import json
import os
import re
import shutil
import textwrap
import unicodedata
import threading
import time
from pathlib import Path
from typing import TextIO


class PlainDisplay:
    """Print a run payload as JSON. Does not wrap the agent."""

    def __init__(self, stream: TextIO):
        self.stream = stream

    def on_context(self, messages: list[dict]) -> None: pass
    def on_model_message(self, message: dict) -> None: pass
    def on_tool(self, name: str, args: dict, content: dict) -> None: pass
    def on_tool_call(self, tool_call: dict) -> None: pass
    def on_tool_output(self, stream_name: str, line: str) -> None: pass
    def on_status(self, text: str) -> None: pass
    def on_activity(self, activity: str) -> None: pass
    def begin_tool(self) -> None: pass
    def prompt_steer(self, state: str | None = None) -> None: pass
    def show_banner(self) -> None: pass

    def on_turn_result(self, result: dict, *, cost_usd: float, loops: int, tool_calls: list) -> None: pass
    def finish_session(self, payload: dict) -> None: pass

    def finish(self, payload: dict) -> None:
        self.stream.write(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n")
        self.stream.flush()


class TerminalDisplay:
    """Readable live transcript with a distinct final answer and usage footer."""

    def __init__(self, stream: TextIO, expand: bool = False, color: bool | None = None, verbosity: str = "normal"):
        if verbosity not in {"quiet", "normal", "verbose"}:
            raise ValueError("verbosity must be quiet, normal, or verbose")
        self.stream = stream
        self.expand = expand
        self.verbosity = verbosity
        is_tty = bool(getattr(stream, "isatty", lambda: False)())
        self.color = (is_tty and "NO_COLOR" not in os.environ) if color is None else color
        try:
            encoding = getattr(stream, "encoding", None) or "utf-8"
            "▸ … · ─".encode(encoding)
            self.unicode = True
        except (UnicodeEncodeError, LookupError):
            self.unicode = False
        self.pulse_seconds = 3.0
        self.cost_usd = 0.0
        self.cost_known = False
        self.usage: dict[str, int] = {}
        self.model_name = ""
        self._lock = threading.Lock()
        self._pending_calls: set[tuple] = set()
        self._seen_model_call_ids: set[str] = set()
        self._live_lines = 0
        self._command_details: dict[int, dict] = {}
        self._active_detail_id: int | None = None
        self._next_detail_id = 0
        self._max_details = 100
        self._last_call = ""
        self._seen_tool_call_ids: set[str] = set()
        self._turn_number = 0
        self._context_count = 0
        self._tool_count = 0
        self._started = time.monotonic()
        # Live steer line: redrawn after status/tool output so it stays visible
        # while the agent is busy. Draft text is whatever the person has typed.
        self._steer_live = False
        self._steer_state = "idle"
        self._steer_draft = ""
        self._steer_on_line = False

    def on_activity(self, activity: str) -> None:
        if self.verbosity == "quiet":
            return
        if activity == "thinking":
            self._pending_calls.clear()
            self._turn_number += 1
            state = f"now  {self._progress_cost()}  thinking"
            if self._last_call:
                state += f" · after {self._last_call}"
            self._write(self._dim(state))
        else:
            self._write(self._dim(f"now  {self._money()}  {activity}"))

    def on_status(self, text: str) -> None:
        if self.verbosity == "quiet":
            return
        line = _one_line(str(text), 120)
        if line:
            self._write(self._dim(f"  · {line}"))

    def on_tool_call(self, tool_call: dict) -> None:
        if self.verbosity == "quiet":
            return
        if not isinstance(tool_call, dict):
            return
        name = str(tool_call.get("name") or "tool")
        args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
        preview = _args_preview(args)
        call_id = tool_call.get("call_id")
        if call_id is not None:
            call_id = str(call_id)
            if call_id in self._seen_model_call_ids:
                return
            self._seen_model_call_ids.add(call_id)
        key = (name, preview)
        if call_id is None and key in self._pending_calls:
            # The native model hook already rendered this same call; the tool
            # wrapper's callback omits call_id, so consume that duplicate.
            self._pending_calls.discard(key)
            return
        self._pending_calls.add(key)
        self._tool_count += 1
        self._last_call = f"{name}  {preview}".rstrip()
        label = f"  {'▸' if self.unicode else '->'} {name}"
        if preview:
            label += f"  {_one_line(preview, max(20, self._width() - len(name) - 8))}"
        if name == "bash" and isinstance(args.get("command"), str):
            detail_id = self._next_detail_id + 1
            self._next_detail_id = detail_id
            self._command_details[detail_id] = {
                "title": f"Command: {name}",
                "command": args["command"],
                "args": args,
                "output": "",
                "exit_code": None,
            }
            self._active_detail_id = detail_id
            while len(self._command_details) > self._max_details:
                oldest = next(iter(self._command_details))
                del self._command_details[oldest]
                if oldest == self._active_detail_id:
                    self._active_detail_id = None
            label += f"  $ {_one_line(args['command'], max(24, self._width() - len(label) - 8))}"
            label += f"  [/details {detail_id}]"
        else:
            detail_id = self._store_detail(f"Tool: {name}", args)
            label += f"  [details {detail_id}: /details {detail_id}]"
        self._write(self._dim(label))

    def begin_tool(self) -> None:
        self._live_lines = 0

    def on_tool_output(self, stream_name: str, line: str) -> None:
        if self._active_detail_id is not None:
            detail = self._command_details.get(self._active_detail_id)
            if detail is not None:
                existing = detail.get("output", "")
                detail["output"] = (existing + ("" if not existing else "\n") + str(line).rstrip())[-20000:]
        if self.verbosity == "quiet" or not line.strip():
            return
        self._live_lines += 1
        if self.verbosity == "verbose" and not self.expand:
            if self._live_lines == 1 or self._live_lines % 25 == 0:
                self._write(self._dim(f"    output streaming ({self._live_lines} lines)"))
            return
        if self.expand or self._live_lines == 1:
            prefix = ("|" if stream_name == "stdout" else "| stderr") if self.expand else ("│" if self.unicode else "|")
            self._write(self._dim(f"    {prefix} {_one_line(line.rstrip(), max(20, self._width() - 16))}"))

    def prompt_steer(self, state: str | None = None) -> None:
        if state is None:
            state = "idle"
        if state not in {"idle", "busy"}:
            raise ValueError("steer state must be idle or busy")
        state_changed = state != self._steer_state or not self._steer_live
        self._steer_state = state
        if self.cost_usd:
            self.cost_known = True
        self._steer_live = True
        with self._lock:
            self._draw_steer_unlocked(with_hint=state_changed)

    def set_steer_draft(self, text: str) -> None:
        self._steer_draft = str(text or "")
        if self._steer_live:
            with self._lock:
                self._draw_steer_unlocked(with_hint=False)

    def note_steer_queued(self, text: str) -> None:
        """Confirm a steer interrupted the current turn and will be applied next."""
        line = str(text or "").strip()
        self._steer_draft = ""
        self._steer_state = "busy"
        self._steer_live = True
        with self._lock:
            self._clear_steer_line_unlocked()
            if self.verbosity != "quiet" and line:
                queued = f"interrupting · queued next: {_one_line(line, max(20, self._width() - 32))}"
                self.stream.write(self._encode_stream_text(self._dim(queued)) + "\n")
            self._draw_steer_unlocked(with_hint=False)

    def clear_steer(self) -> None:
        with self._lock:
            self._clear_steer_line_unlocked()
            self._steer_live = False
            self._steer_draft = ""

    def on_context(self, messages: list[dict]) -> None:
        if self.verbosity == "quiet" and not self.expand:
            return
        self._context_count = len(messages)
        self._write(self._dim(f"  Context sent: {len(messages)} messages"))
        if self.expand:
            safe = [
                {k: message[k] for k in ("role", "name", "content") if k in message}
                for message in messages if isinstance(message, dict)
            ]
            self._write(self._dim(json.dumps(safe, indent=2, ensure_ascii=False, default=str)))

    def on_model_message(self, message: dict) -> None:
        extra = message.get("extra") if isinstance(message.get("extra"), dict) else {}
        cost = extra.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0:
            self.cost_usd = max(self.cost_usd, float(cost))
            self.cost_known = True
        usage = extra.get("usage")
        if isinstance(usage, dict):
            # Sum only canonical totals; details are nested/overlapping by provider.
            for key in ("input_tokens", "output_tokens", "prompt_tokens", "completion_tokens"):
                value = usage.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    self.usage[key] = self.usage.get(key, 0) + value
        self.model_name = str(extra.get("model") or self.model_name)
        evidence = message.get("evidence")
        if isinstance(evidence, str) and evidence.strip():
            if self.verbosity == "verbose":
                self._write(self._dim("  Reasoning summary: " + (_one_line(evidence, 180) if not self.expand else evidence)))

    def on_tool(self, name: str, args: dict, content: dict) -> None:
        self._pending_calls.discard((name, _args_preview(args)))
        if name == "bash" and self._active_detail_id is not None:
            detail = self._command_details.get(self._active_detail_id)
            if detail is not None:
                detail["exit_code"] = content.get("exit_code") if isinstance(content, dict) else None
                if isinstance(content, dict):
                    output = "\n".join(x for x in (content.get("stdout"), content.get("stderr")) if isinstance(x, str))
                    detail["output"] = output[-20000:]
                    detail["result"] = content
            self._active_detail_id = None
        stdout = content.get("stdout") if isinstance(content, dict) else None
        if self.verbosity == "quiet" and not (isinstance(content, dict) and (content.get("exit_code") not in (None, 0) or content.get("ok") is False)):
            return
        if isinstance(stdout, str) and (stdout.startswith(("diff --git ", "--- ")) or _is_markdown_table(stdout)):
            rendered = _render_diff(stdout, color=self.color) if stdout.startswith(("diff --git ", "--- ")) else _render_table(stdout, width=self._width())
            detail_id = self._store_detail(f"Result: {name}", content)
            self._write(self._dim(f"  Result · {name}  [details {detail_id}: /details {detail_id}]"))
            self._write(rendered)
            return
        if isinstance(stdout, str) and _is_presentation(stdout):
            if self.expand:
                self._write(self._dim(f"  Result · {name}"))
                rendered = _render_markdown(stdout, color=self.color, width=self._width())
                if len(rendered.splitlines()) > 16:
                    self._write("\n".join(rendered.splitlines()[:16]) + "\n  … use /details for full output")
                else:
                    self._write(rendered)
            else:
                detail_id = self._store_detail(f"Result: {name}", content)
                self._write(self._dim(f"  Result · {name}  [details {detail_id}: /details {detail_id}]"))
                self._write(self._dim(f"    type /details {detail_id} to expand"))
            return
        if self.expand:
            self._write(self._dim(f"  Result · {name}"))
            self._write(json.dumps(content, indent=2, ensure_ascii=False, default=str))
            return
        summary = ""
        if isinstance(content, dict):
            if content.get("exit_code") not in (None, 0):
                summary = f"exit code {content['exit_code']}"
            elif content.get("timed_out") or content.get("interrupted"):
                summary = "timed out" if content.get("timed_out") else "interrupted"
            elif content.get("ok") is False or content.get("isError") is True:
                summary = _one_line(str(content.get("error") or "failed"), 100)
        size = len(json.dumps(content, ensure_ascii=False, default=str))
        suffix = f" · {summary}" if summary else ""
        if summary and self.verbosity != "quiet":
            detail_id = self._store_detail(f"Result: {name}", content)
            self._write(self._dim(f"  Tool error: {name}{suffix}  [details {detail_id}: /details {detail_id}]"))
        elif self.verbosity == "verbose":
            self._write(self._dim(f"  Completed {name} · {size} chars"))
        elif self.verbosity != "quiet":
            # Successful bash calls already have a compact call row and are
            # linked to the command details entry created in on_tool_call.
            if isinstance(content, dict) and "exit_code" in content:
                return
            detail_id = self._store_detail(f"Result: {name}", content)
            self._write(self._dim(f"  Result · {name} · {size} chars  [details {detail_id}: /details {detail_id}]"))

    def _store_detail(self, title: str, content) -> int:
        self._next_detail_id += 1
        detail_id = self._next_detail_id
        self._command_details[detail_id] = {"title": title, "content": content}
        while len(self._command_details) > self._max_details:
            oldest = next((key for key in self._command_details if key != self._active_detail_id), None)
            if oldest is None:
                break
            self._command_details.pop(oldest)
        return detail_id

    def show_details(self, query: str = "") -> None:
        """Expand a tool/command record by number; default to the latest record."""
        if not self._command_details:
            self._write("No tool details yet.")
            return
        if query.strip():
            try:
                detail_id = int(query.strip())
            except ValueError:
                self._write("Usage: /details [number]")
                return
            detail = self._command_details.get(detail_id)
            if detail is None:
                self._write(f"Details {detail_id} are unavailable (history is bounded).")
                return
            selected = [(detail_id, detail)]
        else:
            detail_id = next(reversed(self._command_details))
            selected = [(detail_id, self._command_details[detail_id])]
        for detail_id, detail in selected:
            self._write(f"--- details {detail_id}: {detail.get('title', 'tool')} ---")
            if "command" in detail:
                self._write("command:\n" + str(detail.get("command", "")))
                if detail.get("args"):
                    self._write("arguments:\n" + json.dumps(detail["args"], indent=2, ensure_ascii=False, default=str))
                self._write("output:\n" + str(detail.get("output", "")))
                if detail.get("exit_code") is not None:
                    self._write(f"exit code: {detail['exit_code']}")
                if detail.get("result"):
                    self._write("result:\n" + json.dumps(detail["result"], indent=2, ensure_ascii=False, default=str))
            else:
                self._write(json.dumps(detail.get("content"), indent=2, ensure_ascii=False, default=str))

    def show_banner(self) -> None:
        """Print a banner(1)-style CLU masthead once at interactive startup."""
        if self.verbosity == "quiet":
            return
        # Hand-rolled figlet-style block letters (ASCII only — no font deps).
        for line in (
            " #####  #       #    #",
            "#     # #       #    #",
            "#       #       #    #",
            "#       #       #    #",
            "#       #       #    #",
            "#     # #       #    #",
            " #####  #######  ####",
        ):
            self._write(line)
        sep = " · " if self.unicode else " - "
        self._write(self._dim(f"local coding agent{sep}type /help"))
        self._write("")

    def on_turn_result(self, result: dict, *, cost_usd: float, loops: int, tool_calls: list) -> None:
        """Render an interactive answer and label cumulative metrics clearly."""
        if self.verbosity != "quiet":
            self._write("\nturn answer")
        content = result.get("content", "") if isinstance(result, dict) else str(result)
        self._write(_render_markdown(str(content), color=self.color, width=self._width()))
        if self.verbosity != "quiet":
            self._write(self._dim(self._summary({"cost_usd": cost_usd, "loops": loops, "tool_calls": tool_calls}) + "  · session to date"))

    def finish_session(self, payload: dict) -> None:
        if self.verbosity == "quiet":
            return
        self._write("\nSession closed")
        resume = payload.get("resume_command")
        if isinstance(resume, str) and resume and self.verbosity != "quiet":
            self._write(self._dim(f"Continue with: {resume}"))

    def finish(self, payload: dict) -> None:
        result = payload.get("result") or {}
        if not isinstance(result, dict):
            result = {"role": "assistant", "content": str(result)}
        content = result.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content, indent=2, ensure_ascii=False, default=str)
        else:
            content = _render_markdown(content, color=self.color, width=self._width())
        attachments = result.get("images") or result.get("attachments") or []
        if isinstance(attachments, list):
            image_lines = []
            for image in attachments:
                if isinstance(image, str):
                    image_lines.append(f"[image: {_image_fallback(image)}]")
                elif isinstance(image, dict):
                    ref = image.get("path") or image.get("url") or image.get("name")
                    if ref:
                        image_lines.append(f"[{image.get('mime_type', 'image')}: {_image_fallback(str(ref))}]")
            if image_lines:
                content = (content + "\n" if content else "") + "\n".join(image_lines)
        final = "stopped" if result.get("role") == "exit" else "final"
        if self.verbosity != "quiet":
            self._write("\n" + (self._green(final) if final == "final" else final))
        if content.strip():
            self._write(content.rstrip())
        if self.verbosity != "quiet":
            self._write(self._dim(self._summary(payload)))
        resume = payload.get("resume_command")
        if isinstance(resume, str) and resume and self.verbosity != "quiet":
            self._write(self._dim(f"Continue with: {resume}"))

    def _summary(self, payload: dict) -> str:
        cost = payload.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0:
            cost_text = f"${float(cost):.4f}".rstrip("0").rstrip(".")
        elif self.cost_known:
            cost_text = self._money()
        else:
            cost_text = "cost n/a"
        loops = payload.get("loops")
        tools = payload.get("tool_calls")
        tool_count = len(tools) if isinstance(tools, list) else self._tool_count
        parts = []
        if loops is not None:
            parts.append(f"{loops} model calls")
        parts.extend((f"{tool_count} tools", cost_text))
        input_tokens = self.usage.get("input_tokens", self.usage.get("prompt_tokens"))
        output_tokens = self.usage.get("output_tokens", self.usage.get("completion_tokens"))
        if input_tokens is not None or output_tokens is not None:
            parts.append(f"{input_tokens or 0} in / {output_tokens or 0} out tokens")
        model = payload.get("model") or self.model_name
        if model:
            parts.append(str(model))
        parts.append(f"{time.monotonic() - self._started:.1f}s")
        return "  ·  ".join(parts)

    def _width(self) -> int:
        try:
            columns = os.get_terminal_size(self.stream.fileno()).columns
        except (AttributeError, OSError, ValueError):
            columns = 0
        return columns or shutil.get_terminal_size((100, 24)).columns or 100

    def _money(self) -> str:
        if self.cost_known or self.cost_usd:
            return f"${self.cost_usd:.4f}".rstrip("0").rstrip(".")
        return "cost n/a"

    def _progress_cost(self) -> str:
        # Before a model has returned usage, the display tracks the historical
        # CLI convention of an unpriced run as $0; the footer reports n/a.
        return self._money() if self.cost_known else "$0"

    def _green(self, text: str) -> str:
        return f"\033[1;32m{text}\033[0m" if self.color else text

    def _dim(self, text: str) -> str:
        return f"\033[2m{text}\033[0m" if self.color else text

    def _steer_label(self) -> str:
        return "steer › " if self.unicode else "steer > "

    def _steer_hint(self) -> str:
        if self._steer_state == "busy":
            return f"{self._money()}  ·  applies after this step"
        return f"{self._money()}  ·  enter a message (/help for commands)"

    def _clear_steer_line_unlocked(self) -> None:
        if not self._steer_on_line:
            return
        # Erase the live prompt so log lines do not land mid-input.
        self.stream.write("\r\033[2K")
        self._steer_on_line = False

    def _encode_stream_text(self, text: str) -> str:
        if self.unicode:
            return text
        try:
            encoding = getattr(self.stream, "encoding", None) or "ascii"
            return text.encode(encoding, errors="replace").decode(encoding)
        except LookupError:
            return text.encode("ascii", errors="replace").decode("ascii")

    def _draw_steer_unlocked(self, *, with_hint: bool) -> None:
        self._clear_steer_line_unlocked()
        if with_hint and self.verbosity != "quiet":
            hint = self._encode_stream_text(self._dim(self._steer_hint()))
            self.stream.write(hint + "\n")
        prompt = self._encode_stream_text(self._steer_label() + self._steer_draft)
        self.stream.write(prompt)
        self.stream.flush()
        self._steer_on_line = True

    def _write(self, text: str) -> None:
        text = self._encode_stream_text(text)
        with self._lock:
            self._clear_steer_line_unlocked()
            self.stream.write(text + "\n")
            self.stream.flush()
            if self._steer_live:
                self._draw_steer_unlocked(with_hint=False)


class _DisplayModel:
    def __init__(self, model, display: TerminalDisplay):
        self._model = model
        self._display = display

    def call(self, messages, **kwargs):
        kwargs = dict(kwargs)
        kwargs["on_tool_call"] = self._display.on_tool_call
        kwargs["on_status"] = self._display.on_status
        if hasattr(self._display, "on_step_intent"):
            try:
                parameters = inspect.signature(self._model.call).parameters
            except (TypeError, ValueError):
                parameters = {}
            if "on_step_intent" in parameters or any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()
            ):
                kwargs["on_step_intent"] = self._display.on_step_intent
        self._display.on_activity("thinking")
        self._display.on_context(messages)
        return_message = _pulse(self._display, "waiting for model", lambda: self._model.call(messages, **kwargs))
        self._display.on_model_message(return_message)
        return return_message


class _DisplayTool:
    def __init__(self, tool, display: TerminalDisplay):
        self._tool = tool
        self._display = display
        self.name = tool.name
        if hasattr(tool, "schema"):
            self.schema = tool.schema

    @property
    def interrupt_event(self):
        # Expose cancellation hooks on wrapped tools (notably BashTool) to the
        # interactive agent without coupling the agent to this decorator.
        return self._tool.interrupt_event

    @interrupt_event.setter
    def interrupt_event(self, event):
        self._tool.interrupt_event = event

    def call(self, args):
        preview = _args_preview(args) if isinstance(args, dict) else ""
        self._display.on_activity(f"{self.name}  {preview}".rstrip())
        self._display.on_tool_call({"name": self.name, "args": args if isinstance(args, dict) else {}})
        self._display.begin_tool()
        previous = getattr(self._tool, "on_output", None)
        self._tool.on_output = self._display.on_tool_output
        try:
            content = _pulse(self._display, "tool still running", lambda: self._tool.call(args))
        finally:
            self._tool.on_output = previous
        self._display.on_tool(self.name, args, content)
        return content


def _pulse(display: TerminalDisplay, status: str, action):
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(display.pulse_seconds):
            display.on_status(status)

    worker = threading.Thread(target=beat, daemon=True)
    worker.start()
    try:
        return action()
    finally:
        stop.set()
        worker.join(timeout=0.2)


def attach_display(agent, display):
    """Wrap model/tools for live display; leave agent behavior untouched in JSON mode."""
    if isinstance(display, PlainDisplay):
        return agent
    agent.model = _DisplayModel(agent.model, display)
    agent.terminal_display = display
    from clu.agents.subagent import SubagentTool

    for tool in list(agent.tools.values()):
        if isinstance(tool, SubagentTool) and not hasattr(display, "begin_step"):
            original = tool.agent_factory

            def factory(*args, original=original, display=display, **kwargs):
                return attach_display(original(*args, **kwargs), display)

            tool.agent_factory = factory
        agent.tool_registry.install_runtime(_DisplayTool(tool, display))
    return agent


_FENCE = re.compile(r"```([\w+-]*)\n(.*?)```", re.DOTALL)


def render_rich_text(text: str, *, color: bool, width: int = 100) -> str:
    """Render diff, table and Mermaid text while preserving ordinary Markdown."""
    stripped = text.strip("\n")
    if _is_unified_diff(stripped):
        return _render_diff(stripped, color=color)
    if _is_markdown_table(stripped):
        return _render_table(stripped, width=width)
    if "```" not in text:
        graph = _render_graph(text, width)
        return _render_images(graph if graph is not None else _render_table_blocks(text, width))
    output: list[str] = []
    last = 0
    for match in _FENCE.finditer(text):
        output.append(_render_table_blocks(text[last:match.start()], width))
        kind, body = match.group(1).lower(), match.group(2).strip("\n")
        if kind == "mermaid":
            graph = _render_graph(body, width)
            output.append(graph if graph is not None else "Diagram (Mermaid source):\n" + body)
        elif kind == "diff":
            output.append(_render_diff(body, color=color))
        elif kind in {"", "text", "txt", "plaintext"}:
            output.append("\n".join("    " + line for line in body.splitlines()))
        else:
            output.append(f"Code ({kind}):\n" + "\n".join("    " + line for line in body.splitlines()))
        last = match.end()
    output.append(_render_table_blocks(text[last:], width))
    return _render_images("".join(output))


def _render_markdown(text: str, *, color: bool, width: int) -> str:
    text = render_rich_text(text, color=color, width=width)
    lines = text.splitlines()
    rendered: list[str] = []
    in_code = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            rendered.append("    " + line)
        elif line.startswith("### "):
            rendered.append(line[4:].upper())
        elif line.startswith("## "):
            rendered.append("\n" + line[3:].upper())
        elif line.startswith("# "):
            rendered.append("\n" + line[2:].upper())
        elif re.match(r"^\s*[-*]\s+", line):
            rendered.append(re.sub(r"^(\s*)[-*]\s+", r"\1- ", line))
        else:
            rendered.extend(textwrap.wrap(line, width=max(20, width), replace_whitespace=False) if len(line) > width else [line])
    return "\n".join(rendered)


def _render_images(text: str) -> str:
    """Use a safe textual file reference where this TTY cannot show an image."""
    image_re = re.compile(r"(?<![\w])([^\s<>\"']+\.(?:png|jpe?g|gif|webp|bmp|svg))(?![\w])", re.I)
    def replace(match):
        path = match.group(1).rstrip(".,;:")
        return _image_fallback(path)
    return image_re.sub(replace, text)


def _image_fallback(reference: str) -> str:
    path = Path(reference).expanduser()
    if path.is_file():
        return f"{reference} [image file; open externally]"
    return f"{reference} [image reference; not previewed in this terminal]"


def _render_graph(text: str, width: int = 100) -> str | None:
    """Render simple Mermaid flowchart edges with labels; preserve unknown source."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not re.match(r"^(?:flowchart|graph)\s+(?:TD|TB|BT|LR|RL)\b", lines[0], re.I):
        return None
    direction = lines[0].split()[-1].upper()
    node_re = re.compile(r"^([\w.-]+)(?:\[([^]]*)\]|\(([^)]*)\)|\{([^}]*)\})")
    edge_re = re.compile(r"^([\w.-]+)(?:\[([^]]*)\]|\(([^)]*)\)|\{([^}]*)\})?\s*(?:-->|---|==>|-\.->|--)\s*(?:\|([^|]*)\|\s*)?([\w.-]+)(?:\[([^]]*)\]|\(([^)]*)\)|\{([^}]*)\})?")
    labels: dict[str, str] = {}
    for line in lines[1:]:
        node = node_re.match(line)
        if node:
            labels[node.group(1)] = next((v for v in node.groups()[1:] if v), node.group(1))
    edges = []
    for line in lines[1:]:
        match = edge_re.match(line)
        if not match:
            continue
        source = next((v for v in match.groups()[1:4] if v), labels.get(match.group(1), match.group(1)))
        edge_label = match.group(5)
        target_id = match.group(6)
        target = next((v for v in match.groups()[6:9] if v), labels.get(target_id, target_id))
        edges.append((source, edge_label, target))
    if not edges:
        return "Diagram (Mermaid source; unsupported syntax):\n" + text
    rendered = ["diagram · " + ("left to right" if direction in {"LR", "RL"} else "top to bottom") + ":"]
    for source, edge_label, target in edges:
        line = f"  {source} --{edge_label}--> {target}" if edge_label else f"  {source} --> {target}"
        rendered.append(_truncate(line, width))
    return "\n".join(rendered)


def _is_presentation(text: str) -> bool:
    stripped = text.strip("\n")
    return (
        _is_unified_diff(stripped)
        or _is_markdown_table(stripped)
        or "```" in text
        or bool(re.search(r"(?im)^\s*(?:flowchart|graph)\s+(?:TD|TB|BT|LR|RL)\b", text))
    )


def _is_unified_diff(text: str) -> bool:
    lines = text.splitlines()
    has_header = any(line.startswith(("diff --git ", "--- ")) for line in lines)
    has_hunk = any(line.startswith(("@@", "+++ ")) for line in lines)
    return has_header and has_hunk


def _table_cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith(r"\|"):
        line = line[:-1]
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line)]


def _is_table_separator(line: str) -> bool:
    return bool(line.strip()) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in _table_cells(line))


def _table_start(lines: list[str], index: int) -> bool:
    if index + 1 >= len(lines) or "|" not in lines[index] or "|" not in lines[index + 1]:
        return False
    return _is_table_separator(lines[index + 1]) and len(_table_cells(lines[index])) == len(_table_cells(lines[index + 1]))


def _is_markdown_table(text: str) -> bool:
    rows = text.strip().splitlines()
    return _table_start(rows, 0) and all("|" in row for row in rows)


def _render_table_blocks(text: str, width: int) -> str:
    lines = text.split("\n")
    result = []
    index = 0
    while index < len(lines):
        if not _table_start(lines, index):
            result.append(lines[index])
            index += 1
            continue
        end = index + 2
        columns = len(_table_cells(lines[index]))
        while end < len(lines) and "|" in lines[end] and len(_table_cells(lines[end])) == columns:
            end += 1
        result.append(_render_table("\n".join(lines[index:end]), width))
        index = end
    return "\n".join(result)


def _cell_width(text: str) -> int:
    return sum(
        0 if unicodedata.category(char) in {"Mn", "Me", "Cf"}
        else 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        for char in text
    )


def _wrap_cells(text: str, width: int) -> list[str]:
    lines = []
    line = ""
    for word in text.split():
        if line and _cell_width(line + " " + word) > width:
            lines.append(line)
            line = ""
        if line:
            line += " "
        for char in word:
            if line and _cell_width(line + char) > width:
                lines.append(line)
                line = ""
            line += char
    return [*lines, line] if line or not lines else lines


def _render_table(text: str, width: int = 100) -> str:
    rows = [_table_cells(line) for line in text.splitlines() if line.strip() and not _is_table_separator(line)]
    if not rows:
        return text
    columns = max(map(len, rows))
    rows = [row + [""] * (columns - len(row)) for row in rows]
    widths = [max(max(_cell_width(row[index]) for row in rows), 1) for index in range(columns)]
    available = width - 2 * (columns - 1)
    if available < columns * 4 and sum(widths) > available:
        lines = []
        for index, row in enumerate(rows[1:], 1):
            lines.extend(_wrap_cells(f"Record {index}", width))
            for header, value in zip(rows[0], row):
                lines.extend("  " + line for line in _wrap_cells(f"{header}: {value}", max(2, width - 2)))
        return "\n".join(lines)
    while sum(widths) > available:
        widest = max(range(columns), key=widths.__getitem__)
        widths[widest] -= 1
    output = []
    for row in rows:
        cells = [_wrap_cells(cell, widths[index]) for index, cell in enumerate(row)]
        for row_index in range(max(map(len, cells))):
            parts = []
            for index, column in enumerate(cells):
                value = column[row_index] if row_index < len(column) else ""
                parts.append(value + " " * max(0, widths[index] - _cell_width(value)))
            output.append("  ".join(parts).rstrip())
    return "\n".join(output)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[:limit - 1] + "…"


def _ansi(text: str, code: str, color: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if color else text


def _render_diff(text: str, *, color: bool) -> str:
    output = []
    for line in text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            output.append(_ansi(line, "32", color))
        elif line.startswith("-") and not line.startswith("---"):
            output.append(_ansi(line, "31", color))
        elif line.startswith("@@"):
            output.append(_ansi(line, "36", color))
        else:
            output.append(line)
    return "\n".join(output)


def _args_preview(args: dict) -> str:
    if not isinstance(args, dict) or not args:
        return ""
    for key in ("command", "query", "url", "path", "task", "id"):
        value = args.get(key)
        if isinstance(value, str) and value:
            return _one_line(value, 160)
    return ""


def _one_line(text: str, limit: int = 72) -> str:
    line = " ".join(text.split()) if text else ""
    if len(line) <= limit:
        return line
    return line[:max(0, limit - 1)] + "…"
