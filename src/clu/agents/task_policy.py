"""Coarse task-shape heuristics for BaseAgent exit gating.

Recognize open-ended or vague work so the harness can refuse early voluntary
finishes. Patterns stay generic—no benchmark- or task-specific recipes.
"""

from __future__ import annotations

import re
from pathlib import Path

from clu.agents.contract_graph import (
    GRAPH_NAME,
    hunt_contracts,
    load_contract_graph,
)
from clu.tools.bash import _looks_mutating

# Signals that the user wants broad discovery / sustained repair, not one edit.
_OPEN_ENDED_PATTERNS = (
    r"\bfix all\b",
    r"\ball\s+[\w\s-]{0,40}\bbugs\b",
    r"\bas many\b.{0,40}\b(bugs|issues)\b",
    r"\brepository discoverable\b",
    r"\bdiscoverable bugs\b",
    r"\bfind (?:and fix )?(?:all|as many|every)\b",
    r"\bopen[- ]ended\b",
    r"\bevery bug\b",
    r"\ball discoverable\b",
    r"\b(?:bugs|issues) you can find\b",
    r"\blook for (?:bugs|issues)\b",
    r"\bsearch for (?:bugs|issues)\b",
    r"\bhunt\b.{0,20}\b(?:bugs|issues)\b",
    r"\b(?:bugs|issues).{0,20}\bhunt\b",
)

# SWE-sweep-style hunts: expected behavior comes from docs/contracts, not tests alone.
_CONTRACT_HUNT_PATTERNS = (
    r"\bexpected behavior\b",
    r"\buser[- ]facing documentation\b",
    r"\baccepted sources of expected behavior\b",
    r"\bin[- ]repo contract\b",
    r"\buniversally accepted expectations\b",
)

# Concrete, single-scope asks should stay narrow even if they mention "bug".
_NARROW_PATTERNS = (
    r"\bonly\s+(?:fix|change|update|edit)\b",
    r"\bsingle\s+(?:bug|file|change|line)\b",
    r"\bjust\s+(?:fix|change|update|edit)\b",
)

_CODE_WORK_HINTS = (
    "bug",
    "fix",
    "repo",
    "codebase",
    "repository",
    "library",
    "package",
    "module",
    "refactor",
    "implement",
    "patch",
    "source",
)

# Honest open-ended exits name remaining work or coverage limits.
_LEGITIMATE_EXIT_MARKERS = (
    "remaining candidate",
    "remaining candidates",
    "still open",
    "did not cover",
    "not covered",
    "blocked further",
    "what blocked",
    "systematically covered",
    "modules reviewed",
    "modules covered",
    "could not continue",
    "left unfixed",
    "not fixed",
    "partial coverage",
    "remaining limitations",
    "stopped short",
)

# Voluntary finish that clearly treats one speculative fix as completion.
_PREMATURE_SINGLE_FIX = (
    "implemented one",
    "fixed one",
    "one bug",
    "a single bug",
    "one repository-discoverable",
    "only one fix",
    "this one fix",
)

_FILE_PATH_RE = re.compile(
    r"[\w./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|c|cc|cpp|h|hpp|rb|php|md)\b",
    re.IGNORECASE,
)
_LINE_REF_RE = re.compile(r":\d{1,5}\b")
_CONTRACT_REGISTER_HEADING = re.compile(
    r"(?:^|\n)#+\s*contract\s+register\b",
    re.IGNORECASE | re.MULTILINE,
)
_MIN_CONTRACT_REGISTER_BULLETS = 2
_MIN_CONTRACT_AREAS_BROAD_HUNT = 3

# Soft floor: open-ended work that stops after a handful of tool calls is early.
_MIN_OPEN_ENDED_TOOL_CALLS = 8
# Soft floor: a hunt that only touched one production file is still a single-module stop.
_MIN_HUNT_PRODUCTION_PATHS = 3
_SOURCE_PATH_RE = re.compile(
    r"[\w./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|c|cc|cpp|h|hpp|rb|php)\b",
    re.IGNORECASE,
)
_NON_PRODUCTION_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|docs?|\.clu|evals|vendor|node_modules|dist|build|__pycache__)(?:/|$)",
    re.IGNORECASE,
)

EARLY_EXIT_NUDGE = (
    "Continue working: this task still looks open-ended or under-researched. "
    "Do not finish after one speculative fix or a compile-only / spot check. "
    "Prefer in-repo research—docs, docstrings, types, configs, and existing tests—"
    "over guessing or external lookup unless the task needs current outside facts. "
    "Keep a short evidence-based candidate list, confirm each against a contract, "
    "apply the smallest complete fix, then keep hunting. "
    "Finish only after systematic coverage of the relevant modules, or report "
    "remaining candidates and what blocked further work. Use tools."
)

