"""Coarse task-shape heuristics for BaseAgent exit gating.

Recognize open-ended or vague work so the harness can refuse early voluntary
finishes. Patterns stay generic—no benchmark- or task-specific recipes.
"""

from __future__ import annotations

import re

from clu.tools.bash import _looks_mutating, _shell_segments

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

# Finishes that earned a stop even when spend-budget still has room.
_VERIFIED_COMPLETION_PATTERNS = (
    r"\bverified\b",
    r"\btests? (?:pass|passed|green)\b",
    r"\bpassing (?:tests?|suite)\b",
    r"\bremaining limitations?\b",
    r"\bhere(?:'s| is) what (?:changed|i (?:did|changed|fixed|verified))\b",
    r"\bcompleted (?:the )?(?:fix|change|task|request)\b",
    r"\bfinal (?:diff|result|answer)\b",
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

# Soft floor: open-ended work that stops after a handful of tool calls is early.
_MIN_OPEN_ENDED_TOOL_CALLS = 8
_SOURCE_PATH_RE = re.compile(
    r"[\w./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|c|cc|cpp|h|hpp|rb|php)\b",
    re.IGNORECASE,
)
_NON_PRODUCTION_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|docs?|\.clu|evals|vendor|node_modules|dist|build|__pycache__)(?:/|$)",
    re.IGNORECASE,
)

NO_PROGRESS_NUDGE = (
    "Do not stop with a generic no-findings response. Summarize which production "
    "areas and documented contracts you actually examined, what concrete candidate "
    "mismatches you evaluated, and what blocked reproducing or fixing any supported "
    "issue. If none were found, expand the search across another relevant area first."
)

EARLY_EXIT_NUDGE = (
    "Continue working: this task still looks open-ended or under-researched. "
    "Do not finish after one speculative fix or a compile-only / spot check. "
    "Prefer in-repo research—docs, docstrings, types, configs, and existing tests—"
    "over guessing or external lookup unless the task needs current outside facts. "
    "Keep a short evidence-based candidate list, compare each against a cited contract, "
    "and use runnable probes when practical; fix supported mismatches, then keep hunting. "
    "Finish only after systematic coverage of the relevant modules, or report "
    "remaining candidates and what blocked further work. Use tools."
)

NO_RESEARCH_NUDGE = (
    "Before finishing, inspect the work with tools. Prefer in-repo evidence: "
    "layout, project guidance, relevant modules, contracts (docs/docstrings/types), "
    "and runnable tests. Do not conclude from an uninspected guess."
)

CAPABILITY_DENIAL_NUDGE = (
    "Do not claim tools are unavailable. Function tools are already provided this turn. "
    "Use them now: `bash` is a general local shell (repo cwd) for OS actions such as "
    "opening apps (`open -a 'Google Chrome' …` on macOS, `xdg-open`/`google-chrome` on "
    "Linux), running commands, and inspecting the environment. Prefer a concrete tool "
    "call over asking the user to do it. If a call fails, report the exact error and try "
    "a different supported route."
)

ACTION_WITHOUT_TOOLS_NUDGE = (
    "This request needs local action. Call a tool before answering—usually `bash` for "
    "shell/OS work, or another provided tool that fits. Do not finish with a capability "
    "disclaimer; try a concrete command and report what happened."
)

EXPLORE_ONLY_FINISH_NUDGE = (
    "You only inspected the environment—no mutating change landed. For this action "
    "request, apply a concrete fix (edit/write/install/config) or report a hard "
    "blocker with evidence. Do not finish after exploration alone."
)

NO_E2E_PROOF_NUDGE = (
    "A mutating change landed, but there is still no end-to-end verification after "
    "it (passing test/build, or a successful service check). Run one concrete "
    "verification now and only finish with that evidence—or report what blocked "
    "verification."
)

# Tasks where a mutate without a follow-up verify is not a respectable finish.
_E2E_TASK_RE = re.compile(
    r"\b(fix|implement|patch|repair|install|deploy|serve|configure|build|"
    r"add|create|write|update|refactor)\b",
    re.IGNORECASE,
)

GAVE_UP_NUDGE = (
    "Do not stop or hand the work back to the user yet. Tools are available—use them to "
    "make progress now. Prefer `bash` for local shell/OS actions and inspection. If a "
    "route fails, try a meaningfully different supported approach and report exact "
    "errors. Only finish after you have tried, or after stating what remains blocked "
    "with evidence from those attempts."
)

