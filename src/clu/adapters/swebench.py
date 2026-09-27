from __future__ import annotations

import json
import subprocess
from pathlib import Path

from clu import Agent


def github_repo_url(repo: str) -> str:
    if repo.startswith(("http://", "https://", "git@")):
        return repo
    if Path(repo).exists():
        return repo
    return f"https://github.com/{repo}.git"


def checkout_repo(repo: str, base_commit: str, checkout_dir: str | Path) -> Path:
    checkout_path = Path(checkout_dir)
    checkout_path.parent.mkdir(parents=True, exist_ok=True)

    if not (checkout_path / ".git").exists():
        if checkout_path.exists() and any(checkout_path.iterdir()):
            raise RuntimeError(f"checkout directory is not empty: {checkout_path}")
        result = subprocess.run(
            ["git", "clone", github_repo_url(repo), str(checkout_path)],
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "git clone failed")

    for command in (
        ["git", "checkout", "--force", base_commit],
        ["git", "reset", "--hard", base_commit],
        ["git", "clean", "-fdx"],
    ):
        result = subprocess.run(command, cwd=checkout_path, text=True, capture_output=True)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"{' '.join(command)} failed")

    return checkout_path


def prepare_swebench_checkout(instance: dict, checkout_root: str | Path) -> Path:
    checkout_name = instance.get("instance_id") or instance["repo"].replace("/", "__")
    checkout_dir = Path(checkout_root) / checkout_name
    return checkout_repo(
        repo=instance["repo"],
        base_commit=instance["base_commit"],
        checkout_dir=checkout_dir,
    )


def build_swebench_task(instance: dict) -> str:
    return f"""Solve this SWE-bench task.

Instance: {instance["instance_id"]}
Repository: {instance.get("repo", "")}

Problem statement:
{instance["problem_statement"]}

Modify the local checkout to fix the issue. Use the available tools.
When you are done, respond without tool calls.
"""


def collect_patch(repo_dir: str | Path) -> str:
    repo_path = Path(repo_dir)
    result = subprocess.run(
        ["git", "diff", "--binary"],
        cwd=repo_path,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "failed to collect git diff")
    return result.stdout


def write_prediction(
    path: str | Path,
    instance_id: str,
    model_name_or_path: str,
    model_patch: str,
) -> dict:
    prediction = {
        "instance_id": instance_id,
        "model_name_or_path": model_name_or_path,
        "model_patch": model_patch,
    }
    prediction_path = Path(path)
    prediction_path.parent.mkdir(parents=True, exist_ok=True)
    with prediction_path.open("a") as file:
        file.write(json.dumps(prediction) + "\n")
    return prediction


def run_swebench_instance(
    instance: dict,
    repo_dir: str | Path,
    agent: Agent,
    predictions_path: str | Path | None = None,
    model_name_or_path: str = "clu",
) -> dict:
    task = build_swebench_task(instance)
    agent_result = agent.run(task)
    patch = collect_patch(repo_dir)
    prediction = {
        "instance_id": instance["instance_id"],
        "model_name_or_path": model_name_or_path,
        "model_patch": patch,
    }
    if predictions_path is not None:
        prediction = write_prediction(
            path=predictions_path,
            instance_id=instance["instance_id"],
            model_name_or_path=model_name_or_path,
            model_patch=patch,
        )
    return {
        "agent_result": agent_result,
        "model_patch": patch,
        "prediction": prediction,
    }
