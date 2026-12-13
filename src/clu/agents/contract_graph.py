"""Build and validate a lightweight, evidence-linked repository contract graph.

The graph is deliberately a review artifact, not an inferred specification: agents
may propose claims, but only humans/authoritative repository sources can accept them.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import ast
import io
import json
import re
import tokenize
from typing import Any

SCHEMA_VERSION = 1
GRAPH_NAME = "contract-graph.json"
PLACEHOLDER_STATEMENT = (
    "Review authoritative repository sources and define externally observable behavior for this area."
)
CHECKED_VERDICTS = frozenset({"holds", "mismatch_fixed", "mismatch_unfixed"})
TERMINAL_VERDICTS = CHECKED_VERDICTS | frozenset({"blocked"})
OPEN_VERDICT = "open"
MAX_BLOCKED_FRACTION = 0.2
MIN_BLOCKED_NOTE_CHARS = 24
_GENERIC_BLOCKED_NOTE = re.compile(
    r"bounded inspection|could not verify this contract|retained as unaccepted|"
    r"not inspected|repository-wide hunt|within the (?:available )?budget",
    re.I,
)


@dataclass(frozen=True)
class GraphReport:
    graph: dict[str, Any]
    path: Path
    created: bool


def _relpath(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _readme_files(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("README*") if p.is_file())


def build_contract_graph(root: str | Path, *, task: str = "", output: str | Path | None = None) -> GraphReport:
    """Create a conservative starter graph from repository evidence.

    Does not claim to understand business intent. It indexes likely sources and
    production areas and creates explicitly-provisional claims for human/agent review.
    Existing graph data is preserved; regeneration never silently overwrites it.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repository root does not exist: {root}")
    target = Path(output).resolve() if output else root / ".clu" / GRAPH_NAME
    if target.exists():
        return GraphReport(load_contract_graph(target), target, False)

    guidance = []
    for p in [*root.glob("AGENTS.md"), *root.glob("**/AGENTS.md")]:
        if any(part in {".git", ".venv", "node_modules", "vendor"} for part in p.parts):
            continue
        guidance.append(p)
    evidence_paths = list(dict.fromkeys([*_readme_files(root), *guidance]))
    evidence_paths += [p for p in [root / "pyproject.toml", root / "package.json", root / "Cargo.toml", root / "go.mod"] if p.is_file()]
    sources = [{"id": f"source:{_relpath(p, root)}", "kind": "repository_guidance" if p.name == "AGENTS.md" else "documentation_or_config", "path": _relpath(p, root), "locator": None} for p in evidence_paths]

    excluded = {".git", ".venv", "venv", "node_modules", "vendor", "dist", "build", "__pycache__", ".tox"}
    production_files = []
    for p in root.rglob("*"):
        if not p.is_file() or any(part in excluded for part in p.relative_to(root).parts):
            continue
        rel = p.relative_to(root).as_posix()
        if rel.startswith(("tests/", "test/", "evals/")):
            continue
        if p.suffix.lower() in {".py", ".js", ".ts", ".tsx", ".go", ".rs", ".java", ".rb", ".php"}:
            production_files.append(rel)
    areas: dict[str, list[str]] = {}
    for rel in sorted(production_files):
        parts = Path(rel).parts
        area = "/".join(parts[:2]) if len(parts) > 1 else parts[0]
        areas.setdefault(area, []).append(rel)

    contracts = []
    for area, files in sorted(areas.items()):
        evidence = [s["id"] for s in sources if s["kind"] == "repository_guidance"]
        contracts.append({
            "id": "repo.area." + re.sub(r"[^a-z0-9]+", ".", area.lower()).strip("."),
            "title": f"Behavioral expectations for {area}",
            "statement": PLACEHOLDER_STATEMENT,
            "scope": files[:100],
            "evidence": evidence,
            "confidence": "uncertain",
            "status": "proposed",
            "verification": [],
            "verdict": OPEN_VERDICT,
            "verdict_note": "",
            "questions": ["Which behaviors are user/customer promises rather than incidental implementation details?", "What failure, boundary, and compatibility expectations apply?"],
        })
    graph = {
        "schema_version": SCHEMA_VERSION,
        "repository": {"root_name": root.name, "task": task, "generated_by": "clu.contract_graph", "warning": "Provisional discovery aid, not a complete or authoritative business specification."},
        "sources": sources,
        "areas": [{"id": area, "files": files} for area, files in sorted(areas.items())],
        "contracts": contracts,
        "relations": [],
    }
    discovered = discover_contract_proposals(root, task=task)
    graph = add_contract_proposals(graph, discovered["proposals"])
    graph["repository"]["discovery"] = {
        "files_inspected": len(discovered["files_inspected"]),
        "proposal_count": len(discovered["proposals"]),
        "truncated": discovered["truncated"],
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    save_contract_graph(target, graph)
    return GraphReport(graph, target, True)


def save_contract_graph(path: str | Path, graph: dict[str, Any]) -> None:
    validate_contract_graph(graph)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(graph, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_contract_graph(path: str | Path) -> dict[str, Any]:
    graph = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_contract_graph(graph)
    return graph


def is_placeholder_contract(contract: dict[str, Any]) -> bool:
    statement = (contract.get("statement") or "").strip()
    return statement == PLACEHOLDER_STATEMENT


def hunt_contracts(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """Contracts that encode cited expected behavior (not empty area placeholders)."""
    return [
        contract
        for contract in graph.get("contracts", [])
        if isinstance(contract, dict) and not is_placeholder_contract(contract)
    ]


def hunt_open_ids(graph: dict[str, Any]) -> list[str]:
    open_ids = []
    for contract in hunt_contracts(graph):
        verdict = (contract.get("verdict") or OPEN_VERDICT).strip().lower()
        if verdict not in TERMINAL_VERDICTS:
            open_ids.append(contract.get("id", "<unknown>"))
    return open_ids


def _blocked_note_ok(note: str) -> bool:
    text = (note or "").strip()
    return len(text) >= MIN_BLOCKED_NOTE_CHARS and not _GENERIC_BLOCKED_NOTE.search(text)


def hunt_closure_problems(graph: dict[str, Any], *, min_contracts: int = 3) -> list[str]:
    """Why the hunt is not closed. Empty means process-complete (not Harbor score)."""
    items = hunt_contracts(graph)
    problems = []
    if len(items) < min_contracts:
        return ["too_few_cited"]
    if hunt_open_ids(graph):
        problems.append("open")
    blocked = [c for c in items if (c.get("verdict") or "").strip().lower() == "blocked"]
    checked = [c for c in items if (c.get("verdict") or "").strip().lower() in CHECKED_VERDICTS]
    if not blocked:
        return problems
    if not checked:
        problems.append("no_checked_verdicts")
    if len(blocked) / len(items) > MAX_BLOCKED_FRACTION:
        problems.append("too_many_blocked")
    notes = [(c.get("verdict_note") or "").strip().lower() for c in blocked]
    if len(blocked) >= 3 and notes and len(set(notes)) == 1:
        problems.append("cloned_blocked_notes")
    if any(not _blocked_note_ok(c.get("verdict_note") or "") for c in blocked):
        problems.append("generic_blocked")
    return problems


def hunt_is_closed(graph: dict[str, Any], *, min_contracts: int = 3) -> bool:
    return not hunt_closure_problems(graph, min_contracts=min_contracts)


def set_contract_verdict(
    graph: dict[str, Any],
    contract_id: str,
    verdict: str,
    *,
    note: str = "",
) -> dict[str, Any]:
    """Record a hunt verdict. Does not promote status to accepted."""
    verdict = verdict.strip().lower()
    if verdict not in TERMINAL_VERDICTS:
        raise ValueError(f"verdict must be one of {sorted(TERMINAL_VERDICTS)}")
    if verdict == "blocked" and not _blocked_note_ok(note):
        raise ValueError(
            "blocked requires a specific note for this contract (missing tool, "
            "truncated file, would need out-of-band knowledge). Bulk or generic "
            "'could not verify' notes are not allowed."
        )
    updated = json.loads(json.dumps(graph))
    for contract in updated.get("contracts", []):
        if contract.get("id") != contract_id:
            continue
        contract["verdict"] = verdict
        contract["verdict_note"] = note
        validate_contract_graph(updated)
        return updated
    raise ValueError(f"unknown contract id: {contract_id}")


def validate_contract_graph(graph: dict[str, Any]) -> list[str]:
    """Raise ValueError for invalid structure/references; return an empty issue list otherwise."""
    errors = []
    if not isinstance(graph, dict) or graph.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    for key in ("sources", "areas", "contracts", "relations"):
        if not isinstance(graph.get(key), list):
            errors.append(f"{key} must be a list")
    ids: set[str] = set()
    for group in (graph.get("sources", []), graph.get("contracts", []), graph.get("areas", [])):
        for item in group if isinstance(group, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
                errors.append("every graph node must have a non-empty id")
                continue
            if item["id"] in ids:
                errors.append(f"duplicate id: {item['id']}")
            ids.add(item["id"])
    source_ids = {s["id"] for s in graph.get("sources", []) if isinstance(s, dict) and isinstance(s.get("id"), str)}
    for contract in graph.get("contracts", []) if isinstance(graph.get("contracts"), list) else []:
        if not isinstance(contract, dict):
            continue
        for field in ("statement", "status", "confidence"):
            if not isinstance(contract.get(field), str) or not contract[field].strip():
                errors.append(f"contract {contract.get('id', '<unknown>')} requires {field}")
        if not isinstance(contract.get("evidence"), list):
            errors.append(f"contract {contract.get('id', '<unknown>')} evidence must be a list")
        else:
            for ref in contract["evidence"]:
                if isinstance(ref, str):
                    valid = ref in source_ids
                elif isinstance(ref, dict):
                    valid = isinstance(ref.get("path"), str) and isinstance(ref.get("line"), int) and isinstance(ref.get("excerpt"), str)
                else:
                    valid = False
                if not valid:
                    errors.append(f"contract {contract.get('id', '<unknown>')} has invalid evidence reference {ref!r}")
    if errors:
        raise ValueError("Invalid contract graph:\n- " + "\n- ".join(errors))
    return []


def graph_summary(graph: dict[str, Any]) -> str:
    contracts = graph.get("contracts", [])
    by_status: dict[str, int] = {}
    by_verdict: dict[str, int] = {}
    for contract in contracts:
        status = contract.get("status", "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        if is_placeholder_contract(contract):
            continue
        verdict = (contract.get("verdict") or OPEN_VERDICT).strip().lower()
        by_verdict[verdict] = by_verdict.get(verdict, 0) + 1
    hunt = hunt_contracts(graph)
    open_ids = hunt_open_ids(graph)
    closed = "closed" if hunt_is_closed(graph) else "open"
    return (
        f"{len(graph.get('areas', []))} areas; {len(contracts)} contracts; "
        f"hunt={len(hunt)} {closed} (open={len(open_ids)}); "
        f"statuses={by_status}; verdicts={by_verdict}"
    )


def _normalize_statement(text: str, *, limit: int = 500) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return ""
    first, _, rest = text.partition(". ")
    if rest and len(first) >= 24:
        text = first.rstrip(".") + "."
    return text[:limit]


def _proposal(rel: str, line_no: int, statement: str, *, kind: str, symbol: str = "") -> dict[str, Any] | None:
    statement = _normalize_statement(statement)
    if len(statement) < 24:
        return None
    title = f"{symbol}: {statement}" if symbol else statement
    proposal_id = "proposal." + re.sub(r"[^a-z0-9]+", ".", f"{kind}.{rel}.{symbol}.{line_no}".lower()).strip(".")
    return {
        "id": proposal_id,
        "title": title[:110],
        "statement": statement,
        "kind": kind,
        "scope": [rel],
        "evidence": [{"path": rel, "line": line_no, "excerpt": statement, "kind": kind, "symbol": symbol or None}],
        "confidence": "inferred",
        "status": "proposed",
        "verification": [],
        "verdict": OPEN_VERDICT,
        "verdict_note": "",
        "questions": [
            "Does the implementation match this documented intention?",
            "Are there boundary cases or compatibility exceptions the text implies?",
        ],
    }


def _iter_python_docstrings(text: str, rel: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        doc = ast.get_docstring(node)
        if not doc:
            continue
        if isinstance(node, ast.Module):
            symbol = f"{Path(rel).stem} (module)"
            line_no = 1
            rank = 1
        else:
            symbol = node.name
            line_no = int(getattr(node, "lineno", 1) or 1)
            rank = 0 if not symbol.startswith("_") else 2
        item = _proposal(rel, line_no, doc, kind="docstring", symbol=symbol)
        if item:
            item["_rank"] = rank
            found.append(item)
    return found


def _iter_python_comments(text: str, rel: str) -> list[dict[str, Any]]:
    skip = re.compile(r"^#\s*(?:!|/|\*|noqa|type:|pylint|pragma|coding|encoding|copyright|license|flake8|fmt:|isort:)", re.I)
    found = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            raw = tok.string.strip()
            if skip.match(raw):
                continue
            body = raw.lstrip("#").strip()
            if len(body) < 32:
                continue
            if re.match(r"^(import |from |def |class |return |pass\b)", body):
                continue
            item = _proposal(rel, tok.start[0], body, kind="comment")
            if item:
                item["_rank"] = 3
                found.append(item)
    except tokenize.TokenError:
        return found
    return found


def _iter_doc_paragraphs(text: str, rel: str) -> list[dict[str, Any]]:
    found = []
    lines = text.splitlines()
    buffer: list[str] = []
    start = 1

    def flush():
        nonlocal buffer, start
        if not buffer:
            return
        blob = " ".join(buffer)
        buffer = []
        if re.match(r"^(\.\.|[=*`.\-]{3,}|[0-9]+\. )", blob):
            return
        item = _proposal(rel, start, blob, kind="documentation")
        if item:
            item["_rank"] = 0
            found.append(item)

    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or set(stripped) <= set("=-~*^#"):
            flush()
            continue
        if stripped.startswith(".. ") or stripped.startswith(":") and stripped.endswith(":"):
            flush()
            continue
        if stripped.startswith("#") and rel.endswith(".md"):
            flush()
            continue
        if not buffer:
            start = line_no
        buffer.append(stripped.lstrip("#*- "))
        joined = " ".join(buffer)
        if joined.endswith(".") or len(joined) > 400:
            flush()
    flush()
    return found


def discover_contract_proposals(
    root: str | Path,
    *,
    task: str = "",
    max_files: int = 120,
    max_chars_per_file: int = 20_000,
    max_proposals: int = 150,
) -> dict[str, Any]:
    """Cite expected behavior from docs, docstrings, and comments.

    Does not decide whether implementation matches. That is the hunt: each
    proposal stays proposed/open until a verdict compares code to this text.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repository root does not exist: {root}")
    ignored = {".git", ".venv", "venv", "node_modules", "vendor", "dist", "build", "__pycache__", ".tox"}
    candidates = []
    for p in root.rglob("*"):
        if not p.is_file() or any(part in ignored for part in p.relative_to(root).parts):
            continue
        if p.suffix.lower() not in {".md", ".rst", ".txt", ".py"}:
            continue
        rel = p.relative_to(root).as_posix()
        if rel.startswith(("tests/", "test/", "evals/")):
            continue
        rank = (
            0 if p.name.lower().startswith(("readme", "agents")) else
            1 if rel.startswith(("docs/", "doc/")) else
            2 if rel.startswith(("src/", "lib/")) else
            3,
            rel,
        )
        candidates.append((rank, p, rel))
    candidates.sort(key=lambda item: item[0])
    proposals: list[dict[str, Any]] = []
    inspected = []
    for _, path, rel in candidates[:max_files]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:max_chars_per_file]
        except OSError:
            continue
        inspected.append(rel)
        suffix = path.suffix.lower()
        if suffix in {".md", ".rst", ".txt"}:
            proposals.extend(_iter_doc_paragraphs(text, rel))
        elif suffix == ".py":
            proposals.extend(_iter_python_docstrings(text, rel))
            proposals.extend(_iter_python_comments(text, rel))
    proposals.sort(key=lambda item: (item.get("_rank", 9), item.get("id", "")))
    for item in proposals:
        item.pop("_rank", None)
    truncated_files = len(candidates) > max_files
    truncated_proposals = len(proposals) > max_proposals
    proposals = proposals[:max_proposals]
    return {
        "task": task,
        "root": root.as_posix(),
        "files_inspected": inspected,
        "files_considered": len(candidates),
        "truncated": truncated_files or truncated_proposals,
        "proposals": proposals,
        "limitations": [
            "Contracts are extracted from user-facing docs, docstrings, and comments; they are not proven true.",
            "The hunt is whether implementation matches each statement. Proposals must not be auto-accepted.",
            "Truncation may omit later files or extra docstrings; treat unseen text as not inspected.",
        ],
    }


def add_contract_proposals(graph: dict[str, Any], proposals: list[dict[str, Any]]) -> dict[str, Any]:
    """Append validated candidate proposals without elevating their status/confidence."""
    updated = json.loads(json.dumps(graph))
    existing = {item.get("id") for item in updated.get("contracts", [])}
    for proposal in proposals:
        if proposal.get("status") != "proposed" or proposal.get("confidence") not in {"inferred", "uncertain"}:
            raise ValueError("discovery may add only proposed, non-authoritative contracts")
        if proposal.get("id") in existing:
            continue
        updated.setdefault("contracts", []).append(proposal)
        existing.add(proposal.get("id"))
    validate_contract_graph(updated)
    return updated