# Mimics a demanding user follow-up after the agent claims it is done.
KEEP_GOING_NUDGE = (
    "Don't ask me — keep going. You have everything you need to push this further. "
    "Go deeper; better results are needed. Improve the answer with more concrete "
    "work, stronger evidence, and tool use where it helps—do not stop or hand "
    "work back to me yet."
)

# Opt-in adversarial pairs: finish only after a pair outcome is visible.
NO_PAIR_CONSENSUS_NUDGE = (
    "Adversarial pair mode is on and a pair was started, but there is still no "
    "CONSENSUS: or UNRESOLVED: outcome in context. Poll/message the pair, require "
    "them to debate via mailbox, then cite CONSENSUS: or explain UNRESOLVED: "
    "before finishing. Do not present a worker draft as verified truth."
)

_CAPABILITY_DENIAL_PATTERNS = (
    r"\bdon'?t have (?:any )?tools?\b",
    r"\bdo not have (?:any )?tools?\b",
    r"\bno (?:access to |available )?tools?\b",
    r"\btools? (?:are|is) (?:not |un)available\b",
    r"\bwithout (?:any )?(?:tool|browser|gui|desktop) access\b",
    r"\bcan(?:not|'t) (?:use|open|launch|access|control|drive)\b.{0,40}\b(?:tool|browser|chrome|gui|desktop)\b",
    r"\bno (?:browser|chrome|gui|desktop) tool\b",
    r"\bi(?:'m| am) (?:just|only) (?:a )?text(?:-|\s)based\b",
    r"\bi(?:'m| am) unable to (?:use|open|launch|access|control)\b",
)

# Voluntary stops that defer work or claim inability without trying tools.
_GIVE_UP_PATTERNS = (
    r"\bas an ai(?:\s+language model)?\b",
    r"\bi(?:'m| am) (?:not |un)able to\b",
    r"\bi can(?:not|'t)\b",
    r"\bi don'?t have (?:the )?(?:ability|access|capability|permission)\b",
    r"\byou(?:'ll| will) need to\b",
    r"\byou (?:should|can|must) (?:run|open|launch|execute|do)\b",
    r"\bplease (?:run|open|launch|execute|do) (?:that|it|this|the)\b",
    r"\bwithout (?:direct )?access\b",
    r"\bi lack (?:the )?(?:ability|access|tools?)\b",
)

_ACTION_REQUEST_RE = re.compile(
    r"\b(?:open|launch|start|run|use|install|browse|navigate|execute|click|type|download)\b",
    re.IGNORECASE,
)
_SIMPLE_QA_RE = re.compile(
    r"^\s*(?:what|who|when|where|why|how|is|are|does|do|can|could|should|explain|define|tell me)\b",
    re.IGNORECASE,
)

CONTRACT_REGISTER_NUDGE = (
    "Before finishing this broad hunt, keep a concise working register of the "
    "strongest expected-versus-observed candidates. For each, record the expected "
    "behavior and its source/strength, the actual behavior and evidence, and whether "
    "a mismatch is supported, uncertain, or ruled out. Do not create a graph or "
    "treat the register as a completion gate; continue searching other relevant "
    "areas and report coverage limits."
)

EDIT_BEFORE_REGISTER_NUDGE = (
    "Before editing production code, state the concrete expected-versus-observed "
    "mismatch and its evidence. Rank expected-behavior sources: public docs and "
    "public docstrings/types are strong; nearby comments are medium; names and "
    "signatures are weak; caller assumptions are inferred and uncertain, so probe "
    "them before treating them as a bug. Inspect source evidence and contracts "
    "yourself, then validate candidates with evidence fitted to L1/L2/L3. Keyword "
    "cues are not findings or proof of completeness. For undocumented edges, try systematic "
    "input/environment variations (empty, None, repeated use, paths, streams, "
    "platforms). A graph is optional; this is not a requirement to register every "
    "claim before making a supported fix."
)


