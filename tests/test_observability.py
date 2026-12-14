import json

from clu.observability import record, render_dashboard, snapshot


def test_snapshot_aggregates_run_metrics_and_ignores_corrupt_lines(tmp_path, monkeypatch):
    perf = tmp_path / "perf"
    crashes = tmp_path / "crashes"
    perf.mkdir()
    crashes.mkdir()
    events = [
        {"name": "model.call", "run": "a", "ms": 100, "ok": True},
        {"name": "shell", "run": "a", "ms": 5, "ok": True},
        {"name": "model.call", "run": "b", "ms": 300, "ok": True},
    ]
    (perf / "events.jsonl").write_text("\n".join(map(json.dumps, events)) + "\n{broken\n")
    (crashes / "events.jsonl").write_text('{"op":"crash"}\n{bad\n')
    monkeypatch.setenv("CLU_CRASHES_DIR", str(crashes))
    data = snapshot(perf)
    assert data["conversations_started"] == 2
    assert data["turns"] == 2
    assert data["tool_calls"] == 1
    assert data["crashes"] == 1
    assert data["latency_ms"]["max"] == 300
    assert data["satisfaction"]["satisfied"] is None


def test_record_does_not_persist_sensitive_attrs_and_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("CLU_PERF_DIR", str(tmp_path))
    monkeypatch.setenv("CLU_PERF_RUN", "test-run")
    record("model.call", model="demo", prompt="private prompt")
    raw = (tmp_path / "events.jsonl").read_text()
    assert "private prompt" not in raw
    assert '"attrs":{}' in raw
    monkeypatch.setenv("CLU_PERF", "0")
    record("model.call", model="demo")
    assert len((tmp_path / "events.jsonl").read_text().splitlines()) == 1


def test_dashboard_escapes_untrusted_run_names():
    data = {"health": {"status": "ok"}, "conversations_started": 1, "turns": 0, "failures": 0, "cpu": {}, "memory": {},
            "tool_calls": 0, "crashes": 0, "latency_ms": {"p50": None, "p95": None},
            "by_run": [{"run": "<script>alert(1)</script>", "turns": 0, "tool_calls": 0}],
            "data_note": "local", "satisfaction": {"note": "no feedback"}}
    page = render_dashboard(data)
    assert "<script>" not in page
    assert "&lt;script&gt;" in page


def test_snapshot_only_counts_tool_events(tmp_path, monkeypatch):
    import json
    from clu.observability import snapshot

    monkeypatch.setenv("CLU_PERF_DIR", str(tmp_path))
    monkeypatch.setenv("CLU_CRASHES_DIR", str(tmp_path / "crashes"))
    (tmp_path / "events.jsonl").write_text("\n".join(json.dumps(event) for event in [
        {"name": "conversation.started", "run": "r1"},
        {"name": "conversation.finished", "run": "r1", "ok": False},
        {"name": "model.call", "run": "r1", "ok": True, "ms": 5},
        {"name": "shell", "run": "r1", "ok": False},
    ]))
    data = snapshot()
    assert data["tool_calls"] == 1
    assert data["by_run"] == [{"run": "r1", "turns": 1, "tool_calls": 1}]
    assert data["failures"] == 1
    assert data["conversation_failures"] == 1



