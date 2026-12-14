"""Read-only repository inventory to orient evidence-driven bug investigations."""
from __future__ import annotations

import os
from pathlib import Path


_SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "vendor",
    "dist", "build", "target", "__pycache__", ".mypy_cache", ".pytest_cache",
}
_SOURCE_SUFFIXES = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java",
    ".kt", ".rb", ".php", ".c", ".h", ".cc", ".cpp", ".cs", ".swift",
    ".sh", ".bash", ".sql",
}
_DOC_NAMES = {"readme", "contributing", "architecture", "security", "agents"}
_MAX_FILES = 1200
_MAX_FILE_BYTES = 192_000
_MAX_TOTAL_BYTES = 8_000_000
# Avoid treating checked-out benchmark targets and their generated artifacts as
# the host repository's production source inventory.
_DEFAULT_SKIP_DIRS = _SKIP_DIRS | {
    "evals", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".clu", "assets",
    "schedules", "bond-rates-at-home", "harbor-docking", "scripts", "docs",
}

# Type is a failure-mode taxonomy; surfaces are comparison lenses, not required gates.
BUG_FAMILIES = [
    {
        "type": "Logic, boundary & input handling",
        "cues": ("parse", "valid", "range", "empty", "boundary", "normalize", "coerce"),
        "surfaces": ["L1", "L2"],
        "validate": "Compare stated behavior with outputs/errors for normal, boundary, empty, None, and malformed inputs.",
    },
    {
        "type": "Contract & integration mismatches",
        "cues": ("import", "interface", "protocol", "callback", "adapter", "client", "handler"),
        "surfaces": ["L2"],
        "validate": "Trace a real caller-to-callee scenario and check values, defaults, return shapes, and errors at each boundary.",
    },
    {
        "type": "Configuration, state & lifecycle",
        "cues": ("config", "environ", "getenv", "setting", "default", "cache", "reset", "close"),
        "surfaces": ["L1", "L2", "L3"],
        "validate": "Vary defaults and overrides one at a time; repeat operations and isolate runs to detect stale or leaked state.",
    },
    {
        "type": "Error handling & recovery",
        "cues": ("exception", "error", "retry", "recover", "fallback", "timeout"),
        "surfaces": ["L1", "L2", "L3"],
        "validate": "Trigger controlled failures; inspect propagation, reported status, cleanup, and subsequent recovery.",
    },
    {
        "type": "Data integrity & persistence",
        "cues": ("serializ", "deserialize", "database", "persist", "transaction", "migration", "write"),
        "surfaces": ["L1", "L2", "L3"],
        "validate": "Check round trips and invariants across storage/restart; exercise partial failure and migration paths.",
    },
    {
        "type": "Concurrency & ordering",
        "cues": ("thread", "async", "lock", "atomic", "concurr", "queue", "race"),
        "surfaces": ["L2", "L3"],
        "validate": "Run competing operations and varied schedules; assert invariants and completion, repeating to expose nondeterminism.",
    },
    {
        "type": "Environment, platform & compatibility",
        "cues": ("platform", "windows", "posix", "path", "symlink", "subprocess", "encoding", "version"),
        "surfaces": ["L2", "L3"],
        "validate": "Reproduce in a controlled environment; vary working directory, filesystem layout, platform, or supported version.",
    },
    {
        "type": "Resource use & availability",
        "cues": ("memory", "resource", "stream", "socket", "pool", "limit", "shutdown", "health"),
        "surfaces": ["L1", "L2", "L3"],
        "validate": "Use bounded stress/fault probes; measure time and resources, and verify limits, cleanup, and recovery.",
    },
    {
        "type": "Security",
        "cues": ("auth", "permission", "sanitize", "escape", "untrusted", "secret", "token", "injection"),
        "surfaces": ["L1", "L2", "L3"],
        "validate": "Trace the trust boundary and verify security requirements with a safe, controlled probe.",
    },
]


def _iter_files(root: Path, *, include_evals: bool = False):
    count = 0
    skip_dirs = _SKIP_DIRS if include_evals else _DEFAULT_SKIP_DIRS
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
        for filename in sorted(files):
            path = Path(base, filename)
            if path.suffix.lower() not in _SOURCE_SUFFIXES and path.name.lower().split(".")[0] not in _DOC_NAMES and filename not in {
                "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "Makefile", "Justfile", "tox.ini", "pytest.ini", "setup.cfg", "setup.py", "requirements.txt", "Pipfile", "composer.json", "Gemfile", "AGENTS.md",
            }:
                continue
            count += 1
            if count > _MAX_FILES:
                return
            yield path


