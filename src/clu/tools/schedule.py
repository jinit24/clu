from __future__ import annotations

from datetime import datetime, timedelta

from clu.schedule.jobs import add_job, initial_next_run, load_jobs, parse_every, remove_job


class ScheduleTool:
    name = "schedule"
    schema = {
        "type": "function",
        "name": "schedule",
        "description": "Save, list, or remove a recurring Clu task. Jobs run only while the Clu scheduler is running. Saving a job does not run it immediately.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "list", "remove"]},
                "id": {"type": "string", "description": "Unique job id; required for add and remove."},
                "task": {"type": "string", "description": "Self-contained task to run; required for add."},
                "every": {"type": "string", "description": "Interval such as 30m, 6h, or 1d; required for add."},
                "at": {"type": "string", "description": "First run at HH:MM local time; optional, defaults to one interval from now."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    }

    def __init__(self, root: str, cwd: str | None = None,
                 model_provider: str = "openai", model: str = "gpt-6-luna",
                 max_loops: int = 5, max_cost: float | None = None,
                 api_key_env_var: str = "OPENAI_API_KEY", clock=None,
                 tool_directory: str | None = None):
        self.root = root
        self.cwd = cwd
        self.model_provider = model_provider
        self.model = model
        self.max_loops = max_loops
        self.max_cost = max_cost
        self.api_key_env_var = api_key_env_var
        self.tool_directory = tool_directory
        self.clock = clock or (lambda: datetime.now().astimezone())

    def call(self, args: dict) -> dict:
        action = args.get("action")
        try:
            if action == "add":
                return self._add(args)
            if action == "list":
                return {"jobs": load_jobs(self.root)}
            if action == "remove":
                return remove_job(self.root, _required(args, "id"))
        except ValueError as error:
            return {"error": str(error)}
        return {"error": f"unknown action: {action}"}

    def _add(self, args: dict) -> dict:
        now = self.clock()
        every_seconds = parse_every(_required(args, "every"))
        first_run = (initial_next_run(args["at"], now) if args.get("at")
                     else now + timedelta(seconds=every_seconds))
        return add_job(self.root, {
            "id": _required(args, "id"),
            "task": _required(args, "task"),
            "every_seconds": every_seconds,
            "cwd": self.cwd,
            "model_provider": self.model_provider,
            "model": self.model,
            "api_key_env_var": self.api_key_env_var,
            "tool_directory": self.tool_directory,
            "max_loops": self.max_loops,
            "max_cost": self.max_cost,
            "next_run_at": first_run.isoformat(),
            "last_run_at": None,
            "last_status": None,
        })


def _required(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")
    return value