def test_configured_crash_directory_is_used_and_failure_units_are_separate(tmp_path, monkeypatch):
    import json
    from clu.observability import snapshot

    perf = tmp_path / "perf"
    crashes = tmp_path / "custom-crashes"
    perf.mkdir()
    crashes.mkdir()
    events = [
        {"name": "model.call", "run": "r", "ok": False, "ms": 5},
        {"name": "conversation.finished", "run": "r", "ok": False},
    ]
    (perf / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
    (crashes / "events.jsonl").write_text(json.dumps({"op": "crash", "id": "c1"}) + "\n")
    monkeypatch.setenv("CLU_CRASHES_DIR", str(crashes))
    data = snapshot(perf)
    assert data["crashes"] == 1
    assert data["failures"] == 1
    assert data["conversation_failures"] == 1


def test_nearest_rank_percentile_small_sample_sets():
    from clu.observability import _percentile

    assert _percentile([10, 20], .50) == 10
    assert _percentile([10, 20], .95) == 20
    assert _percentile([], .95) is None


def test_snapshot_uses_archived_crash_directory_and_reports_active_work(tmp_path, monkeypatch):
    perf = tmp_path / "perf"
    crashes = tmp_path / "crashes"
    perf.mkdir()
    crashes.mkdir()
    (perf / "events.jsonl").write_text("\n".join(map(json.dumps, [
        {"name": "conversation.started", "run": "live", "ok": True},
        {"name": "conversation.started", "run": "done", "ok": True},
        {"name": "conversation.finished", "run": "done", "ok": False},
    ])))
    (crashes / "events.jsonl").write_text(json.dumps({"op": "crash", "id": "archived"}))
    monkeypatch.delenv("CLU_CRASHES_DIR", raising=False)
    data = snapshot(perf)
    assert data["active_conversations"] == 1
    assert data["health"]["status"] == "degraded"
    assert data["crashes"] == 1


def test_snapshot_tolerates_resource_sampling_failure(tmp_path, monkeypatch):
    import clu.observability as observability

    monkeypatch.setattr(observability, "_resource_sample", lambda: None)
    data = observability.snapshot(tmp_path)
    assert data["cpu"]["available"] is False
    assert data["memory"]["available"] is False


def test_monitor_sample_uses_portable_platform_detection(monkeypatch):
    import types
    import clu.observability as observability

    monkeypatch.setattr(observability, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setitem(__import__("sys").modules, "resource", types.SimpleNamespace(
        RUSAGE_SELF=0,
        getrusage=lambda _: types.SimpleNamespace(ru_maxrss=2, ru_utime=1.5, ru_stime=0.5),
    ))
    assert observability.monitor_sample()["peak_rss_bytes"] == 2048


def test_dashboard_recent_activity_is_bounded_and_never_leaks_arbitrary_attrs(tmp_path):
    from clu.observability import snapshot
    events = []
    for i in range(160):
        events.append({"name": "model.call", "run": f"r{i}", "t": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z", "ms": i,
                       "ok": i % 4 != 0, "attrs": {"model": "demo", "prompt": "secret-prompt", "error_type": "Timeout" if i % 4 == 0 else ""}})
    (tmp_path / "events.jsonl").write_text("\n".join(json.dumps(event) for event in events))
    data = snapshot(tmp_path)
    assert len(data["recent_events"]) == 100
    assert len(data["timeline"]) <= 24
    assert data["recent_events"][0]["time"] >= data["recent_events"][-1]["time"]
    page = render_dashboard(data)
    assert "secret-prompt" not in page
    assert "Recent events" in page and "Model usage" in page and "Activity" in page
    assert 'Time UTC</th><th scope="col">Run</th><th scope="col">Event' in page


def test_dashboard_render_handles_empty_snapshot_and_untrusted_event_fields():
    from clu.observability import render_dashboard
    page = render_dashboard({"health": {"status": "unknown"}, "recent_events": [{"event": "<script>", "time": "<x>", "run": "<img>", "ok": True}],
                             "timeline": [], "by_model": [], "by_run": [], "cpu": {}, "memory": {}})
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
    assert "No timestamped activity" in page


def test_snapshot_degrades_health_for_individual_failed_calls(tmp_path, monkeypatch):
    from clu.observability import snapshot
    monkeypatch.setenv("CLU_CRASHES_DIR", str(tmp_path / "missing-crashes"))
    (tmp_path / "events.jsonl").write_text(json.dumps({"name": "model.call", "run": "r", "ms": 2, "ok": False}))
    assert snapshot(tmp_path)["health"]["status"] == "degraded"



def test_dashboard_server_serves_live_refresh_page_and_security_headers(monkeypatch):
    from clu.dashboard import _page

    page = _page({"health": {"status": "ok"}, "cpu": {}, "memory": {}, "by_model": [], "by_run": []}, 1)
    assert "setInterval" in page
    assert "fetch('/', {cache: 'no-store'})" in page
    assert "document.querySelector('main')?.replaceWith(main)" in page
    assert "location.replace" not in page
    assert "snapshot=" not in page