TESTS_ONLY_EXIT_NUDGE = (
    "Your completion still leans on test pass counts or suite green. State which "
    "expected-versus-observed behaviors you checked, how strong their expected "
    "evidence is (docs/docstrings/types/comments/names or inferred caller behavior), "
    "what mismatches you fixed or rejected, and which areas remain open. Passing "
    "the visible suite does not mean discoverable bugs are exhausted."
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
    """True when working comparison notes were published; no graph/schema required."""
    return any(_CONTRACT_REGISTER_HEADING.search(text) for text in _assistant_texts(messages))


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


def contract_context_ready(messages: list[dict] | None, *, task: str = "") -> bool:
    """True when a useful, evidence-linked working register has been published."""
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
    tool_call_history: list | None = None,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    """Block production edits until a working evidence register exists."""
    if nudge_count >= max_nudges:
        return None
    if not requires_contract_register(task):
        return None
    if not production_paths_touched(tool_calls):
        return None
    if not contract_context_ready(messages, task=task):
        return "edit_before_register"
    return None


def looks_like_capability_denial(text: str) -> bool:
    lower = (text or "").lower()
    return any(re.search(pattern, lower) for pattern in _CAPABILITY_DENIAL_PATTERNS)


def looks_like_give_up(text: str) -> bool:
    """True when the reply refuses or defers work without evidence of trying."""
    lower = (text or "").lower()
    if any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS):
        return False
    return any(re.search(pattern, lower) for pattern in _GIVE_UP_PATTERNS)


def looks_like_action_request(task: str) -> bool:
    """True for imperative local-action asks that should try tools before finishing."""
    text = (task or "").strip()
    if not text or not _ACTION_REQUEST_RE.search(text):
        return False
    # Pure questions can mention "use" without needing a tool call.
    if _SIMPLE_QA_RE.match(text) and len(text) < 120:
        return False
    return True


def any_mutating_tool(tool_call_history: list | None) -> bool:
    """True when at least one bash tool call looks like a write/mutate."""
    for entry in tool_call_history or []:
        name = entry.get("name") or entry.get("tool")
        if name != "bash":
            continue
        args = entry.get("args") or entry.get("arguments") or {}
        command = args.get("command") if isinstance(args, dict) else None
        if isinstance(command, str) and _looks_mutating(command):
            return True
    return False


def bash_explore_only(tool_call_history: list | None) -> bool:
    """True when bash was used only for inspection (no mutating shell work).

    Non-bash tool use (custom tools, echo stubs) does not count as explore-only;
    those finishes should fall through to keep-going / other gates.
    """
    saw_bash = False
    for entry in tool_call_history or []:
        name = entry.get("name") or entry.get("tool")
        if name != "bash":
            continue
        saw_bash = True
        args = entry.get("args") or entry.get("arguments") or {}
        command = args.get("command") if isinstance(args, dict) else None
        if isinstance(command, str) and _looks_mutating(command):
            return False
    return saw_bash


def needs_e2e_verification(task: str) -> bool:
    """True for fix/implement/serve-style tasks that need post-mutate proof."""
    text = (task or "").strip()
    if not text:
        return False
    # Pure short questions are not E2E work even if they mention "fix".
    if _SIMPLE_QA_RE.match(text) and len(text) < 120:
        return False
    return bool(_E2E_TASK_RE.search(text))


def _bash_command(entry: dict) -> str:
    args = entry.get("args") or entry.get("arguments") or {}
    if isinstance(args, dict):
        command = args.get("command")
        if isinstance(command, str):
            return command
    return ""


def _exit_code(entry: dict) -> int | None:
    content = entry.get("content")
    if isinstance(content, dict) and "exit_code" in content:
        try:
            return int(content["exit_code"])
        except (TypeError, ValueError):
            return None
    return None


