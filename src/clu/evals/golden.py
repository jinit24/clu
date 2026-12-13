from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from clu import Agent
from clu.run.factory import build_agent


def list_tasks(suite_dir: str | Path) -> list[Path]:
    root = Path(suite_dir)
    tasks = sorted(
        path
        for path in root.iterdir()
        if path.is_dir() and (path / "instruction.md").exists() and (path / "verify.sh").exists()
    )
    if not tasks:
        raise FileNotFoundError(f"no golden tasks in {root}")
    return tasks


def reset_workspace(task_dir: str | Path) -> Path:
    task_path = Path(task_dir)
    fixture = task_path / "fixture"
    workspace = task_path / "workspace"
    if workspace.exists():
        shutil.rmtree(workspace)
    if fixture.exists():
        shutil.copytree(fixture, workspace)
    else:
        workspace.mkdir(parents=True)
    return workspace


def _verify_env(workspace: Path) -> dict[str, str]:
    """Hermetic scoring env: workspace first on PYTHONPATH, no leftover bytecode."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(workspace.resolve())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_verify(task_dir: str | Path, workspace: str | Path) -> dict:
    verify = (Path(task_dir) / "verify.sh").resolve()
    workspace_path = Path(workspace).resolve()
    result = subprocess.run(
        ["bash", str(verify)],
        cwd=workspace_path,
        env=_verify_env(workspace_path),
        text=True,
        capture_output=True,
    )
    return {
        "passed": result.returncode == 0,
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def run_golden_task(task_dir: str | Path, agent: Agent) -> dict:
    task_path = Path(task_dir)
    instruction = (task_path / "instruction.md").read_text()
    workspace = reset_workspace(task_path)
    agent_result = agent.run(instruction)
    verify = run_verify(task_path, workspace)
    return {
        "task": task_path.name,
        "passed": verify["passed"],
        "verify": verify,
        "agent_result": agent_result,
        "tool_calls": agent.tool_call_history,
        "cost_usd": agent.cost_usd,
        "loops": agent.loop_count,
        "workspace": str(workspace),
    }


def run_golden_suite(
    suite_dir: str | Path,
    run_dir: str | Path,
    *,
    model_provider: str = "openai",
    model: str = "gpt-6-luna",
    max_loops: int = 5,
    max_cost: float = 1.0,
    api_key_env_var: str = "OPENAI_API_KEY",
) -> dict:
    run_path = Path(run_dir)
    run_path.mkdir(parents=True, exist_ok=True)
    summary_path = run_path / "summary.json"
    results = []
    for task_dir in list_tasks(suite_dir):
        workspace = reset_workspace(task_dir)
        agent = build_agent(
            model_provider=model_provider,
            model=model,
            cwd=str(workspace),
            max_cost=max_cost,
            max_loops=max_loops,
            api_key_env_var=api_key_env_var,
        )
        instruction = (task_dir / "instruction.md").read_text()
        agent_result = agent.run(instruction)
        verify = run_verify(task_dir, workspace)
        results.append(
            {
                "task": task_dir.name,
                "passed": verify["passed"],
                "verify": verify,
                "agent_result": agent_result,
                "tool_calls": agent.tool_call_history,
                "cost_usd": agent.cost_usd,
                "loops": agent.loop_count,
                "workspace": str(workspace),
            }
        )
    summary = {
        "suite": str(suite_dir),
        "passed": sum(1 for row in results if row["passed"]),
        "total": len(results),
        "results": [
            {
                "task": row["task"],
                "passed": row["passed"],
                "cost_usd": row["cost_usd"],
                "loops": row["loops"],
            }
            for row in results
        ],
    }
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    (run_path / "full.json").write_text(json.dumps(results, indent=2, default=str) + "\n")
    return {"summary_path": str(summary_path), "summary": summary, "results": results}
