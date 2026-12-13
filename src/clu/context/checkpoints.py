"""Atomic storage and bounded synthesis for resumable task checkpoints."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path


_CHECKPOINT_INSTRUCTIONS = """Create a compact continuation checkpoint for this task.
Return only a JSON object with these keys:
- goal: string
- progress: array of concise strings
- verified_findings: array of objects with claim (string) and evidence (array of specific transcript references or source identifiers)
- open_questions: array of strings
- next_steps: array of actionable strings

Use only the supplied transcript and prior checkpoint. Do not invent evidence or mark a claim verified without a concrete evidence reference. Put unsupported or tentative claims in progress, explicitly labeled unverified. Preserve prior verified findings unless new evidence contradicts them. Keep each list short and prioritize what is needed to continue. This is a handoff, not a final answer."""


class CheckpointStore:
    """Store one checkpoint adjacent to a JSONL session transcript."""

    def __init__(self, session_path: str | os.PathLike):
        self.path = Path(session_path).expanduser().with_suffix(".checkpoint.json")

    def load(self) -> dict | None:
        if not self.path.exists():
            return None
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read checkpoint {self.path}: {exc}") from exc
        if not isinstance(value, dict) or not _valid(value):
            raise ValueError(f"Invalid checkpoint format: {self.path}")
        return value

    def save(self, checkpoint: dict) -> None:
        if not isinstance(checkpoint, dict) or not _valid(checkpoint):
            raise ValueError("Checkpoint is missing required fields or has invalid types")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        payload = json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n"
        with temporary.open("w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)

    def update(self, model, messages: list[dict], previous: dict | None) -> tuple[dict, float]:
        # Keep synthesis cost bounded on long sessions. Each entry carries its
        # absolute JSONL message index so the handoff can point back to evidence.
        transcript = []
        start = max(0, len(messages) - 32)
        for index in range(start, len(messages)):
            message = messages[index]
            if message.get("role") not in {"system", "user", "assistant", "tool"}:
                continue
            content = json.dumps(message.get("content", ""), ensure_ascii=False, default=str)
            if len(content) > 3000:
                content = content[:3000] + "…[truncated]"
            transcript.append({"message_index": index, "role": message.get("role"), "name": message.get("name"), "content": content})
        response = model.call([
            {"role": "system", "content": _CHECKPOINT_INSTRUCTIONS},
            {"role": "user", "content": json.dumps({"previous_checkpoint": previous, "recent_transcript": transcript}, ensure_ascii=False, default=str)},
        ])
        cost = float((response.get("extra") or {}).get("cost_usd", 0.0) or 0.0)
        content = response.get("content", "")
        if not isinstance(content, str):
            raise ValueError("Model did not return checkpoint text")
        try:
            checkpoint = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            # Some model adapters wrap JSON in a fenced block; accept only a full object.
            text = content.strip() if isinstance(content, str) else ""
            if text.startswith("```") and text.endswith("```"):
                text = re.sub(r"^```(?:json)?\s*", "", text)
                text = re.sub(r"\s*```$", "", text).strip()
            try:
                checkpoint = json.loads(text)
            except (json.JSONDecodeError, TypeError) as exc:
                raise ValueError("Model did not return a valid JSON checkpoint") from exc
        if not isinstance(checkpoint, dict) or not _valid(checkpoint):
            raise ValueError("Model returned a checkpoint with an invalid schema")
        # Require explicit references for every finding. The model cannot turn a
        # naked assertion into a verified result simply by placing it in that field.
        for finding in checkpoint["verified_findings"]:
            if not finding["evidence"]:
                raise ValueError("Checkpoint marks a finding verified without evidence references")
        checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.save(checkpoint)
        return checkpoint, cost


def _valid(value: dict) -> bool:
    return (
        isinstance(value.get("goal"), str)
        and all(isinstance(value.get(key), list) for key in ("progress", "verified_findings", "open_questions", "next_steps"))
        and all(isinstance(item, str) for item in value["progress"])
        and all(isinstance(item, str) for item in value["open_questions"])
        and all(isinstance(item, str) for item in value["next_steps"])
        and all(
            isinstance(item, dict)
            and isinstance(item.get("claim"), str)
            and isinstance(item.get("evidence"), list)
            and all(isinstance(ref, str) for ref in item["evidence"])
            for item in value["verified_findings"]
        )
    )


def format_handoff(checkpoint: dict) -> str:
    """Render saved checkpoint with an explicit non-authoritative trust boundary."""
    return (
        "Durable task checkpoint (model-generated handoff; verify evidence before relying on it):\n"
        + json.dumps(checkpoint, ensure_ascii=False, indent=2)
    )