NO_RESEARCH_NUDGE = (
    "Before finishing, inspect the work with tools. Prefer in-repo evidence: "
    "layout, project guidance, relevant modules, contracts (docs/docstrings/types), "
    "and runnable tests. Do not conclude from an uninspected guess."
)

CONTRACT_REGISTER_NUDGE = (
    "Build cited business context first: "
    "`python -m clu.agents.contract_graph_cli build . --task '<task>'` "
    "(indexes docs and adds phrase-cited proposals into `.clu/contract-graph.json`). "
    "Treat proposals as unaccepted. Then hunt mismatches against those statements. "
    "The graph is a notebook, not the stop condition: filling verdicts or "
    "`closure` closed=true does not mean the hunt is done. "
    "`python -m clu.agents.contract_graph_cli verdict .clu/contract-graph.json --id <id> --verdict <v> --note '...'`. "
    "A markdown `## Contract register` is a working copy, not completion."
)

THIN_HUNT_NUDGE = (
    "Continue the hunt: closing the contract graph or editing one production module "
    "is not completion. Compare more documented contracts to other production areas, "
    "apply the smallest complete fix for each confirmed mismatch, then keep going. "
    "Finish only after systematic coverage of relevant modules, or report remaining "
    "candidates and what blocked further work. Use tools."
)

EDIT_BEFORE_REGISTER_NUDGE = (
    "Do not edit production source yet. First build or inspect `.clu/contract-graph.json` "
    "using `PYTHONPATH=src python -m clu.agents.contract_graph_cli build <repo-root> --task '<task>'`, "
    "then run the `discover` subcommand to add cited proposals, then publish the `## Contract register` "
    "(see prior guidance): map modules to documented expected behavior, then hunt "
    "mismatches. Tests that happen to pass on checkout are regression guards only—"
    "they are not proof that contracts are satisfied."
)

TESTS_ONLY_EXIT_NUDGE = (
    "Your completion still leans on test pass counts or suite green. For this task, "
    "use the queryable `.clu/contract-graph.json` as a traceability aid (validate it with "
    "`PYTHONPATH=src python -m clu.agents.contract_graph_cli check .clu/contract-graph.json`), "
    "finish only after contract-based evidence: reference your Contract register, "
    "state which expected behaviors you checked (docs/docstrings/types), which "
    "mismatches you fixed, and which areas remain open. Passing the visible pytest "
    "suite does not mean discoverable bugs are exhausted."
)


def is_open_ended_task(task: str) -> bool:
    """True when the ask is a broad hunt rather than a narrow, specified change."""
    text = (task or "").lower()
    if not text.strip():
        return False
    open_ended = any(re.search(pattern, text) for pattern in _OPEN_ENDED_PATTERNS)
    if not open_ended:
        return False
    # Narrow overrides lose when the ask also demands "all" / "as many" / discoverable.
    if any(re.search(pattern, text) for pattern in _NARROW_PATTERNS):
        if re.search(r"\b(?:fix all|as many|discoverable|every bug)\b", text):
            return True
        return False
    return True


def requires_contract_register(task: str) -> bool:
    """True when the harness should require a contract register before edits/finish."""
    text = (task or "").lower()
    if is_open_ended_task(task):
        return True
    return any(re.search(pattern, text) for pattern in _CONTRACT_HUNT_PATTERNS)


def needs_in_repo_research(task: str) -> bool:
    """True for vague/unfamiliar code work that should not finish with zero tools."""
    if is_open_ended_task(task):
        return True
    if requires_contract_register(task):
        return True
    text = (task or "").lower()
    if not text.strip():
        return False
    if not any(hint in text for hint in _CODE_WORK_HINTS):
        return False
    has_file = bool(_FILE_PATH_RE.search(text))
    has_line = bool(_LINE_REF_RE.search(text))
    if has_file and has_line:
        return False
    if has_file and len(text) < 500:
        return False
    return True


def _assistant_texts(messages: list[dict] | None) -> list[str]:
    if not messages:
        return []
    return [
        str(message.get("content") or "")
        for message in messages
        if message.get("role") == "assistant"
    ]


def contract_register_present(messages: list[dict] | None, *, task: str = "") -> bool:
    """True when the agent published a minimally structured contract register."""
    min_bullets = (
        _MIN_CONTRACT_AREAS_BROAD_HUNT
        if is_open_ended_task(task)
        else _MIN_CONTRACT_REGISTER_BULLETS
    )
    for text in _assistant_texts(messages):
        if not _CONTRACT_REGISTER_HEADING.search(text):
            continue
        bullets = len(re.findall(r"(?m)^\s*[-*]\s+\S", text))
        if bullets >= min_bullets:
            return True
    return False


