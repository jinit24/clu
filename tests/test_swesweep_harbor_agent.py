import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from clu.evals import swesweep_harbor_agent as sweep


def test_run_requires_a_repository_in_the_task_container(monkeypatch):
    make_agent = Mock()
    monkeypatch.setattr(sweep, "build_agent", make_agent)
    environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
        return_code=128, stdout="", stderr="fatal: not a git repository",
    )))
    adapter = object.__new__(sweep.CluSweSweepAgent)

    with pytest.raises(RuntimeError, match="not in a Git checkout"):
        asyncio.run(adapter.run("Task instruction", environment, SimpleNamespace()))

    make_agent.assert_not_called()


def test_run_uses_the_container_checkout_without_host_tools(monkeypatch, tmp_path):
    agent = Mock(
        cost_usd=0.11, context=Mock(messages=Mock(return_value=[])),
        tools={}, tool_call_history=[],
    )
    agent.run.return_value = {"role": "done", "content": "Checked a documented behavior"}
    host_tools = tmp_path / "host-tools"
    host_tools.mkdir()
    monkeypatch.setenv("CLU_TOOLS_DIR", str(host_tools))

    def make_trial_agent(**kwargs):
        assert Path(kwargs["tool_directory"]).is_dir()
        assert Path(kwargs["tool_directory"]) != host_tools
        assert not list(Path(kwargs["tool_directory"]).iterdir())
        return agent

    make_agent = Mock(side_effect=make_trial_agent)
    monkeypatch.setattr(sweep, "build_agent", make_agent)
    environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
        return_code=0, stdout="/repo with spaces\n",
    )))
    context = SimpleNamespace(metadata={})
    adapter = object.__new__(sweep.CluSweSweepAgent)

    asyncio.run(adapter.run("Official task instructions.", environment, context))

    assert make_agent.call_args.kwargs["cwd"] == "/repo with spaces"
    assert make_agent.call_args.kwargs["model"] == "gpt-6.2-sol"
    assert make_agent.call_args.kwargs["enable_web"] is False
    assert agent.method_calls[0].args == ("memory",)
    agent.tool_registry.unregister.assert_called_once_with("memory")
    assert agent.run.call_args.args[0].startswith("Official task instructions.")
    assert context.cost_usd == 0.11
    assert "gpt-6.2-sol" in context.model_usage
