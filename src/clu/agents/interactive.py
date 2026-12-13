from __future__ import annotations

import queue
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
        self._restore_checkpoint()
        if not resuming:
            self.add_to_context({"role": "system", "content": self.system_prompt})
            if task:
                self.add_to_context({"role": "user", "content": task})
        elif task:
            self.add_to_context({"role": "user", "content": task})
        self._replay_crash_lesson()
        source = source if source is not None else StdinSteer()
        if not resuming and getattr(self, "checkpoint_store", None) is not None:
            self._save_checkpoint()
        waiting_for_user = False
        result: dict | list = {}
        while True:
            if self.cost_usd >= self.max_cost_usd:
                self._save_checkpoint()
                # Return the standard terminal status so the CLI reports why
                # the interactive session stopped, even after an answer.
                return {"role": "exit", "content": "CostLimitExceeded", "cost_usd": self.cost_usd}
            lines = self._read_turn(source, waiting_for_user)
            if lines is None:
                self._save_checkpoint()
                return _session_result(result)
            for line in lines:
                self.add_to_context({"role": "user", "content": line})
            result = self.step()
            waiting_for_user = isinstance(result, dict)
            if waiting_for_user and not result.get("tool_calls"):
                self._save_checkpoint()
            if waiting_for_user and on_result is not None:
                on_result(result)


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
    return any(line == "/exit" for line in lines)


def _session_result(result) -> dict:
    if isinstance(result, dict):
        return result
    return {"role": "exit", "content": "SessionEnded", "result": result}