def tests_only_completion_claim(text: str) -> bool:
    """True when the agent treats pytest/suite green as sufficient completion evidence."""
    lower = text.lower()
    test_signals = (
        bool(re.search(r"\b\d+\s+passed\b", lower)),
        "pytest" in lower and "passed" in lower,
        "compileall" in lower and "pass" in lower,
        "visible suite" in lower,
        "tests passed" in lower,
        "targeted suite" in lower,
        "suite:" in lower and "passed" in lower,
    )
    if not any(test_signals):
        return False
    if any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS):
        return False
    contract_signals = (
        "expected behavior",
        "contract register",
        "contract coverage",
        "docstring",
        "documented",
        "user-facing",
        "acceptance criteria",
        "coverage map",
    )
    if any(signal in lower for signal in contract_signals):
        return False
    return True


def production_paths_touched(tool_call_history: list | None) -> set[str]:
    """Distinct production source paths mentioned in mutating bash commands."""
    paths: set[str] = set()
    for call in tool_call_history or []:
        if call.get("name") != "bash":
            continue
        command = (call.get("args") or {}).get("command", "")
        if not command or not _looks_mutating(command):
            continue
        for match in _SOURCE_PATH_RE.findall(command):
            if _NON_PRODUCTION_PATH_RE.search(match):
                continue
            paths.add(match)
    return paths


def load_repo_contract_graph(repo_root: str | None):
    if not repo_root:
        return None
    path = Path(repo_root) / ".clu" / GRAPH_NAME
    if not path.is_file():
        return None
    try:
        return load_contract_graph(path)
    except (OSError, ValueError):
        return None


def min_hunt_contracts(task: str) -> int:
    return _MIN_CONTRACT_AREAS_BROAD_HUNT if is_open_ended_task(task) else _MIN_CONTRACT_REGISTER_BULLETS


def contract_context_ready(messages: list[dict] | None, *, task: str = "", repo_root: str | None = None) -> bool:
    graph = load_repo_contract_graph(repo_root)
    if graph is not None and hunt_contracts(graph):
        return True
    return contract_register_present(messages, task=task)


def _message_text(message: dict) -> str:
    parts = [str(message.get("content") or "")]
    evidence = message.get("evidence")
    if evidence:
        parts.append(str(evidence))
    return "\n".join(parts)


def code_edit_before_register_reason(
    task: str,
    tool_calls: list[dict],
    messages: list[dict] | None,
    *,
    repo_root: str | None = None,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    """Block mutating bash until cited contract context exists."""
    if nudge_count >= max_nudges:
        return None
    if not requires_contract_register(task):
        return None
    if contract_context_ready(messages, task=task, repo_root=repo_root):
        return None
    for tool_call in tool_calls or []:
        if tool_call.get("name") != "bash":
            continue
        command = (tool_call.get("args") or {}).get("command", "")
        if _looks_mutating(command):
            return "edit_before_register"
    return None


def premature_finish_reason(
    task: str,
    message: dict,
    tool_call_history: list,
    *,
    messages: list[dict] | None = None,
    repo_root: str | None = None,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    """Return a reason code if a no-tool finish should be rejected, else None."""
    if nudge_count >= max_nudges:
        return None
    open_ended = is_open_ended_task(task)
    research = needs_in_repo_research(task)
    contract_hunt = requires_contract_register(task)
    if not open_ended and not research and not contract_hunt:
        return None

    tools_used = len(tool_call_history or [])
    text = _message_text(message)
    lower = text.lower()

    if tools_used == 0 and research:
        return "no_research"

    if contract_hunt and not contract_context_ready(messages, task=task, repo_root=repo_root):
        return "no_contract_register"

    if contract_hunt and tests_only_completion_claim(text):
        return "tests_only_exit"

    if not open_ended:
        return None

    if tools_used < _MIN_OPEN_ENDED_TOOL_CALLS:
        return "early_open_ended"

    if any(marker in lower for marker in _PREMATURE_SINGLE_FIX):
        return "single_fix_claim"

    if len(production_paths_touched(tool_call_history)) < _MIN_HUNT_PRODUCTION_PATHS:
        return "thin_hunt"

    if any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS):
        return None

    return None


def nudge_for_reason(reason: str) -> str:
    if reason == "no_research":
        return NO_RESEARCH_NUDGE
    if reason == "no_contract_register":
        return CONTRACT_REGISTER_NUDGE
    if reason == "edit_before_register":
        return EDIT_BEFORE_REGISTER_NUDGE
    if reason == "tests_only_exit":
        return TESTS_ONLY_EXIT_NUDGE
    if reason == "thin_hunt":
        return THIN_HUNT_NUDGE
    return EARLY_EXIT_NUDGE