def _read(path: Path) -> str:
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _profile(root: Path, *, include_evals: bool = False) -> dict:
    sources: list[Path] = []
    docs: list[Path] = []
    tests: list[Path] = []
    evidence: list[tuple[Path, str]] = []
    bytes_read = 0
    total_seen = 0
    for path in _iter_files(root, include_evals=include_evals):
        total_seen += 1
        if path.suffix.lower() in _SOURCE_SUFFIXES:
            (tests if any(part.lower() in {"test", "tests", "spec", "specs"} for part in path.parts) or path.name.startswith(("test_", "spec_")) else sources).append(path)
        if path.name.lower().split(".")[0] in _DOC_NAMES or path.name.lower() in {"agents.md", "contributing.md"}:
            docs.append(path)
        if bytes_read >= _MAX_TOTAL_BYTES:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > _MAX_FILE_BYTES or bytes_read + size > _MAX_TOTAL_BYTES:
            continue
        text = _read(path)
        if text:
            bytes_read += size
            evidence.append((path, text))

    family_results = []
    for family in BUG_FAMILIES:
        matches = []
        for path, text in evidence:
            if path.suffix.lower() not in _SOURCE_SUFFIXES or any(part.lower() in {"test", "tests", "spec", "specs"} for part in path.parts) or path.name.startswith(("test_", "spec_")):
                continue
            lowered = text.lower()
            found = [cue for cue in family["cues"] if cue in lowered]
            if found:
                matches.append({"path": _relative(path, root), "cues": found[:4]})
                if len(matches) == 5:
                    break
        family_results.append({
            "type": family["type"],
            "relevant_surfaces": family["surfaces"],
            "candidate_evidence": matches,
            "validation_idea": family["validate"],
            "inference_note": "Keyword matches only suggest where to inspect; they do not establish expected behavior or a bug.",
        })

    boundary_terms = ("subprocess", "os.environ", "getenv", "symlink", "socket", "stdin", "stdout", "stderr", "Path(", "platform")
    boundaries = []
    for path, text in evidence:
        if path.suffix.lower() in _SOURCE_SUFFIXES and any(term.lower() in text.lower() for term in boundary_terms):
            boundaries.append(_relative(path, root))
            if len(boundaries) == 12:
                break

    manifest_names = {
        "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "Makefile", "Justfile", "tox.ini", "pytest.ini", "setup.cfg", "setup.py", "requirements.txt", "Pipfile", "composer.json", "Gemfile",
    }
    manifests = [p for p in root.iterdir() if p.is_file() and p.name in manifest_names]
    return {
        "root": str(root),
        "inventory": {
            "scan_scope": "includes tracked-style project files while excluding eval fixtures/checkouts, generated output, hidden folders, and local data by default" if not include_evals else "includes evaluation files as well as project files; benchmark checkouts can dominate this view",
            "source_files": len(sources),
            "test_files": len(tests),
            "documentation_files": [_relative(p, root) for p in docs[:12]],
            "likely_source_areas": sorted({_relative(p.parent, root) for p in sources})[:20],
            "test_locations": sorted({_relative(p.parent, root) for p in tests})[:12],
            "project_and_test_manifests": sorted(p.name for p in manifests),
            "candidate_system_boundaries": boundaries,
            "scan_limits": {"file_limit": _MAX_FILES, "text_byte_limit": _MAX_TOTAL_BYTES, "max_file_bytes": _MAX_FILE_BYTES, "files_seen": total_seen, "file_inventory_truncated": total_seen >= _MAX_FILES, "text_bytes_read": bytes_read},
        },
        "evidence_guidance": {
            "strong": "User-facing/public API docs and public docstrings/types; verify docs are current.",
            "medium": "Comments near the relevant logic.",
            "weak": "Names/signatures; caller assumptions are inferred and uncertain, so probe them.",
            "tests": "Regression evidence, not proof that expected behavior is fully specified.",
        },
        "comparison_surfaces": {
            "L1": "Inside a unit: compare a function/file with its stated intent; use a small focused probe.",
            "L2": "Between units: trace callers, callees, shared state, and configuration; use a scenario crossing the boundary.",
            "L3": "Across the system: vary process/platform/filesystem/stream conditions; use a controlled environment fixture.",
            "note": "Surfaces are lenses, not mandatory gates. Match evidence to the claim.",
        },
        "bug_families": family_results,
        "workflow": [
            "Extract a testable expected-behavior claim and cite its source and strength.",
            "Pick the useful L1/L2/L3 surface(s); inspect the relevant implementation path and callers.",
            "Probe when practical; compare expected with observed behavior and note confidence/uncertainty.",
            "Fix only a supported mismatch, add focused regression coverage when appropriate, then continue searching.",
            "For undocumented edges, mutate public inputs/environment (empty, None, repeated use, relative paths, unusual streams); treat surprises as candidates, not bugs by themselves.",
        ],
        "limitations": "Static inventory and keyword cues are approximate navigation aids; they do not infer a complete contract, execute tests, or prove the absence/presence of bugs.",
    }


class RepoBugMapTool:
    """Produce a compact, reusable, evidence-aware map of the selected repository."""

    name = "repo_bug_map"

    def __init__(self, cwd: str | Path | None = None):
        self.cwd = Path(cwd or Path.cwd()).expanduser().resolve()

    @property
    def schema(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": "Read-only, bounded static inventory of a repository for evidence-driven bug research. Maps likely code/docs/tests, candidate failure modes, L1/L2/L3 surfaces, and validation ideas. Keyword hits are leads, not bug findings; it does not run code/tests or claim complete contracts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "root": {"type": "string", "description": "Repository directory. Defaults to the current workspace."},
                    "include_evals": {"type": "boolean", "description": "Include eval trees/checkouts. Defaults to false so embedded benchmark repositories do not swamp the host project's map."},
                },
                "additionalProperties": False,
            },
        }

    def call(self, args: dict) -> dict:
        raw_root = args.get("root") or str(self.cwd)
        root = Path(raw_root).expanduser()
        if not root.is_absolute():
            root = self.cwd / root
        root = root.resolve()
        if not root.is_dir():
            return {"error": f"Repository directory does not exist: {root}"}
        try:
            report = _profile(root, include_evals=bool(args.get("include_evals", False)))
        except OSError as error:
            return {"error": f"Could not inspect repository {root}: {error}"}
        return {"repository_bug_map": report}
