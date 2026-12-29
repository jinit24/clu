"""Host-side adapter for facebookresearch/SWE-sweep tasks.

Golden mini-sweeps are saturated for current Clu+model. Official SWE-sweep
(≈4–9% bugs resolved on the leaderboard) is the hard discovery signal:

- agent gets a real repo at a maxbug commit
- no issue text / bug locations
- score = resolved hidden bugs / n_subtasks, zeroed on visible-suite regressions

Generate patches on the host with Clu; score with Harbor/`sweep eval` when Docker
is available (see evals/SWE_SWEEP.md).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

from clu.run.factory import build_agent

DEFAULT_SWESWEEP_ROOT = Path("evals/swe-sweep")
DEFAULT_CHECKOUT_ROOT = Path("evals/checkouts/swe-sweep")

# Small Python-ish tasks useful for smoke / iteration (not the full 100).
PYTHON_SMOKE_TASKS = (
    "swe-sweep__click",
    "swe-sweep__dateutil",
    "swe-sweep__pendulum",
    "swe-sweep__black",
    "swe-sweep__babel",
    "swe-sweep__arrow-py",
)


def resolve_swesweep_root(root: str | Path | None = None) -> Path:
    path = Path(root or os.environ.get("SWESWEEP_ROOT", DEFAULT_SWESWEEP_ROOT))
    path = path.expanduser().resolve()
    if not (path / "tasks").is_dir():
        raise FileNotFoundError(
            f"SWE-sweep tasks not found at {path}. Clone with:\n"
            "  git clone --depth 1 https://github.com/facebookresearch/swe-sweep.git evals/swe-sweep"
        )
    return path


def list_tasks(root: str | Path | None = None) -> list[Path]:
    tasks_dir = resolve_swesweep_root(root) / "tasks"
    return sorted(
        path
        for path in tasks_dir.iterdir()
        if path.is_dir() and path.name.startswith("swe-sweep__") and (path / "task.toml").exists()
    )


def load_task(task_dir: str | Path) -> dict:
    task_path = Path(task_dir)
    meta = tomllib.loads((task_path / "task.toml").read_text())
    instruction = (task_path / "instruction.md").read_text()
    return {
        "path": task_path,
        "name": meta.get("name", task_path.name),
        "toml": meta,
        "instruction": instruction,
        "clone_url": meta["metadata"]["clone_url"],
        "base_ref": meta["metadata"]["base_ref"],
        "n_subtasks": int(meta["metadata"]["n_subtasks"]),
        "container_workdir": meta["environment"]["workdir"],
    }


def localize_instruction(instruction: str, container_workdir: str, host_workdir: Path) -> str:
    """Rewrite container paths in the official instruction for a host checkout."""
    host = str(host_workdir.resolve())
    text = instruction.replace(container_workdir, host)
    # Common phrasing in SWE-sweep instructions.
    text = re.sub(
        r"You are in a container\.\s*The REPOSITORY is checked out at `[^`]+`\.",
        f"The REPOSITORY is checked out at `{host}`.",
        text,
    )
    text += (
        "\n\n## Clu host notes\n"
        f"- Working directory for tools: `{host}`\n"
        "- Prefer editing production source. Do not modify pre-existing tests.\n"
        "- Do not use the network to look up issues, PRs, or future commits.\n"
        "\n## Investigation notes\n"
        "The visible test suite is a regression signal, not the definition of correctness. "
        "Before editing, inspect repository guidance, public docs/API contracts, types, "
        "and implementation callers. For any proposed fix, identify its expected behavior "
        "and in-repo evidence, then verify with focused tests or a small probe when practical. "
        "Make the smallest complete fixes and report remaining limitations. "
        "Do not modify pre-existing tests.\n"
    )
    return text


def checkout_task_repo(
    task: dict,
    checkout_root: str | Path = DEFAULT_CHECKOUT_ROOT,
    *,
    reset: bool = True,
) -> Path:
    """Clone/fetch the upstream repo and hard-reset to the task base_ref."""
    root = Path(checkout_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    dest = root / task["name"]
    if not (dest / ".git").exists():
        if dest.exists():
            shutil.rmtree(dest)
        result = subprocess.run(
            ["git", "clone", task["clone_url"], str(dest)],
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "git clone failed")
    if reset:
        for command in (
            ["git", "fetch", "--tags", "--force", "origin"],
            ["git", "checkout", "--force", task["base_ref"]],
            ["git", "reset", "--hard", task["base_ref"]],
            ["git", "clean", "-fdx"],
            ["git", "tag", "-f", "baseline"],
        ):
            result = subprocess.run(command, cwd=dest, text=True, capture_output=True)
            if result.returncode != 0:
                raise RuntimeError(
                    f"{' '.join(command)} failed: {(result.stderr or result.stdout).strip()}"
                )
    return dest


def collect_patch(repo_dir: str | Path, *, include_untracked: bool = True) -> str:
    """Diff against the baseline tag, optionally limiting collection to indexed paths."""
    repo = Path(repo_dir)
    if include_untracked:
        staged = subprocess.run(
            ["git", "add", "-A"],
            cwd=repo,
            text=True,
            capture_output=True,
        )
        if staged.returncode != 0:
            raise RuntimeError(staged.stderr.strip() or "git add failed")
        # Agent review artifacts must not enter the Harbor patch.
        subprocess.run(
            ["git", "reset", "-q", "HEAD", "--", ".clu"],
            cwd=repo,
            text=True,
            capture_output=True,
        )
    diff_options = ["--cached"] if include_untracked else []
    pathspec = [] if include_untracked else ["--", ".", ":(exclude,top).clu"]
    diff = subprocess.run(
        ["git", "diff", *diff_options, "--binary", "baseline", *pathspec],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    if diff.returncode != 0:
        raise RuntimeError(diff.stderr.strip() or "git diff failed")
    return diff.stdout


def generate_patch(
    task_name: str,
    *,
    swesweep_root: str | Path | None = None,
    checkout_root: str | Path = DEFAULT_CHECKOUT_ROOT,
    run_dir: str | Path,
    model_provider: str = "openai",
    model: str = "gpt-5.6-luna",
    max_loops: int = 200,
    max_cost: float = 10.0,
    api_key_env_var: str = "OPENAI_API_KEY",
    enable_subagents: bool = True,
    enable_work_items: bool = False,
    max_time_seconds: float | None = None,
    subagent_max_loops: int | None = None,
) -> dict:
    """Run Clu on one SWE-sweep task checkout and write model.patch + meta.json.

    Optionally require a work-item ledger before exporting a submission. Higher
    default loops/cost and optional subagents are harness knobs only—not a
    sweep-specific prompt mode.
    """
    root = resolve_swesweep_root(swesweep_root)
    task_dir = root / "tasks" / task_name
    if not task_dir.is_dir():
        raise FileNotFoundError(f"unknown SWE-sweep task: {task_name}")
    task = load_task(task_dir)
    run_path = Path(run_dir).expanduser().resolve()
    if enable_work_items and any(
        (run_path / name).exists() for name in ("model.patch", "draft.patch", "meta.json")
    ):
        raise ValueError("work item mode requires a fresh run directory")
    repo = checkout_task_repo(task, checkout_root=checkout_root, reset=True)
    instruction = localize_instruction(task["instruction"], task["container_workdir"], repo)

    run_path.mkdir(parents=True, exist_ok=True)
    (run_path / "instruction.host.md").write_text(instruction)

    agent = build_agent(
        model_provider=model_provider,
        model=model,
        cwd=str(repo),
        max_cost=max_cost,
        max_loops=max_loops,
        max_time_seconds=max_time_seconds,
        subagent_max_loops=subagent_max_loops,
        api_key_env_var=api_key_env_var,
        schedule_root=None,
        enable_subagents=enable_subagents,
        enable_work_items=enable_work_items,
        enable_web=False,  # fairplay: no out-of-band web
    )
    agent_result = agent.run(instruction)
    patch = collect_patch(repo)
    work_items = agent_result.get("work_items") if enable_work_items else None
    incomplete = enable_work_items and (
        (work_items or {}).get("status") != "complete" or agent_result.get("role") == "exit"
    )
    patch_path = run_path / ("draft.patch" if incomplete else "model.patch")
    patch_path.write_text(patch)
    meta = {
        "task": task["name"],
        "n_subtasks": task["n_subtasks"],
        "clone_url": task["clone_url"],
        "base_ref": task["base_ref"],
        "checkout": str(repo),
        "patch_path": str(patch_path),
        "patch_bytes": len(patch.encode()),
        "cost_usd": agent.cost_usd,
        "loops": agent.loop_count,
        "agent_result": agent_result,
    }
    if enable_work_items:
        meta["work_items"] = work_items
        meta["submission_ready"] = not incomplete
    (run_path / "meta.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")
    return meta


def score_with_sweep(
    task_name: str,
    patch_path: str | Path,
    *,
    swesweep_root: str | Path | None = None,
    jobs_dir: str | Path = "evals/runs/swe-sweep-jobs",
) -> dict:
    """Score a submission via official `sweep eval` (requires Harbor + Docker)."""
    root = resolve_swesweep_root(swesweep_root)
    patch = Path(patch_path).expanduser().resolve()
    if not patch.is_file():
        raise FileNotFoundError(patch)
    jobs = Path(jobs_dir).expanduser().resolve()
    jobs.mkdir(parents=True, exist_ok=True)
    command = [
        "uv",
        "run",
        "sweep",
        "eval",
        task_name,
        str(patch),
        "--output",
        str(jobs),
    ]
    # Prefer project-local uv env inside the cloned swe-sweep tree.
    result = subprocess.run(
        command,
        cwd=root,
        text=True,
        capture_output=True,
    )
    return {
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "jobs_dir": str(jobs),
        "command": command,
    }
