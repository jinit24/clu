from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from clu.agents.base_agent import BaseAgent
from clu.agents.subagent import SubagentTool
from clu.agents.mailbox import FileMailbox, MailboxBackend
from clu.prompts import BASE_AGENT_SYSTEM_PROMPT
from clu.prompts.adversarial_pair import (
    ADVERSARIAL_CHALLENGER_PROMPT,
    ADVERSARIAL_SKEPTIC_PROMPT,
    ADVERSARIAL_VERIFIER_ADDENDUM,
)
from clu.prompts.subagent import SUBAGENT_SYSTEM_PROMPT
from clu.prompts.work_items import WORK_ITEM_GUIDANCE
from clu.context.compactor import ContextCompactor
from clu.context import Context, InMemoryContext
from clu.dotenv import load_dotenv
from clu.models import OpenAIModel
from clu.perf import describe_model, enabled, recorder, time_tool, wrap_call
from clu.tools import BashTool, MailboxTool, MemoryTool, ScheduleTool
from clu.tools.web import WebFetchTool, WebSearchTool
from clu.tools.mcp import load_mcp_tools
from clu.tools.work_items import WorkItemTool


def _writable_mailbox_root() -> Path:
    """Prefer CLU_HOME/mailboxes; fall back to a temp dir when home is locked down."""
    preferred = Path(os.environ.get("CLU_HOME", Path.home() / ".clu")) / "mailboxes"
    try:
        preferred.mkdir(parents=True, exist_ok=True, mode=0o700)
        probe = preferred / ".clu_write_probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return preferred
    except OSError:
        fallback = Path(tempfile.gettempdir()) / f"clu-mailboxes-{os.getuid()}"
        fallback.mkdir(parents=True, exist_ok=True, mode=0o700)
        return fallback


class DemoModel:
    def call(self, messages: list[dict], **kwargs) -> dict:
        return {
            "role": "assistant",
            "content": f"Demo response. Received {len(messages)} messages.",
            "extra": {"cost_usd": 0.0},
        }


def build_model(
    model_provider: str,
    model: str,
    api_key_env_var: str = "OPENAI_API_KEY",
    debug: bool = False,
):
    if model_provider == "demo":
        model_instance = DemoModel()
    else:
        load_dotenv()
        model_kwargs: dict[str, Any] = {
            "model": model,
            "env_var": api_key_env_var,
            "debug": debug,
        }
        # Shared env knobs used by interactive, SWE-sweep, and Terminal-Bench.
        effort = os.environ.get("CLU_REASONING_EFFORT")
        if effort:
            model_kwargs["reasoning_effort"] = effort
        timeout = os.environ.get("CLU_API_TIMEOUT")
        if timeout:
            model_kwargs["timeout_seconds"] = int(timeout)
        retries = os.environ.get("CLU_MODEL_RETRIES")
        if retries:
            model_kwargs["max_retries"] = int(retries)
        retry_base = os.environ.get("CLU_MODEL_RETRY_BASE_DELAY")
        if retry_base:
            model_kwargs["retry_base_delay_sec"] = float(retry_base)
        retry_max = os.environ.get("CLU_MODEL_RETRY_MAX_DELAY")
        if retry_max:
            model_kwargs["retry_max_delay_sec"] = float(retry_max)
        model_instance = OpenAIModel(**model_kwargs)
    if not enabled():
        return model_instance
    return wrap_call(model_instance, recorder(), "model.call", describe_model)


