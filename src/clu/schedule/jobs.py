from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path


_EVERY = re.compile(r"^(\d+)([smhd])$")
_CLOCK = re.compile(r"^(\d{2}):(\d{2})$")
_JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_every(text: str) -> int:
    match = _EVERY.fullmatch(text.strip())
    if match is None:
        raise ValueError(f"invalid interval: {text}")
    seconds = int(match.group(1)) * _UNIT_SECONDS[match.group(2)]
    if seconds <= 0:
        raise ValueError(f"invalid interval: {text}")
    return seconds


def initial_next_run(at: str, now: datetime) -> datetime:
    match = _CLOCK.fullmatch(at.strip())
    if match is None:
        raise ValueError(f"invalid time: {at}")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour > 23 or minute > 59:
        raise ValueError(f"invalid time: {at}")
    if now.tzinfo is None:
        now = now.astimezone()
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def load_jobs(root: str | Path) -> list[dict]:
    path = Path(root) / "jobs.json"
    if not path.exists():
        return []
    payload = json.loads(path.read_text())
    return list(payload["jobs"])


def save_jobs(root: str | Path, jobs: list[dict]) -> None:
    path = Path(root) / "jobs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"jobs": jobs}, indent=2) + "\n")


def add_job(root: str | Path, job: dict) -> dict:
    job_id = job["id"]
    if _JOB_ID.fullmatch(job_id) is None:
        raise ValueError(f"invalid job id: {job_id}")
    jobs = load_jobs(root)
    if any(existing["id"] == job_id for existing in jobs):
        raise ValueError(f"job already exists: {job_id}")
    jobs.append(job)
    save_jobs(root, jobs)
    return job


def remove_job(root: str | Path, job_id: str) -> dict:
    jobs = load_jobs(root)
    job = _require(jobs, job_id)
    save_jobs(root, [existing for existing in jobs if existing["id"] != job_id])
    return job


def _require(jobs: list[dict], job_id: str) -> dict:
    for job in jobs:
        if job["id"] == job_id:
            return job
    raise ValueError(f"unknown job: {job_id}")
