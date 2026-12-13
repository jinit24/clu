from __future__ import annotations

import json
import re
import threading
from typing import TextIO


class PlainDisplay:
    """Print the run payload as JSON. Does not wrap the agent."""

    def __init__(self, stream: TextIO):
        self.stream = stream

    def on_context(self, messages: list[dict]) -> None:
        return None

    def on_model_message(self, message: dict) -> None:
        return None

    def on_tool(self, name: str, args: dict, content: dict) -> None:
        return None

    def on_tool_call(self, tool_call: dict) -> None:
        return None

    def on_tool_output(self, stream_name: str, line: str) -> None:
        return None

    def on_status(self, text: str) -> None:
        return None

    def begin_tool(self) -> None:
        return None

    def finish(self, payload: dict) -> None:
        self.stream.write(json.dumps(payload, indent=2) + "\n")
        self.stream.flush()


class TerminalDisplay:
    """Collapsed transcript with a colored final answer.

    ``expand`` prints the context and full tool bodies. Collapsed steps stay
    one line, and command output is streamed while a tool runs so a long
    call does not look frozen.
    """

    def __init__(self, stream: TextIO, expand: bool = False, color: bool | None = None):
        self.stream = stream
        self.expand = expand
        self.color = stream.isatty() if color is None else color
        self.cost_usd = 0.0
        self.pulse_seconds = 3.0
        self._write_lock = threading.Lock()
        self._pending_calls: set[tuple] = set()
        self._live_lines = 0

    def on_activity(self, activity: str) -> None:
        if activity == "thinking":
            self._pending_calls.clear()
        self._write(self._dim(f"now  {self._money()}  {activity}"))

    def on_status(self, text: str) -> None:
        line = _one_line(text)
        if line:
            self._write(self._dim(f"· {line}"))

    def on_tool_call(self, tool_call: dict) -> None:
        """Print a tool call as soon as it is known, before it finishes."""
        if not isinstance(tool_call, dict):
            return
        name = tool_call.get("name") or "tool"
        args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
        preview = _args_preview(args)
        call_id = tool_call.get("call_id")
        key = (call_id, name, preview)
        if call_id and key in self._pending_calls:
            return
        if call_id:
            self._pending_calls.add(key)
        label = f"▸ {name}"
        if preview:
            label += f"  {preview}"
        self._write(self._dim(label))

    def begin_tool(self) -> None:
        self._live_lines = 0

    def on_tool_output(self, stream_name: str, line: str) -> None:
        text = line.rstrip("\n")
        if not text:
            return
        self._live_lines += 1
        if not self.expand and self._live_lines > 12 and self._live_lines % 20 != 0:
            return
        mark = "│" if stream_name == "stdout" else "│ stderr"
        suffix = ""
        if not self.expand and self._live_lines > 12:
            suffix = f"  ({self._live_lines} lines)"
        self._write(self._dim(f"{mark} {_one_line(text, 120)}{suffix}"))

    def prompt_steer(self) -> None:
        """Cost so far, then an input line for the next steer."""
        self._write(self._dim(f"{self._money()}  waiting"))
        self.stream.write("steer › ")
        self.stream.flush()

    def on_context(self, messages: list[dict]) -> None:
        self._write(self._dim(f"context  {len(messages)} messages"))
        if self.expand:
            self._write(json.dumps(messages, indent=2))

    def on_model_message(self, message: dict) -> None:
        for tool_call in message.get("tool_calls") or []:
            if isinstance(tool_call, dict):
                self.on_tool_call(tool_call)
        evidence = message.get("evidence") or ""
        if not evidence:
            return
        if self.expand:
            self._write(self._dim("· thinking"))
            self._write(evidence)
            return
        self._write(self._dim("· thinking  " + _one_line(evidence)))

    def on_tool(self, name: str, args: dict, content: dict) -> None:
        command = args.get("command", "") if isinstance(args, dict) else ""
        stdout = content.get("stdout") if isinstance(content, dict) else None
        if isinstance(stdout, str) and _is_presentation(stdout):
            self._write(self._dim(f"▸ {name}  {command}"))
            self._write(render_rich_text(stdout, color=self.color))
            return
        if self.expand:
            self._write(self._dim(f"▸ {name}  {command}"))
            self._write(json.dumps(content, indent=2))
            return
        size = len(json.dumps(content))
        self._write(self._dim(f"▸ {name}  {command}  {size} chars"))

    def finish(self, payload: dict) -> None:
        result = payload.get("result") or {}
        content = result.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content, indent=2)
        else:
            content = render_rich_text(content, color=self.color)
        self._write(self._final_label())
        self._write(content)
        self._write(self._dim(f"{payload.get('loops', 0)} loops  ${payload.get('cost_usd', 0)}"))

    def _final_label(self) -> str:
        if not self.color:
            return "final"
        return "\033[1;32mfinal\033[0m"

    def _money(self) -> str:
        if not self.cost_usd:
            return "$0"
        return f"${self.cost_usd:.4f}".rstrip("0").rstrip(".")

    def _dim(self, text: str) -> str:
        if not self.color:
            return text
        return f"\033[2m{text}\033[0m"

    def _write(self, text: str) -> None:
        with self._write_lock:
            self.stream.write(text + "\n")
            self.stream.flush()