def build_agent(
    model_provider: str,
    model: str,
    cwd: str | None,
    max_cost: float | None,
    max_loops: int,
    api_key_env_var: str = "OPENAI_API_KEY",
    schedule_root: str | None = "schedules",
    debug: bool = False,
    agent_cls: type[BaseAgent] = BaseAgent,
    enable_subagents: bool = True,
    enable_web: bool = True,
    _read_only: bool = False,
    tool_directory: str | None = None,
    context: Context | None = None,
    checkpoint_store=None,
    _worker: bool = False,
    _session_path: str | None = None,
    mcp_config: str | None = None,
    shell_tool_factory: Callable[[], Any] | None = None,
    system_prompt: str | None = None,
    compactor=None,
    mailbox_backend: MailboxBackend | None = None,
    enable_mailbox: bool = True,
    mailbox_id: str | None = None,
    mailbox_agent_id: str | None = None,
    mailbox_role: str | None = None,
    mailbox_parent_agent_id: str | None = None,
    max_time_seconds: float | None = None,
    spend_budget: bool = False,
    adversarial_pairs: bool = False,
    enable_work_items: bool = False,
    subagent_max_loops: int | None = None,
) -> BaseAgent:
    if subagent_max_loops is not None and subagent_max_loops < 1:
        raise ValueError("subagent_max_loops must be positive")
    session_path = _session_path
    if session_path is None and context is not None:
        found = getattr(context, "path", None)
        session_path = str(found) if found else None
    if shell_tool_factory is not None:
        shell = shell_tool_factory()
    else:
        shell = BashTool(cwd=cwd, debug=debug, read_only=_read_only, session_path=session_path)
    tools = [
        shell,
    ]
    if not _read_only and not _worker:
        tools.append(MemoryTool(cwd=cwd))
    # MCP servers are explicit opt-in integrations. Read-only workers never
    # inherit external capabilities or write-capable MCP tools.
    if mcp_config and not _read_only and not _worker:
        tools.extend(load_mcp_tools(mcp_config))
    if enable_web and not _read_only:
        tools.extend([WebSearchTool(), WebFetchTool()])
    if schedule_root is not None:
        tools.append(
            ScheduleTool(
                root=schedule_root,
                cwd=cwd,
                model_provider=model_provider,
                model=model,
                max_loops=max_loops,
                max_cost=max_cost,
                api_key_env_var=api_key_env_var,
                tool_directory=tool_directory or os.environ.get("CLU_TOOLS_DIR", "~/.clu/tools"),
            )
        )
    model_instance = build_model(
        model_provider=model_provider,
        model=model,
        api_key_env_var=api_key_env_var,
        debug=debug,
    )
    parent_agent_id = mailbox_parent_agent_id or mailbox_agent_id
    # Mailbox is a communication capability, not a workspace mutation tool.
    # Read-only skeptics need it to participate in the required pair debate.
    mailbox_tool_enabled = enable_mailbox and (not _worker or mailbox_backend is not None)
    parent_mailbox_tool = None
    if mailbox_tool_enabled:
        mailbox_id = mailbox_id or uuid.uuid4().hex
        agent_id = mailbox_agent_id or uuid.uuid4().hex
        parent_agent_id = parent_agent_id or (agent_id if not _worker else None)
        # Mailbox data belongs to Clu's per-user state, not the repository being
        # inspected (which may be untrusted, shared, or routinely cleaned).
        if mailbox_backend is None:
            mailbox_backend = FileMailbox(_writable_mailbox_root())
        role = mailbox_role or ("worker" if _worker else "orchestrator")
        parent_mailbox_tool = MailboxTool(mailbox_backend, mailbox_id, agent_id, role)
        tools.append(parent_mailbox_tool)

        def build_worker_agent(worker_id: str | None = None, role: str | None = None) -> BaseAgent:
            # Stable worker ID is assigned by SubagentTool before constructing the
            # child, so it is immediately addressable by the parent and other workers.
            worker_id = worker_id or uuid.uuid4().hex
            worker_prompt = None
            mailbox_role_name = "worker"
            skeptic_read_only = bool(adversarial_pairs and role == "skeptic")
            if adversarial_pairs and role == "challenger":
                worker_prompt = ADVERSARIAL_CHALLENGER_PROMPT
                mailbox_role_name = "challenger"
            elif adversarial_pairs and role == "skeptic":
                worker_prompt = ADVERSARIAL_SKEPTIC_PROMPT
                mailbox_role_name = "skeptic"
            # Pair workers need real room to debate; solo workers stay tightly bounded.
            if adversarial_pairs and role in {"challenger", "skeptic"}:
                worker_loops = max(20, min(max(max_loops // 2, 20), 40))
                worker_cost = None if max_cost is None else max_cost * 0.35
            else:
                worker_loops = min(max_loops, 5)
                worker_cost = None if max_cost is None else max_cost * 0.25

            if subagent_max_loops is not None:
                worker_loops = subagent_max_loops

            worker_shell_factory = shell_tool_factory
            if shell_tool_factory is not None and skeptic_read_only:
                def worker_shell_factory():
                    try:
                        shell = shell_tool_factory(read_only=True)
                    except TypeError:
                        shell = shell_tool_factory()
                    # Ensure verify-only workers stay non-mutating even if the
                    # factory ignores the read_only kwarg.
                    if not getattr(shell, "read_only", False):
                        try:
                            shell.read_only = True
                        except Exception:
                            pass
                    return shell

            # Worker shell capabilities follow the parent policy; child calls remain
            # non-recursive, bounded and in the same explicitly selected workspace.
            # Skeptics are read-only so they cannot race the parent's mutations.
            return build_agent(
                model_provider=model_provider,
                model=model,
                cwd=cwd,
                max_cost=worker_cost,
                max_loops=worker_loops,
                api_key_env_var=api_key_env_var,
                schedule_root=None,
                debug=debug,
                enable_subagents=False,
                enable_mailbox=enable_mailbox,
                _worker=True,
                enable_web=enable_web,
                _read_only=_read_only or skeptic_read_only,
                tool_directory=tool_directory,
                _session_path=session_path,
                shell_tool_factory=worker_shell_factory,
                system_prompt=worker_prompt,  # None → default SUBAGENT_SYSTEM_PROMPT
                compactor=None,
                mailbox_backend=mailbox_backend,
                mailbox_id=mailbox_id,
                mailbox_agent_id=worker_id,
                mailbox_parent_agent_id=parent_agent_id,
                mailbox_role=mailbox_role_name,
                adversarial_pairs=False,
            )

        if not _worker and enable_subagents:
            pair_followups = adversarial_pairs
            tools.append(
                SubagentTool(
                    build_worker_agent,
                    max_total_cost_usd=max_cost * 0.75 if max_cost is not None else None,
                    max_child_cost_usd=(
                        (max_cost * 0.35 if adversarial_pairs else max_cost * 0.25)
                        if max_cost is not None
                        else None
                    ),
                    max_followup_rounds=6 if pair_followups else 2,
                    max_followup_steps=8 if pair_followups else 3,
                    max_concurrent_children=2 if pair_followups else 4,
                    mailbox=mailbox_backend,
                    mailbox_id=mailbox_id,
                    parent_agent_id=parent_agent_id,
                    parent_mailbox_tool=parent_mailbox_tool,
                    async_execution=True,
                    adversarial_pairs=adversarial_pairs,
                )
            )

    if issubclass(agent_cls, BaseAgent):
        if _worker:
            prompt = system_prompt if system_prompt is not None else SUBAGENT_SYSTEM_PROMPT
        else:
            prompt = system_prompt if system_prompt is not None else BASE_AGENT_SYSTEM_PROMPT
            if adversarial_pairs:
                # Opt-in addendum; works with default or custom (e.g. Terminal-Bench) prompts.
                prompt = prompt + "\n" + ADVERSARIAL_VERIFIER_ADDENDUM
        if mailbox_backend is not None and not _read_only:
            if _worker and system_prompt is None:
                prompt += (
                    "\n\nAgent coordination: You have a shared mailbox with the "
                    "orchestrator and peer workers. Use participants to discover agent "
                    "IDs, send concise evidence/questions/counterexamples/status, and "
                    "receive/respond during your run. Check your inbox when useful, and "
                    "reply to the sender with reply_to when continuing a conversation. "
                    "The orchestrator can poll and send messages while you work, but this "
                    "mailbox does not interrupt a model call.\n"
                )
            elif enable_subagents and mailbox_role is None and not adversarial_pairs and system_prompt is None:
                prompt += (
                    "\n\nAgent coordination: You and your sub-agents share a durable "
                    "mailbox tool. Use participants to discover agent IDs; send evidence, "
                    "questions, or requests directly to a worker and receive/respond to "
                    "replies. Start workers asynchronously, then continue other work while "
                    "they run. Use subagent action='poll' to check status, action='message' "
                    "to send them a note while running, and action='continue' to give a "
                    "completed worker another bounded turn. Check mailbox/returned messages "
                    "and reply_to IDs so discussions can go back and forth. Polling is not "
                    "a push interrupt; do not busy-wait.\n"
                )
            elif enable_subagents and mailbox_role is None and adversarial_pairs:
                prompt += (
                    "\n\nAdversarial coordination: Prefer subagent action='start_pair' for "
                    "diagnosis/acceptance depth. You own mutating work. Poll occasionally "
                    "(never busy-wait); prefer action='message' with a concrete check. "
                    "Cite CONSENSUS:/UNRESOLVED: when available, but finish after your own "
                    "verification if the pair stalls. Mailbox messages are durable.\n"
                )
        if enable_work_items:
            prompt += "\n\n" + WORK_ITEM_GUIDANCE
        prompt_kwargs = {"system_prompt": prompt}
    else:
        prompt_kwargs = {}
    agent = agent_cls(
        model=model_instance,
        tools=tools,
        max_cost=max_cost,
        max_time_seconds=max_time_seconds,
        spend_budget=spend_budget,
        compactor=compactor if compactor is not None else ContextCompactor(model_instance),
        context=context if context is not None else InMemoryContext(),
        **prompt_kwargs,
        tool_directory=tool_directory or os.environ.get("CLU_TOOLS_DIR", "~/.clu/tools"),
    )
    if enable_work_items:
        agent.work_items = WorkItemTool(agent.tool_registry)
        agent.tool_registry.register(agent.work_items)
    agent.max_loop_count = max_loops
    # Longer budgets get more harness nudges; floor is high enough that
    # capability denials and give-ups are pushed before the agent stops.
    agent.max_early_exit_nudges = max(6, min(24, max_loops // 4 or 6))
    # After a claimed finish, mimic one demanding user follow-up by default.
    # Spend-budget mode keeps pushing until cost/time are exhausted.
    if spend_budget:
        agent.max_keep_going_nudges = max(agent.max_keep_going_nudges, 10_000)
        agent.max_early_exit_nudges = max(agent.max_early_exit_nudges, 64)
    else:
        agent.max_keep_going_nudges = max(1, min(3, max_loops // 10 or 1))
    # Outer agent-turn retries (nested with OpenAIModel's own retries).
    agent_retries = os.environ.get("CLU_AGENT_MODEL_RETRIES")
    if agent_retries:
        agent.model_max_retries = int(agent_retries)
    retry_base = os.environ.get("CLU_AGENT_RETRY_BASE_DELAY")
    if retry_base:
        agent.model_retry_base_delay_sec = float(retry_base)
    retry_max = os.environ.get("CLU_AGENT_RETRY_MAX_DELAY")
    if retry_max:
        agent.model_retry_max_delay_sec = float(retry_max)
    if checkpoint_store is not None:
        agent.checkpoint_store = checkpoint_store
    agent.adversarial_pairs = bool(adversarial_pairs) and not _worker
    # CLI/interactive keep a light consensus nudge; Terminal-Bench can turn it off.
    agent.adversarial_require_consensus = bool(adversarial_pairs) and not _worker
    if enabled():
        log = recorder()
        agent.tool_registry.around_call = lambda name, args, fn, log=log: time_tool(log, name, args, fn)
    return agent
