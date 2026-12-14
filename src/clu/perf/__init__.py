from __future__ import annotations

import json
import math
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


_ATTR_ORDER = (
    "model",
    "messages",
    "input_chars",
    "input_tokens",
    "output_tokens",
    "reasoning_tokens",
    "cost_usd",
    "argument_count",
    "tool_calls",
    "exit_code",
    "timed_out",
    "status",
    "error",
)
_OFF = {"0", "false", "no", "off"}
_cached = None


def enabled() -> bool:
    return os.environ.get("CLU_PERF", "1").strip().lower() not in _OFF


def events_path() -> Path:
    directory = os.environ.get("CLU_PERF_DIR")
    root = Path(directory).expanduser() if directory else Path.home() / ".clu" / "perf"
    return root / "events.jsonl"


def current_run() -> str:
    existing = os.environ.get("CLU_PERF_RUN")
    if existing:
        return existing
    generated = uuid.uuid4().hex[:8]
    os.environ["CLU_PERF_RUN"] = generated
    return generated


def recorder() -> "JsonlRecorder":
    path = events_path()
    run = current_run()
    global _cached
    if _cached is None or _cached.path != path or _cached.run != run:
        _cached = JsonlRecorder(path, run)
    return _cached


class JsonlRecorder:
    def __init__(self, path: Path, run: str):
        self.path = Path(path)
        self.run = run
        self._lock = threading.Lock()

    def write(self, name: str, ms: int, ok: bool, attrs: dict) -> None:
        event = {
            "t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "name": name,
            "ms": int(ms),
            "ok": bool(ok),
            "run": self.run,
            "pid": os.getpid(),
            "attrs": attrs or {},
        }
        line = json.dumps(event, separators=(",", ":"), default=str) + "\n"
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
                    handle.flush()
        except OSError:
            return


def wrap_call(inner, log: JsonlRecorder, name: str, describe):
    base = type(inner)

    class Timed(base):
        def call(self, *args, **kwargs):
            started = time.perf_counter()
            try:
                result = base.call(self, *args, **kwargs)
            except Exception as error:
                attrs = _safe_describe(describe, args, kwargs, None)
                attrs["error_type"] = type(error).__name__
                _safe_write(log, name, started, False, attrs)
                raise
            _safe_write(log, name, started, True, _safe_describe(describe, args, kwargs, result))
            return result

    proxy = base.__new__(Timed)
    proxy.__dict__.update(getattr(inner, "__dict__", {}))
    return proxy


def time_tool(log: JsonlRecorder, name: str, args, fn):
    started = time.perf_counter()
    try:
        result = fn()
    except Exception as error:
        attrs = _tool_attrs(args, None)
        attrs["error_type"] = type(error).__name__
        _safe_write(log, name, started, False, attrs)
        raise
    _safe_write(log, name, started, _tool_ok(result), _tool_attrs(args, result))
    return result


def describe_model(args, kwargs, result) -> dict:
    messages = args[0] if args else kwargs.get("messages", [])
    attrs = {}
    if isinstance(messages, list):
        attrs["messages"] = len(messages)
        attrs["input_chars"] = len(json.dumps(messages, default=str))
    if not isinstance(result, dict):
        return attrs
    extra = result.get("extra") if isinstance(result.get("extra"), dict) else {}
    model = extra.get("model")
    if isinstance(model, str) and model:
        attrs["model"] = model
    usage = extra.get("usage") if isinstance(extra.get("usage"), dict) else {}
    for key in ("input_tokens", "output_tokens"):
        number = _as_int(usage.get(key))
        if number is not None:
            attrs[key] = number
    reasoning = _reasoning_tokens(usage)
    if reasoning is not None:
        attrs["reasoning_tokens"] = reasoning
    cost = extra.get("cost_usd")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost) and cost >= 0:
        attrs["cost_usd"] = cost
    content = result.get("content")
    if isinstance(content, str):
        attrs["output_chars"] = len(content)
    names = [
        call.get("name")
        for call in result.get("tool_calls") or []
        if isinstance(call, dict) and isinstance(call.get("name"), str)
    ]
    if names:
        attrs["tool_calls"] = names
    return attrs


def describe_tool(args, result) -> dict:
    attrs = {}
    if isinstance(args, dict):
        attrs["argument_count"] = len(args)
    if result is None:
        return attrs
    try:
        attrs["output_chars"] = len(json.dumps(result, default=str))
    except (TypeError, ValueError, OverflowError):
        attrs["output_chars"] = 0
    if not isinstance(result, dict):
        return attrs
    exit_code = _as_int(result.get("exit_code"))
    if exit_code is not None:
        attrs["exit_code"] = exit_code
    if result.get("timed_out") is True:
        attrs["timed_out"] = True
    if result.get("crash") is True:
        attrs["crash"] = True
    status = result.get("status")
    if isinstance(status, str) and status:
        attrs["status"] = status
    if result.get("error"):
        attrs["error_type"] = "tool_error"
    return attrs