class _DisplayModel:
    def __init__(self, model, display: TerminalDisplay):
        self._model = model
        self._display = display

    def call(self, messages, **kwargs):
        self._display.on_activity("thinking")
        self._display.on_context(messages)
        kwargs = dict(kwargs)
        kwargs["on_tool_call"] = self._display.on_tool_call
        kwargs["on_status"] = self._display.on_status
        message = _pulse(self._display, "thinking", lambda: self._model.call(messages, **kwargs))
        cost = (message.get("extra") or {}).get("cost_usd")
        if isinstance(cost, (int, float)):
            self._display.cost_usd += cost
        self._display.on_model_message(message)
        return message


class _DisplayTool:
    def __init__(self, tool, display: TerminalDisplay):
        self._tool = tool
        self._display = display
        self.name = tool.name
        if hasattr(tool, "schema"):
            self.schema = tool.schema

    def call(self, args):
        preview = _args_preview(args) if isinstance(args, dict) else ""
        if isinstance(args, dict) and isinstance(args.get("command"), str):
            preview = args["command"]
        self._display.on_activity(f"{self.name}  {preview}".rstrip())
        self._display.begin_tool()
        previous = getattr(self._tool, "on_output", None)
        self._tool.on_output = self._display.on_tool_output
        try:
            content = _pulse(self._display, "still running", lambda: self._tool.call(args))
        finally:
            self._tool.on_output = previous
        self._display.on_tool(self.name, args, content)
        return content


def _pulse(display: TerminalDisplay, status: str, action):
    """Keep the transcript moving while a model or tool call blocks."""
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(display.pulse_seconds):
            display.on_status(status)

    beater = threading.Thread(target=beat, daemon=True)
    beater.start()
    try:
        return action()
    finally:
        stop.set()
        beater.join(timeout=0.2)


def attach_display(agent, display):
    """Wrap the model and tools for a terminal display. Plain display is a no-op."""
    if isinstance(display, PlainDisplay):
        return agent
    agent.model = _DisplayModel(agent.model, display)
    from clu.agents.subagent import SubagentTool

    for tool in list(agent.tools.values()):
        if isinstance(tool, SubagentTool):
            original = tool.agent_factory

            def factory(original=original, display=display):
                return attach_display(original(), display)

            tool.agent_factory = factory
        agent.tool_registry.install_runtime(_DisplayTool(tool, display))
    return agent


_FENCE = re.compile(r"```(mermaid|diff)\n(.*?)```", re.DOTALL)


def render_rich_text(text: str, *, color: bool) -> str:
    """Render diffs, markdown tables, and mermaid fences in model or tool text."""
    stripped = text.strip("\n")
    if _is_unified_diff(stripped):
        return _render_diff(stripped, color=color)
    if _is_markdown_table(stripped):
        return _render_table(stripped)
    if "```" not in text:
        return text
    parts = []
    last = 0
    for match in _FENCE.finditer(text):
        parts.append(text[last : match.start()])
        kind, body = match.group(1), match.group(2).strip("\n")
        if kind == "mermaid":
            parts.append("diagram\n" + body)
        else:
            parts.append(_render_diff(body, color=color))
        last = match.end()
    parts.append(text[last:])
    return "".join(parts)


def _is_presentation(text: str) -> bool:
    stripped = text.strip("\n")
    return _is_unified_diff(stripped) or _is_markdown_table(stripped) or "```mermaid" in text or "```diff" in text


def _is_unified_diff(text: str) -> bool:
    lines = text.splitlines()
    has_header = any(line.startswith("diff --git ") or line.startswith("--- ") for line in lines)
    has_hunk = any(line.startswith("@@") or line.startswith("+++ ") for line in lines)
    return has_header and has_hunk


def _is_markdown_table(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return False
    if not all(line.startswith("|") and line.endswith("|") for line in lines):
        return False
    return any(_is_table_separator(line) for line in lines)


def _is_table_separator(line: str) -> bool:
    cells = [cell.strip() for cell in line.strip("|").split("|")]
    return bool(cells) and all(cell and set(cell) <= set("-:") for cell in cells)


def _render_diff(text: str, *, color: bool) -> str:
    rendered = []
    for line in text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            rendered.append(_ansi(line, "32", color))
        elif line.startswith("-") and not line.startswith("---"):
            rendered.append(_ansi(line, "31", color))
        elif line.startswith("@@"):
            rendered.append(_ansi(line, "36", color))
        else:
            rendered.append(line)
    return "\n".join(rendered)


def _render_table(text: str) -> str:
    rows = []
    for line in text.splitlines():
        if not line.strip() or _is_table_separator(line.strip()):
            continue
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    widths = [max(len(row[index]) for row in rows) for index in range(width)]
    return "\n".join(
        "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip()
        for row in rows
    )


def _ansi(text: str, code: str, color: bool) -> str:
    if not color:
        return text
    return f"\033[{code}m{text}\033[0m"


def _args_preview(args: dict) -> str:
    if not isinstance(args, dict) or not args:
        return ""
    command = args.get("command")
    if isinstance(command, str) and command:
        return _one_line(command, 160)
    for key in ("query", "url", "path", "task", "id"):
        value = args.get(key)
        if isinstance(value, str) and value:
            return _one_line(f"{key}={value}", 160)
    parts = []
    for key, value in args.items():
        if isinstance(value, str) and value:
            parts.append(f"{key}={_one_line(value, 40)}")
        if len(parts) == 2:
            break
    return " ".join(parts)


def _one_line(text: str, limit: int = 72) -> str:
    line = text.splitlines()[0] if text else ""
    if len(line) <= limit:
        return line
    return line[: limit - 1] + "…"