def _is_verification_success(entry: dict) -> bool:
    """Successful test/build/service check that can serve as E2E proof."""
    name = entry.get("name") or entry.get("tool")
    if name != "bash":
        return False
    content = entry.get("content") or {}
    if (
        _exit_code(entry) != 0 or content.get("ok") is False
        or content.get("timed_out") or content.get("interrupted")
    ):
        return False
    command = _bash_command(entry).lower()
    segments = _shell_segments(command)
    if not segments or "||" in command:
        return False
    # A check as the very last command can also verify edits earlier in the
    # same call. A pipe, fallback or later command could mask its exit status.
    final = segments[-1]
    if re.search(r"[|&]", final) or _looks_mutating(final):
        return False
    if re.match(r"^(?:[\w./-]+/)?curl\b", final) and not re.search(
        r"(?:^|\s)(?:--fail(?:-with-body)?\b|-[a-z]*f[a-z]*(?=\s|$))", final
    ):
        return False
    if re.fullmatch(r"(?:test|\[)\s+[\d\s=!<>-]+\s*\]?", final):
        return False
    return bool(re.match(
        r"^(?:(?:[\w./-]+/)?(?:pytest|ctest|curl|wget)\b|"
        r"(?:[\w./-]+/)?python(?:[\d.]+)?\s+-m\s+(?:pytest|unittest|compileall)\b|"
        r"(?:cargo|go|npm|pnpm|yarn|mvn)\s+test\b|make\s+(?:test|check)\b|"
        r"systemctl\s+(?:is-active|status)\b|(?:test|verify|healthcheck|smoke)\b|\[\s)",
        final,
    ))


def has_post_mutate_verification(tool_call_history: list | None) -> bool:
    """True when a successful verification appears after the last mutating bash."""
    history = list(tool_call_history or [])
    last_mutate = -1
    for idx, entry in enumerate(history):
        name = entry.get("name") or entry.get("tool")
        if name != "bash":
            continue
        if _looks_mutating(_bash_command(entry)):
            last_mutate = idx
    if last_mutate < 0:
        return False
    return any(_is_verification_success(entry) for entry in history[last_mutate:])


def looks_like_verified_completion(text: str) -> bool:
    lower = (text or "").lower()
    return any(re.search(pattern, lower) for pattern in _VERIFIED_COMPLETION_PATTERNS)


def is_respectable_finish(
    task: str,
    message: dict,
    tool_call_history: list | None,
    *,
    min_tool_calls: int = 1,
) -> bool:
    """True when a voluntary finish should be accepted even if budget remains.

    Spend-budget mode should keep pushing shallow/give-up answers, but must
    still honor hard-earned completions and honest limitation reports.
    """
    text = _message_text(message)
    lower = text.lower()
    if looks_like_capability_denial(lower) or looks_like_give_up(lower):
        return False
    tools_used = len(tool_call_history or [])
    if tools_used < min_tool_calls:
        return False
    if any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS):
        return True
    if needs_e2e_verification(task) and any_mutating_tool(tool_call_history):
        # Textual "verified" claims are not enough without a post-mutate check.
        return has_post_mutate_verification(tool_call_history)
    if looks_like_verified_completion(text):
        return True
    return False


def _tool_inventory_suffix(available_tools: list[str] | None) -> str:
    names = ", ".join(f"`{name}`" for name in (available_tools or [])[:12])
    return f" Available now: {names}." if names else ""


def premature_finish_reason(
    task: str,
    message: dict,
    tool_call_history: list,
    *,
    messages: list[dict] | None = None,
    available_tools: list[str] | None = None,
    nudge_count: int,
    max_nudges: int,
) -> str | None:
    """Return a reason code if a no-tool finish should be rejected, else None."""
    if nudge_count >= max_nudges:
        return None

    tools_used = len(tool_call_history or [])
    text = _message_text(message)
    lower = text.lower()
    has_tools = bool(available_tools)

    # Task-shape-independent persistence: when tools exist, reject finishes that
    # never tried them and instead deny capability, defer to the user, or skip
    # an action request. This is harness policy—not higher model effort.
    if has_tools and tools_used == 0 and looks_like_capability_denial(text):
        return "capability_denial"
    if has_tools and tools_used == 0 and looks_like_give_up(text):
        return "gave_up_without_tools"
    if has_tools and tools_used == 0 and looks_like_action_request(task):
        return "action_without_tools"
    if (
        has_tools
        and tools_used > 0
        and looks_like_action_request(task)
        and bash_explore_only(tool_call_history)
        and not looks_like_verified_completion(text)
        and not any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS)
    ):
        return "explore_only_finish"
    if (
        has_tools
        and tools_used > 0
        and needs_e2e_verification(task)
        and any_mutating_tool(tool_call_history)
        and not has_post_mutate_verification(tool_call_history)
        and not any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS)
    ):
        return "no_e2e_proof"

    open_ended = is_open_ended_task(task)
    research = needs_in_repo_research(task)
    contract_hunt = requires_contract_register(task)
    if not open_ended and not research and not contract_hunt:
        return None

    if tools_used == 0 and research:
        return "no_research"

    if contract_hunt and not contract_context_ready(messages, task=task):
        return "no_contract_register"

    if contract_hunt and tests_only_completion_claim(text):
        return "tests_only_exit"

    if not open_ended:
        return None

    if tools_used < _MIN_OPEN_ENDED_TOOL_CALLS:
        return "early_open_ended"

    if any(marker in lower for marker in _PREMATURE_SINGLE_FIX):
        return "single_fix_claim"

    if any(marker in lower for marker in _LEGITIMATE_EXIT_MARKERS):
        return None

    # Open-ended discovery requests need a concrete progress report. This still
    # allows honest partial completion, but rejects generic "nothing found"
    # responses after only a small amount of exploration.
    if contract_hunt and not production_paths_touched(tool_call_history):
        return "no_progress_report"

    return None


