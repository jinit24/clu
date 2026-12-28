"""Work-item lifecycle for an opted-in, one-shot Clu run."""
from __future__ import annotations

from copy import deepcopy
import json


class WorkItemTool:
    name = "work_item"
    fields = ("objective", "scope", "inputs", "deliverable", "acceptance")

    def __init__(self, registry):
        self.registry = registry
        self.items = {}

    @property
    def schema(self):
        types = {
            "id": "string", **dict.fromkeys(self.fields, "string"),
            "executor": "string", "required": "boolean", "tool": "string",
            "arguments": "string", "evidence": "string", "decision": "string",
        }
        properties = {
            field: {"type": [kind, "null"]} for field, kind in types.items()
        }
        properties["arguments"]["description"] = "Tool arguments as a JSON object string."
        properties["executor"]["enum"] = ["lead", "subagent", "tool", None]
        properties["decision"]["enum"] = ["accept", "block", None]
        properties["action"] = {
            "type": "string",
            "enum": ["create", "start", "poll", "submit", "resolve", "list"],
        }
        return {
            "type": "function", "name": self.name,
            "description": (
                "Track required and optional deliverables. Create with objective, scope, inputs "
                "(empty if none), deliverable, acceptance, executor and required (defaults true). "
                "Start by id; tool executors also need tool and arguments. Poll subagents, "
                "submit lead evidence, then resolve with an accept or block decision and evidence. "
                "Track at least one required deliverable from the user's task; don't create an item "
                "for every command. Returned evidence does not imply acceptance."
            ),
            "parameters": {
                "type": "object", "properties": properties,
                "required": list(properties), "additionalProperties": False,
            },
        }

    def snapshot(self, *, include_results=True):
        required = [item for item in self.items.values() if item["required"]]
        status = "complete" if required and all(
            item["state"] == "accepted" for item in required
        ) else "incomplete"
        return {
            "status": status,
            "unresolved_required": [item["id"] for item in required if item["state"] != "accepted"],
            "items": deepcopy([
                item if include_results else {k: v for k, v in item.items() if k != "result"}
                for item in self.items.values()
            ]),
        }

    def call(self, args):
        action = args.get("action")
        if action == "list":
            return {"ok": True, **self.snapshot(include_results=False)}
        try:
            cost = 0
            if action == "create":
                item = self._create(args)
            else:
                item_id = args.get("id")
                item = self.items.get(item_id) if isinstance(item_id, str) else None
                if item is None:
                    raise ValueError("unknown work item id")
                if action == "start":
                    cost = self._start(item, args)
                elif action == "poll":
                    if item["state"] != "running" or item["executor"] != "subagent":
                        raise ValueError("poll requires a running subagent item")
                    cost = self._worker(item, {"action": "poll", "session_id": item["session_id"]})
                elif action == "submit":
                    if item["state"] != "running" or item["executor"] != "lead":
                        raise ValueError("submit requires a running lead item")
                    item.update(state="returned", result=self._text(args, "evidence"))
                elif action == "resolve":
                    self._resolve(item, args)
                else:
                    raise ValueError("unknown work item action")
            return {"ok": True, "item": deepcopy(item), "cost_usd": cost}
        except ValueError as error:
            return {"ok": False, "error": str(error)}

    @staticmethod
    def _text(args, key, *, allow_empty=False):
        value = args.get(key)
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise ValueError(f"{key} must be {'a' if allow_empty else 'a non-empty'} string")
        return value.strip()

    def _create(self, args):
        spec = {field: self._text(args, field, allow_empty=(field == "inputs"))
                for field in self.fields}
        executor = self._text(args, "executor")
        required = args.get("required")
        if executor not in ("lead", "subagent", "tool"):
            raise ValueError("executor must be lead, subagent, or tool")
        if required is not None and not isinstance(required, bool):
            raise ValueError("required must be a boolean")
        item_id = f"w{len(self.items) + 1}"
        item = dict(spec, id=item_id, executor=executor, required=required is not False,
                    state="ready")
        self.items[item_id] = item
        return item

    def _start(self, item, args):
        if item["state"] not in ("ready", "blocked"):
            raise ValueError("start requires a ready or blocked item")
        executor = item["executor"]
        if executor == "subagent":
            if self.registry.get("subagent") is None:
                raise ValueError("subagents are unavailable")
            task = "\n".join(f"{field.capitalize()}: {item[field]}" for field in self.fields)
            return self._worker(item, {"action": "start", "task": task})
        if executor == "tool":
            tool = self._text(args, "tool")
            if tool in (self.name, "subagent") or self.registry.get(tool) is None:
                raise ValueError("choose a registered tool other than work_item or subagent")
            arguments = json.loads(self._text(args, "arguments"))
            if not isinstance(arguments, dict):
                raise ValueError("arguments must encode a JSON object")
            result = self.registry.call(tool, arguments)
            state = "blocked" if self._failed_tool(result) else "returned"
            item.update(state=state, tool=tool, arguments=arguments, result=result)
        else:
            item.pop("result", None)
            item["state"] = "running"
        item.pop("resolution", None)
        return 0

    @staticmethod
    def _failed_tool(result):
        if not isinstance(result, dict):
            return False
        return (
            result.get("ok") is False or result.get("isError") is True
            or result.get("timed_out") or result.get("interrupted")
            or ("exit_code" in result and result["exit_code"] != 0)
            or result.get("status") in ("error", "failed", "incomplete")
        )

    def _worker(self, item, args):
        result = self.registry.call("subagent", args)
        status = result.get("status")
        session_id = result.get("session_id")
        if session_id:
            item["session_id"] = session_id
        elif args["action"] == "start":
            item.pop("session_id", None)
        item.pop("resolution", None)
        item.update(
            state=("running" if status == "running" and session_id else
                   "returned" if status == "completed" else "blocked"),
            result=result,
        )
        return result.get("cost_usd", 0)

    def _resolve(self, item, args):
        decision = args.get("decision")
        evidence = self._text(args, "evidence")
        if decision == "accept" and item["state"] == "returned":
            item.update(state="accepted", resolution=evidence)
        elif decision == "block" and (
            item["state"] in ("ready", "returned", "blocked")
            or (item["state"] == "running" and item["executor"] == "lead")
        ):
            item.update(state="blocked", resolution=evidence)
        else:
            raise ValueError("accept requires returned work; a running subagent must return before blocking")
