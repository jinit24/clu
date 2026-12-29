"""Per-request effort and evidence for long-running work."""

import json
import os
import re
import tempfile
from pathlib import Path

from clu.tools.bash import _shell_segments

from clu.agents.task_policy import is_open_ended_task, looks_like_action_request, needs_in_repo_research

EFFORT_MODES = ("auto", "quick", "normal", "deep")
_REASONING = {"quick": "low", "normal": "medium", "deep": "high"}
_GUIDANCE = {
    "quick": "Answer directly once you have enough. Use only a targeted lookup when needed. Do not narrate routine work.",
    "normal": "Complete the requested outcome and run a relevant check after edits. Skip exploration that won't change the result.",
    "deep": (
        "Use work_progress(plan) to list every requested deliverable. Its list is additive and cannot erase outstanding work. "
        "Make concrete progress on the most valuable open item. Verify each item using a receipt number from a successful "
        "tool result that actually supports it and state the specific reason. Use a separate receipt per outcome. "
        "For code changes, run a relevant check after edits. If an external gate "
        "prevents progress, use work_progress(block) with a failed attempt receipt and an actionable reason."
    ),
}


def select_effort(task: str, preference: str) -> str:
    if preference != "auto":
        return preference
    if is_open_ended_task(task) or re.search(
        r"\b(?:deep dive|end.to.end|in depth|comprehensive(?:ly)?|across (?:the |all )?(?:repo|system)|all (?:three|four|requirements))\b",
        task, re.I,
    ) or len(re.findall(r"(?m)^\s*(?:[-*]|\d+\.)\s+\S", task)) >= 3:
        return "deep"
    if looks_like_action_request(task) or needs_in_repo_research(task) or re.search(
        r"^\s*(?:find|fix|run|implement|review|investigate|compare|test|change|continue|help me fix)\b", task, re.I
    ):
        return "normal"
    return "quick"


def tool_outcome(content: dict) -> str:
    if content.get("interrupted"):
        return "interrupted"
    if content.get("timed_out"):
        return "timed out"
    status = content.get("status")
    if (
        content.get("ok") is False or content.get("isError") is True or content.get("error")
        or content.get("exit_code") not in (None, 0)
        or status in ("failed", "error", "blocked", "incomplete")
    ):
        return "failed"
    if status in ("running", "pending", "queued"):
        return "pending"
    return "complete"


class WorkProgress:
    name = "work_progress"
    schema = {
        "type": "function", "name": name,
        "description": "Plan required outcomes, inspect progress, or connect an outcome to an actual tool receipt.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["plan", "verify", "block", "status"]},
                "items": {"type": "array", "items": {"type": "string"}},
                "item": {"type": "integer"},
                "receipt": {"type": "integer"},
                "reason": {"type": "string"},
            },
            "required": ["action"],
        },
    }

    def __init__(self, history):
        self.history = history
        self.items = []
        self.receipt_floor = 0
        self.receipt_offset = 0

    def call(self, args):
        act = args.get("action")
        if act == "plan":
            items = args.get("items")
            if not isinstance(items, list) or not items or not all(isinstance(x, str) and x.strip() for x in items):
                return {"ok": False, "error": "Provide a nonempty list of required outcomes."}
            for label in items:
                label = label.strip()[:500]
                if not any(item["outcome"] == label for item in self.items):
                    if len(self.items) >= 100:
                        return {"ok": False, "error": "A task can record up to 100 deliverables."}
                    self.items.append({"outcome": label, "state": "open"})
        elif act in {"verify", "block"}:
            number, receipt = args.get("item"), args.get("receipt")
            history = self.history()
            if type(number) is not int or not 1 <= number <= len(self.items):
                return {"ok": False, "error": "Choose an existing item number."}
            if type(receipt) is not int or not self.receipt_offset < receipt <= self.receipt_offset + len(history):
                return {"ok": False, "error": "Choose an existing tool receipt."}
            entry = history[receipt - self.receipt_offset - 1]
            if entry.get("name") == self.name:
                return {"ok": False, "error": "A work_progress call is not evidence."}
            state = tool_outcome(entry.get("content", {}))
            if act == "verify" and (state != "complete" or receipt <= self.receipt_floor):
                return {"ok": False, "error": "Verification needs a successful current receipt."}
            reason = args.get("reason")
            if act == "verify":
                if not isinstance(reason, str) or not reason.strip():
                    return {"ok": False, "error": "State what the receipt verifies for this outcome."}
                if any(item.get("receipt") == receipt and index != number for index, item in enumerate(self.items, 1)):
                    return {"ok": False, "error": "Each outcome needs a distinct receipt."}
                command = (entry.get("args") or {}).get("command", "")
                if entry.get("name") == "bash" and (
                    not command or all(re.match(r"^(?:echo|printf|true|:)($|\s)", part) for part in _shell_segments(command))
                ):
                    return {"ok": False, "error": "A trivial shell command does not verify work."}
            if act == "block" and (state not in {"failed", "timed out"} or not isinstance(reason, str) or not reason.strip()):
                return {"ok": False, "error": "Blocking needs a failed attempt and the next action."}
            item = self.items[number - 1]
            item.update(state="verified" if act == "verify" else "blocked", receipt=receipt)
            if act == "block":
                item["next_action"] = reason.strip()[:800]
            else:
                item["evidence"] = reason.strip()[:800]
                item.pop("next_action", None)
        elif act != "status":
            return {"ok": False, "error": "Use plan, verify, block, or status."}
        return {"ok": True, "items": self.snapshot()}

    def invalidate(self, floor: int) -> None:
        # A later workspace change makes an older check unsafe to reuse.
        self.receipt_floor = floor
        for item in self.items:
            if item["state"] == "verified":
                item.pop("receipt", None)
                item.pop("evidence", None)
                item["state"] = "open"

    def snapshot(self):
        return [{"id": index, **item} for index, item in enumerate(self.items, 1)]

def progress_path(context):
    path = getattr(context, "path", None)
    return Path(path).with_suffix(".work-progress.json") if path is not None else None


def save_handoff(context, task, progress):
    target = progress_path(context)
    if target is None:
        return
    path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, encoding="utf-8", delete=False) as stream:
            path = Path(stream.name)
            json.dump({
                "task": task,
                "items": progress.items,
                "last_receipt": progress.receipt_offset + len(progress.history()),
            }, stream)
        os.replace(path, target)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def load_handoff(context, progress):
    target = progress_path(context)
    if target is None or not target.exists():
        return ""
    saved = json.loads(target.read_text())
    if not (
        isinstance(saved, dict) and isinstance(saved.get("task"), str)
        and type(saved.get("last_receipt")) is int and saved["last_receipt"] >= 0
        and isinstance(saved.get("items"), list)
        and all(isinstance(item, dict) and isinstance(item.get("outcome"), str)
                and item.get("state") in ("open", "blocked", "verified") for item in saved["items"])
    ):
        raise ValueError("Invalid Deep handoff.")
    progress.items = saved["items"]
    progress.receipt_offset = saved["last_receipt"]
    return saved["task"]