def pair_started_in_history(tool_call_history: list | None) -> bool:
    """True when the parent launched an adversarial pair this run."""
    for entry in tool_call_history or []:
        name = entry.get("name") or entry.get("tool")
        if name != "subagent":
            continue
        args = entry.get("args") or entry.get("arguments") or {}
        if isinstance(args, dict) and args.get("action") == "start_pair":
            return True
        result = entry.get("content") or entry.get("result") or entry.get("output") or {}
        if isinstance(result, dict) and result.get("status") == "pair_started":
            return True
        if isinstance(result, str) and "pair_started" in result:
            return True
    return False


def pair_outcome_present(messages: list[dict] | None, message: dict | None = None) -> bool:
    """True when CONSENSUS:/UNRESOLVED: appears in recent context or the finish text."""
    chunks: list[str] = []
    if message:
        chunks.append(_message_text(message))
    for item in messages or []:
        content = item.get("content")
        if isinstance(content, str):
            chunks.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
                elif isinstance(part, str):
                    chunks.append(part)
    blob = "\n".join(chunks)
    return "CONSENSUS:" in blob or "UNRESOLVED:" in blob


def missing_pair_consensus_reason(
    *,
    adversarial_pairs: bool,
    tool_call_history: list | None,
    messages: list[dict] | None,
    message: dict,
    nudge_count: int,
    max_nudges: int,
    require_consensus: bool = True,
) -> str | None:
    """Light gate: after a pair starts, optionally require CONSENSUS:/UNRESOLVED:."""
    if not adversarial_pairs or not require_consensus:
        return None
    if nudge_count >= max_nudges:
        return None
    if not pair_started_in_history(tool_call_history):
        return None
    if pair_outcome_present(messages, message):
        return None
    return "no_pair_consensus"


def nudge_for_reason(reason: str, *, available_tools: list[str] | None = None) -> str:
    if reason == "no_progress_report":
        return NO_PROGRESS_NUDGE
    if reason == "no_research":
        return NO_RESEARCH_NUDGE
    if reason == "no_contract_register":
        return CONTRACT_REGISTER_NUDGE
    if reason == "edit_before_register":
        return EDIT_BEFORE_REGISTER_NUDGE
    if reason == "tests_only_exit":
        return TESTS_ONLY_EXIT_NUDGE
    if reason == "capability_denial":
        return CAPABILITY_DENIAL_NUDGE + _tool_inventory_suffix(available_tools)
    if reason == "gave_up_without_tools":
        return GAVE_UP_NUDGE + _tool_inventory_suffix(available_tools)
    if reason == "action_without_tools":
        return ACTION_WITHOUT_TOOLS_NUDGE + _tool_inventory_suffix(available_tools)
    if reason == "explore_only_finish":
        return EXPLORE_ONLY_FINISH_NUDGE + _tool_inventory_suffix(available_tools)
    if reason == "no_e2e_proof":
        return NO_E2E_PROOF_NUDGE + _tool_inventory_suffix(available_tools)
    if reason == "no_pair_consensus":
        return NO_PAIR_CONSENSUS_NUDGE
    if reason == "keep_going":
        return KEEP_GOING_NUDGE + _tool_inventory_suffix(available_tools)
    return EARLY_EXIT_NUDGE