def load_events(path: Path) -> list[dict]:
    file = Path(path)
    if not file.exists():
        return []
    events = []
    for line in file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and isinstance(event.get("name"), str) and "ms" in event:
            events.append(event)
    return events


def render_report(events: list[dict]) -> str:
    if not events:
        return "No calls recorded.\n"
    width = max(len(event.get("name", "")) for event in events)
    total_all = sum(event.get("ms", 0) for event in events)
    grouped: dict[str, list] = {}
    for event in events:
        grouped.setdefault(event["name"], []).append(event.get("ms", 0))
    lines = ["Where the time went"]
    for name in sorted(grouped, key=lambda item: (-sum(grouped[item]), item)):
        samples = grouped[name]
        total = sum(samples)
        share = int(total / total_all * 100 + 0.5) if total_all else 0
        lines.append(
            f"{name:<{width}}  count={len(samples)}  total={_fmt_ms(total)}  "
            f"share={share}%  median={_fmt_ms(_median(samples))}  p95={_fmt_ms(_percentile(samples, 95))}"
        )
    lines.append("")
    lines.append("Slowest calls")
    slowest = sorted(events, key=lambda event: event.get("ms", 0), reverse=True)[:20]
    lines.extend(_detail(event, width) for event in slowest)
    lines.append("")
    lines.append("Failures")
    failures = sorted(
        (event for event in events if event.get("ok") is False),
        key=lambda event: event.get("ms", 0),
        reverse=True,
    )[:20]
    if failures:
        lines.extend(_detail(event, width) for event in failures)
    else:
        lines.append("none")
    lines.append("")
    return "\n".join(lines)


def _detail(event: dict, width: int) -> str:
    rendered = _format_attrs(event.get("attrs") or {})
    line = (
        f"{_fmt_ms(event.get('ms', 0))}  {event.get('name', ''):<{width}}  "
        f"run={event.get('run', '')} pid={event.get('pid', '')}"
    )
    if rendered:
        line += "  " + rendered
    return line


def _format_attrs(attrs: dict) -> str:
    parts = []
    seen = set()
    for key in _ATTR_ORDER:
        if key not in attrs:
            continue
        parts.append(f"{key}={_attr_value(attrs[key])}")
        seen.add(key)
    for key in sorted(attrs):
        if key in seen:
            continue
        parts.append(f"{key}={_attr_value(attrs[key])}")
    return " ".join(parts)


def _attr_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(str(item) for item in value)
    return str(value)


def _median(values: list) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _percentile(values: list, percent: float):
    ordered = sorted(values)
    rank = math.ceil(percent / 100 * len(ordered))
    return ordered[max(0, rank - 1)]


def _fmt_ms(ms: float) -> str:
    if ms < 1000:
        return f"{int(ms + 0.5)}ms"
    tenths = int(ms / 100 + 0.5)
    seconds, tenth = divmod(tenths, 10)
    return f"{seconds}.{tenth}s"


def _safe_describe(describe, args, kwargs, result) -> dict:
    if describe is None:
        return {}
    try:
        attrs = describe(args, kwargs, result)
    except Exception:
        return {}
    return dict(attrs) if isinstance(attrs, dict) else {}


def _tool_ok(result) -> bool:
    """Interpret the common structured-error shape used by tools as failure."""
    if not isinstance(result, dict):
        return True
    if result.get("crash") is True or result.get("timed_out") is True:
        return False
    if isinstance(result.get("exit_code"), int) and not isinstance(result.get("exit_code"), bool) and result["exit_code"] != 0:
        return False
    status = result.get("status")
    if isinstance(status, str) and status.lower() in {"error", "failed", "failure"}:
        return False
    return result.get("ok") is not False


def _tool_attrs(args, result) -> dict:
    try:
        attrs = describe_tool(args, result)
    except Exception:
        return {}
    return attrs if isinstance(attrs, dict) else {}


def _safe_write(log: JsonlRecorder, name: str, started: float, ok: bool, attrs: dict) -> None:
    try:
        log.write(name, int((time.perf_counter() - started) * 1000 + 0.5), ok, attrs)
    except Exception:
        return


def _reasoning_tokens(usage: dict):
    direct = _as_int(usage.get("reasoning_tokens"))
    if direct is not None:
        return direct
    details = usage.get("output_tokens_details")
    if isinstance(details, dict):
        return _as_int(details.get("reasoning_tokens"))
    return None


def _as_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value
