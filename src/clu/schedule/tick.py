from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from clu.run.factory import build_agent
from clu.schedule.jobs import load_jobs, save_jobs


def tick(root: str | Path, clock=None, runner=None) -> dict:
    root = Path(root)
    clock = clock or (lambda: datetime.now().astimezone())

    def run_job(job, task):
        return default_runner(job, task, root)

    runner = runner or run_job
    now = clock()
    jobs = load_jobs(root)
    ran = []
    skipped = []

    for job in jobs:
        if _parse_dt(job["next_run_at"]) > now:
            continue
        if not _acquire_lock(root, job["id"]):
            skipped.append({"id": job["id"], "reason": "running"})
            continue
        try:
            ran.append(_run_due_job(root, job, runner, clock))
        finally:
            _release_lock(root, job["id"])
        save_jobs(root, jobs)

    return {"ran": ran, "skipped": skipped}


def default_runner(job: dict, task: str, schedule_root: str | Path) -> dict:
    agent = build_agent(
        model_provider=job["model_provider"],
        model=job["model"],
        cwd=job.get("cwd"),
        tool_directory=job.get("tool_directory"),
        max_cost=job.get("max_cost"),
        max_loops=job["max_loops"],
        api_key_env_var=job.get("api_key_env_var", "OPENAI_API_KEY"),
        # Scheduled tasks must not recursively create more scheduled jobs.
        schedule_root=None,
    )
    return {
        "result": agent.run(task),
        "cost_usd": agent.cost_usd,
        "loops": agent.loop_count,
        "error": None,
    }


def _run_due_job(root: Path, job: dict, runner, clock) -> dict:
    scheduled_at = job["next_run_at"]
    task = f"Scheduled job {job['id']} at {scheduled_at}.\n\n{job['task']}"
    started = clock()
    try:
        payload = runner(job, task)
    except Exception as error:
        payload = {
            "result": {"role": "exit", "content": "AgentError"},
            "cost_usd": 0.0,
            "loops": 0,
            "error": str(error),
        }
    finished = clock()
    status = "error" if payload.get("error") or (payload.get("result") or {}).get("role") == "exit" else "ok"
    job["last_run_at"] = finished.isoformat()
    job["last_status"] = status
    job["next_run_at"] = _advance(scheduled_at, job["every_seconds"], finished).isoformat()
    _append_run(
        root,
        job["id"],
        {
            "job_id": job["id"],
            "scheduled_at": scheduled_at,
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "status": status,
            "cost_usd": payload.get("cost_usd", 0.0),
            "loops": payload.get("loops", 0),
            "result": payload.get("result"),
            "error": payload.get("error"),
        },
    )
    return {
        "id": job["id"],
        "status": status,
        "cost_usd": payload.get("cost_usd", 0.0),
        "loops": payload.get("loops", 0),
    }


def _advance(next_run_at: str, every_seconds: int, now: datetime) -> datetime:
    nxt = _parse_dt(next_run_at)
    if nxt > now:
        return nxt
    step = timedelta(seconds=every_seconds)
    steps = (now - nxt) // step + 1
    return nxt + steps * step


def _append_run(root: Path, job_id: str, record: dict) -> None:
    path = root / "runs" / f"{job_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(record) + "\n")


def _acquire_lock(root: Path, job_id: str) -> bool:
    path = root / "locks" / f"{job_id}.pid"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not _steal_stale_lock(path):
        return False
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as handle:
        handle.write(str(os.getpid()))
    return True


def _steal_stale_lock(path: Path) -> bool:
    pid = _read_pid(path)
    if pid is not None and _pid_alive(pid):
        return False
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    return True


def _release_lock(root: Path, job_id: str) -> None:
    path = root / "locks" / f"{job_id}.pid"
    if path.exists() and _read_pid(path) == os.getpid():
        path.unlink()


def _read_pid(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.astimezone()
    return parsed
