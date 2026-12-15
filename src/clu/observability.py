"""Local, opt-in-free operational events and privacy-preserving dashboard summaries.

No prompts, model responses, tool arguments, or identifiers are persisted here.
Set CLU_PERF=0 to disable events; CLU_PERF_DIR and CLU_CRASHES_DIR select local storage.
"""
from __future__ import annotations

import json
import math
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_lock = threading.Lock()


def _path() -> Path:
    root = os.environ.get("CLU_PERF_DIR")
    return (Path(root).expanduser() if root else Path.home() / ".clu" / "perf") / "events.jsonl"


def record(name: str, **attrs: Any) -> None:
    """Record operational event with no arbitrary payload fields."""
    if os.environ.get("CLU_PERF", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    duration = attrs.get("duration_ms", 0)
    try:
        duration = max(0, int(duration))
    except (ValueError, TypeError, OverflowError):
        duration = 0
    try:
        from clu.perf import enabled, recorder
        if enabled():
            recorder().write(name, duration, attrs.get("outcome") != "error", {})
    except (OSError, ImportError):
        return


def snapshot(directory: str | Path | None = None) -> dict:
    """Aggregate local perf and crash JSONL files; malformed lines are ignored."""
    root = Path(directory).expanduser() if directory else _path().parent
    events = _read(root / "events.jsonl")
    # Explicit --dir points at perf logs; same convention used by the CLI's
    # default ~/.clu/perf directory, so sibling crashes live at ../crashes.
    crash_root = Path(os.environ.get("CLU_CRASHES_DIR", str(Path.home() / ".clu" / "crashes"))).expanduser()
    if directory is not None:
        # Explicit --dir is a self-contained dashboard input, useful for archived runs.
        # The environment override still wins for deployments with split log roots.
        if "CLU_CRASHES_DIR" not in os.environ:
            crash_root = root.parent / "crashes"
    crash_events = _read(crash_root / "events.jsonl")
    read_ids = {e.get("id") for e in crash_events if e.get("op") == "read"}
    crashes = [e for e in crash_events if e.get("op") == "crash" and e.get("id") not in read_ids]
    events.sort(key=lambda event: str(event.get("t", "")))
    calls = [e for e in events if e.get("name") == "model.call"]
    tools = [e for e in events if isinstance(e.get("name"), str) and e["name"] not in {"model.call", "conversation.started", "conversation.finished"}]
    call_failures = sum(e.get("ok") is False for e in calls + tools)
    conversation_failures = sum(e.get("name") == "conversation.finished" and e.get("ok") is False for e in events)
    runs: dict[str, list[dict]] = {}
    for e in events:
        runs.setdefault(str(e.get("run", "unknown")), []).append(e)
    durations = sorted(int(e["ms"]) for e in events if e.get("name") == "model.call" and isinstance(e.get("ms"), (int, float)) and not isinstance(e.get("ms"), bool) and math.isfinite(e["ms"]) and e["ms"] >= 0)
    models: dict[str, dict] = {}
    for event in calls:
        attrs = event.get("attrs") if isinstance(event.get("attrs"), dict) else {}
        model = attrs.get("model", "unknown")
        stats = models.setdefault(str(model), {"calls": 0, "failures": 0, "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0, "latencies_ms": []})
        stats["calls"] += 1
        stats["failures"] += event.get("ok") is False
        for key in ("input_tokens", "output_tokens", "reasoning_tokens"):
            value = attrs.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                stats[key] += value
        cost = attrs.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost) and cost >= 0:
            stats["cost_usd"] += cost
        latency = event.get("ms")
        if isinstance(latency, (int, float)) and not isinstance(latency, bool) and math.isfinite(latency) and latency >= 0:
            stats["latencies_ms"].append(int(latency))
    by_model = []
    for name, stats in sorted(models.items()):
        latencies = sorted(stats.pop("latencies_ms"))
        stats["p50_ms"] = _percentile(latencies, .50)
        stats["p95_ms"] = _percentile(latencies, .95)
        by_model.append({"model": name, **stats})
    token_totals = {key: sum(row[key] for row in by_model) for key in ("input_tokens", "output_tokens", "reasoning_tokens")}
    cost_total = sum(row["cost_usd"] for row in by_model)
    sample = _resource_sample()
    resources = sample if isinstance(sample, dict) else {}
    cpu = resources.get("cpu") if isinstance(resources.get("cpu"), dict) else {"available": False, "note": "Process CPU usage unavailable."}
    memory = resources.get("memory") if isinstance(resources.get("memory"), dict) else {"available": False, "note": "Process memory unavailable."}
    started = [e for e in events if e.get("name") == "conversation.started"]
    finished = [e for e in events if e.get("name") == "conversation.finished"]
    active_conversations = max(0, len(started) - len(finished))
    # Event log timestamps are UTC and second-resolution; this is a best-effort
    # current-run indication, not an authoritative distributed health check.
    return {
        "health": {"status": "degraded" if crashes or conversation_failures or call_failures else ("unknown" if not events else "ok"), "perf_events": len(events), "crashes": len(crashes)},
        "active_conversations": active_conversations,
        "conversations_started": sum(e.get("name") == "conversation.started" for e in events) if any(e.get("name") == "conversation.started" for e in events) else len(runs),
        "model_calls": len(calls),
        "by_model": by_model,
        "tokens": token_totals,
        "cost_usd": cost_total,
        "turns": len(calls),
        "tool_calls": len(tools),
        "failures": call_failures,
        "conversation_failures": conversation_failures,
        "crashes": len(crashes),
        "crash_events": sum(e.get("op") == "crash" for e in crash_events),
        "satisfaction": {"satisfied": None, "unsatisfied": None, "note": "Not measured: no explicit user feedback signal is collected."},
        "latency_ms": {"p50": _percentile(durations, .50), "p95": _percentile(durations, .95), "max": durations[-1] if durations else None},
        "cpu": cpu,
        "memory": memory,
        "by_run": [{"run": rid, "turns": sum(e.get("name") == "model.call" for e in es), "tool_calls": sum(e.get("name") not in {"model.call", "conversation.started", "conversation.finished"} and isinstance(e.get("name"), str) for e in es)} for rid, es in sorted(runs.items())],
        "recent_events": _recent_events(events),
        "timeline": _timeline(events),
        "data_note": "Local aggregate telemetry only; counts exclude runs where telemetry is disabled or unavailable.",
    }


def _read(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    result = []
    for line in lines:
        try:
            event = json.loads(line)
            if isinstance(event, dict):
                result.append(event)
        except (ValueError, TypeError):
            continue
    return result


def _percentile(values: list[int], p: float) -> int | None:
    """Nearest-rank percentile (ceil(p*n)); p is in [0, 1]."""
    if not values:
        return None
    return values[max(0, min(len(values) - 1, math.ceil(p * len(values)) - 1))]


def _recent_events(events: list[dict], limit: int = 100) -> list[dict]:
    """Return safe, bounded event summaries; arbitrary attrs and payloads stay private."""
    safe = []
    for event in events:
        name = event.get("name")
        if not isinstance(name, str):
            continue
        attrs = event.get("attrs") if isinstance(event.get("attrs"), dict) else {}
        safe.append({"time": str(event.get("t", ""))[:32], "event": name[:80],
                     "run": str(event.get("run", "unknown"))[:80],
                     "duration_ms": event.get("ms") if isinstance(event.get("ms"), (int, float)) and not isinstance(event.get("ms"), bool) else None,
                     "ok": event.get("ok") if isinstance(event.get("ok"), bool) else None,
                     "model": str(attrs.get("model", ""))[:100], "error_type": str(attrs.get("error_type", ""))[:100]})
    safe.reverse()  # snapshot events are chronological; preserve newest-first order efficiently
    return safe[:limit]


def _timeline(events: list[dict], max_buckets: int = 24) -> list[dict]:
    """Aggregate timestamped activity into bounded time buckets."""
    parsed = []
    for event in events:
        stamp = event.get("t")
        if not isinstance(stamp, str):
            continue
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            parsed.append((when.timestamp(), event))
        except (ValueError, OverflowError, OSError, TypeError):
            continue
    if not parsed:
        return []
    lo, hi = min(x[0] for x in parsed), max(x[0] for x in parsed)
    width = max(60, math.ceil((hi - lo + 1) / max_buckets))
    buckets: dict[int, dict] = {}
    for stamp, event in parsed:
        index = int((stamp - lo) // width)
        bucket = buckets.setdefault(index, {"time": datetime.fromtimestamp(lo + index * width, timezone.utc).strftime("%H:%M"), "calls": 0, "tools": 0, "failures": 0})
        name = event.get("name")
        if name == "model.call":
            bucket["calls"] += 1
        elif name not in {"conversation.started", "conversation.finished"}:
            bucket["tools"] += 1
        if event.get("ok") is False:
            bucket["failures"] += 1
    return [buckets[index] for index in sorted(buckets)]


def render_dashboard(data: dict) -> str:
    """Render an accessible, responsive, dependency-free local operations dashboard."""
    import html
    def esc(value):
        return html.escape(str(value), quote=True)
    health = data.get("health", {}).get("status", "unknown")
    tokens, latency = data.get("tokens") or {}, data.get("latency_ms") or {}
    cpu, memory = data.get("cpu") or {}, data.get("memory") or {}
    cards = [("Conversations", data.get("conversations_started", 0), f"{data.get('active_conversations', 0)} active"),
             ("Model calls", data.get("model_calls", data.get("turns", 0)), f"P95 {latency.get('p95') if latency.get('p95') is not None else '—'} ms"),
             ("Tool calls", data.get("tool_calls", 0), f"{data.get('failures', 0)} failed calls"),
             ("Estimated spend", f"${data.get('cost_usd', 0):.4f}", "Cost data supplied by model instrumentation"),
             ("Input tokens", f"{tokens.get('input_tokens', 0):,}", f"Output {tokens.get('output_tokens', 0):,}"),
             ("Crashes", data.get("crashes", 0), f"{data.get('conversation_failures', 0)} failed conversations")]
    cards_html = "".join(f'<article class="metric"><div class="metric-label">{esc(k)}</div><div class="metric-value">{esc(v)}</div><div class="metric-note">{esc(n)}</div></article>' for k,v,n in cards)
    def table(headers, rows):
        headings = "".join(f'<th scope="col">{esc(h)}</th>' for h in headers)
        empty = f'<tr><td colspan="{len(headers)}" class="empty-cell">No data recorded</td></tr>'
        return f'<div class="table-wrap"><table><thead><tr>{headings}</tr></thead><tbody>{rows or empty}</tbody></table></div>'
    model_rows = "".join('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in (r.get("model","unknown"),r.get("calls",0),r.get("failures",0),f'{r.get("input_tokens",0):,}',f'{r.get("output_tokens",0):,}',f'{r.get("reasoning_tokens",0):,}',f'${r.get("cost_usd",0):.4f}',r.get("p50_ms") if r.get("p50_ms") is not None else '—',r.get("p95_ms") if r.get("p95_ms") is not None else '—'))+'</tr>' for r in data.get("by_model",[]))
    run_rows = "".join(f'<tr><td><code>{esc(r.get("run", ""))}</code></td><td>{r.get("turns",0)}</td><td>{r.get("tool_calls",0)}</td></tr>' for r in data.get("by_run",[]))
    event_counts = {}
    for event in data.get("recent_events", []):
        name = event.get("event", "unknown")
        event_counts[name] = event_counts.get(name, 0) + 1
    event_filters = ''.join(
        f'<button type="button" class="event-filter" data-event-filter="{esc(name)}">'
        f'{esc(name)} <span>{count}</span></button>'
        for name, count in sorted(event_counts.items())
    )
    event_rows = "".join(
        '<tr data-event-name="' + esc(e.get("event", "unknown")) + '">' +
        ''.join(f'<td>{esc(v)}</td>' for v in (
            e.get("time") or '—', e.get("run", "unknown"), e.get("event", ""),
            e.get("model") or '—',
            e.get("duration_ms") if e.get("duration_ms") is not None else '—',
            'OK' if e.get("ok") is True else ('FAIL' if e.get("ok") is False else '—'),
            e.get("error_type") or '—',
        )) + '</tr>'
        for e in data.get("recent_events", [])
    )
    timeline = data.get("timeline", [])
    if timeline:
        w,h,pad=760,180,28
        ceiling=max(1,max(x.get("calls",0)+x.get("tools",0) for x in timeline))
        step=(w-2*pad)/max(1,len(timeline)-1)
        points=[f'{pad+i*step:.1f},{h-pad-(x.get("calls",0)+x.get("tools",0))/ceiling*(h-2*pad):.1f}' for i,x in enumerate(timeline)]
        chart=f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Event volume over time"><polyline points="{" ".join(points)}" fill="none" stroke="#536dfe" stroke-width="4" stroke-linecap="round"/><text x="{pad}" y="{h-5}">{esc(timeline[0].get("time",""))}</text><text x="{w-pad-42}" y="{h-5}">{esc(timeline[-1].get("time",""))}</text></svg>'
        chart_note="Calls and tool invocations per time bucket"
    else:
        chart='<div class="empty">No timestamped activity yet. Run Clu with telemetry enabled to populate this chart.</div>'
        chart_note="Activity is aggregated from local event logs."
    cpu_text=f'{cpu["user_seconds"]:.2f}s user / {cpu["system_seconds"]:.2f}s system' if cpu.get("available") else 'Unavailable'
    mem_text=f'{memory["peak_rss_bytes"]/1048576:.1f} MiB peak RSS' if memory.get("available") else 'Unavailable'
    status_class='good' if health == 'ok' else 'warn'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><title>Clu - Operations</title><style>
:root{{--bg:#f5f7fb;--surface:#fff;--ink:#17233b;--muted:#66738a;--line:#e7ebf2;--accent:#536dfe;--shadow:0 8px 28px #25385a0d}}*{{box-sizing:border-box}}.sr-only{{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 Inter,system-ui,-apple-system,"Segoe UI",sans-serif}}header{{background:#111b31;color:white;padding:25px max(24px,calc((100% - 1240px)/2));display:flex;justify-content:space-between;align-items:center;gap:20px}}h1{{font-size:22px;margin:0}}.brand-sub{{color:#a9b7d0;font-size:13px}}.status{{border-radius:999px;padding:7px 12px;background:#183d36;color:#85e0bc;font-size:12px;font-weight:700;text-transform:uppercase}}.status.warn{{background:#4b321e;color:#ffd08a}}main{{max-width:1240px;margin:28px auto;padding:0 24px}}.toolbar{{display:flex;justify-content:space-between;gap:16px;align-items:center;margin-bottom:18px;color:var(--muted);font-size:13px}}button{{border:1px solid var(--line);background:white;border-radius:8px;padding:8px 12px;font:inherit;cursor:pointer}}button:hover{{border-color:#b9c5ff;background:#f8f9ff}}button:focus-visible{{outline:3px solid #aab7ff;outline-offset:2px}}.grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}}.metric,.panel{{background:var(--surface);border:1px solid var(--line);border-radius:13px;box-shadow:var(--shadow)}}.metric{{padding:18px 20px}}.metric-label{{color:var(--muted);font-size:13px;font-weight:600}}.metric-value{{font-size:29px;font-weight:720;margin:5px 0}}.metric-note,.sub{{color:var(--muted);font-size:12px}}.panel{{padding:20px;margin-top:18px}}.panel h2{{font-size:16px;margin:0 0 4px}}svg{{width:100%;height:190px}}svg text{{font:11px system-ui;fill:var(--muted)}}.table-wrap{{overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:13px;white-space:nowrap}}th{{text-align:left;color:var(--muted);font-size:11px;text-transform:uppercase;background:#f8f9fc}}td,th{{padding:11px 12px;border-bottom:1px solid var(--line)}}tbody tr:hover{{background:#f8faff}}code{{font-size:12px;color:#4456ba}}.cols{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}.empty,.empty-cell{{color:var(--muted);padding:22px;text-align:center}}.event-tools{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:14px 0}}.event-search{{flex:1;min-width:190px;border:1px solid var(--line);border-radius:8px;padding:9px 11px;font:inherit;color:var(--ink)}}.event-search:focus{{outline:3px solid #aab7ff;border-color:var(--accent)}}.event-filter{{font-size:12px;padding:6px 9px}}.event-filter[aria-pressed="true"]{{color:#3046bd;border-color:#b9c5ff;background:#eef1ff}}.event-filter span{{display:inline-block;margin-left:4px;padding:1px 5px;border-radius:999px;background:#eef0f5;color:var(--muted)}}.event-count{{color:var(--muted);font-size:12px;white-space:nowrap}}.event-empty{{display:none;color:var(--muted);padding:22px;text-align:center}}.table-wrap tbody tr[hidden]{{display:none}}footer{{color:var(--muted);font-size:12px;padding:18px 2px 35px}}@media(max-width:800px){{.grid{{grid-template-columns:repeat(2,minmax(0,1fr))}}.cols{{grid-template-columns:1fr}}}}@media(max-width:500px){{header{{padding:20px}}main{{padding:0 14px;margin-top:18px}}.grid{{grid-template-columns:1fr 1fr;gap:9px}}.metric{{padding:13px}}.metric-value{{font-size:22px}}.panel{{padding:14px}}}}
</style></head><body><header><div><h1>Clu operations</h1><div class="brand-sub">Local telemetry - privacy-preserving by design</div></div><div class="status {status_class}" role="status">{esc(health)}</div></header><main><div class="toolbar"><span>{esc(data.get("data_note","Local event-log summary"))}</span><button onclick="location.reload()" aria-label="Refresh dashboard">Refresh</button></div><section class="grid" aria-label="Key metrics">{cards_html}</section><section class="panel"><h2>Activity</h2><div class="sub">{esc(chart_note)} - {len(timeline)} time buckets</div>{chart}</section><div class="cols"><section class="panel"><h2>Model usage</h2><div class="sub">Cost and latency from local model-call events</div>{table(["Model","Calls","Failed","Input tokens","Output tokens","Reasoning","Cost","P50 ms","P95 ms"],model_rows)}</section><section class="panel"><h2>Process resources</h2><div class="sub">Cumulative CPU and peak RSS sampled when rendered</div><p>{esc(cpu_text)}</p><p>{esc(mem_text)}</p><p>{esc(data.get("satisfaction",{}).get("note","Satisfaction is not measured."))}</p></section></div><section class="panel"><h2>Run breakdown</h2>{table(["Run","Model calls","Tool calls"],run_rows)}</section><section class="panel"><h2>Recent events</h2><div class="sub">Latest {len(data.get("recent_events",[]))} summaries; content payloads excluded</div><div class="event-tools"><label class="sr-only" for="event-search">Search events</label><input id="event-search" class="event-search" type="search" placeholder="Search events, runs, models…" autocomplete="off"><button type="button" class="event-filter" data-event-filter="all" aria-pressed="true">All <span>{len(data.get("recent_events",[]))}</span></button>{event_filters}<span id="event-count" class="event-count" aria-live="polite">{len(data.get("recent_events",[]))} events</span></div>{table(["Time UTC","Run","Event","Model","Duration ms","Outcome","Error type"],event_rows)}<div id="event-empty" class="event-empty">No events match. Try another search or filter.</div></section><footer>Telemetry may be incomplete if disabled or local writes failed. Active conversations are inferred and may include stale work after a process exits. Prompts, responses and tool arguments are never shown.</footer></main><script data-dashboard-events>(()=>{{const panel=document.querySelector('#event-search')?.closest('.panel');if(!panel)return;const search=panel.querySelector('#event-search'),rows=[...panel.querySelectorAll('tbody tr[data-event-name]')],filters=[...panel.querySelectorAll('[data-event-filter]')],count=panel.querySelector('#event-count'),empty=panel.querySelector('#event-empty');let active='all';const apply=()=>{{const query=search.value.trim().toLocaleLowerCase();let visible=0;for(const row of rows){{const matchesFilter=active==='all'||row.dataset.eventName===active;const matchesQuery=!query||row.textContent.toLocaleLowerCase().includes(query);row.hidden=!(matchesFilter&&matchesQuery);if(!row.hidden)visible++;}}count.textContent=`${{visible}} of ${{rows.length}} events`;empty.style.display=visible?'none':'block';}};search.addEventListener('input',apply);for(const button of filters)button.addEventListener('click',()=>{{active=button.dataset.eventFilter;for(const item of filters)item.setAttribute('aria-pressed',String(item===button));apply();}});}})();</script></body></html>'''


def _resource_sample() -> dict:
    try:
        sample = monitor_sample()
        return {"cpu": {"available": True, "user_seconds": sample["cpu_user_seconds"], "system_seconds": sample["cpu_system_seconds"]},
                "memory": {"available": True, "peak_rss_bytes": sample["peak_rss_bytes"]}}
    except (ImportError, OSError, AttributeError, ValueError, OverflowError):
        return {"cpu": {"available": False, "note": "Process CPU usage unavailable."},
                "memory": {"available": False, "note": "Process memory unavailable."}}


def monitor_sample() -> dict:
    """Return cumulative process CPU and peak RSS (not live utilization)."""
    import resource
    usage = resource.getrusage(resource.RUSAGE_SELF)
    rss = usage.ru_maxrss
    if sys.platform != "darwin":
        rss *= 1024
    return {"cpu_user_seconds": usage.ru_utime, "cpu_system_seconds": usage.ru_stime, "peak_rss_bytes": rss}
