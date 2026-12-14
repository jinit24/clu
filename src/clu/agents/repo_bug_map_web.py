"""Render an evidence-aware repository bug map as a self-contained HTML page."""
from __future__ import annotations

import html
from pathlib import Path


def render_repo_bug_map(report: dict) -> str:
    """Return responsive HTML for the JSON-like report returned by RepoBugMapTool."""
    esc = html.escape
    inventory = report.get("inventory", {})
    families = report.get("bug_families", [])
    surfaces = report.get("comparison_surfaces", {})
    guidance = report.get("evidence_guidance", {})
    scan = inventory.get("scan_limits", {})
    root_value = str(report.get("root", "Repository"))
    root = esc(root_value)
    title = esc(Path(root_value).name or "Repository")

    metrics = [
        ("Source files", inventory.get("source_files", 0)),
        ("Test files", inventory.get("test_files", 0)),
        ("Docs", len(inventory.get("documentation_files", []))),
        ("Scanned", scan.get("files_seen", 0)),
    ]
    metric_html = "".join(
        f'<article class="metric"><strong>{esc(str(value))}</strong><span>{esc(label)}</span></article>'
        for label, value in metrics
    )

    def list_items(items, empty):
        if not items:
            return f'<li class="muted">{esc(empty)}</li>'
        return "".join(f'<li><code>{esc(str(item))}</code></li>' for item in items)

    family_html = []
    for family in families:
        hits = family.get("candidate_evidence", [])
        if hits:
            leads = "".join(
                f'<li><code>{esc(str(hit.get("path", "")))}</code> '
                f'<span class="muted">cues: {esc(", ".join(hit.get("cues", [])))}</span></li>'
                for hit in hits
            )
        else:
            leads = '<li class="muted">No source cue surfaced. That does not mean this bug family is absent.</li>'
        pills = "".join(
            f'<span class="pill">{esc(str(layer))}</span>'
            for layer in family.get("relevant_surfaces", [])
        )
        family_html.append(
            f'<details class="family"><summary><span>{esc(str(family.get("type", "Bug family")))}</span>'
            f'<span>{pills}</span></summary><div class="family-body">'
            f'<h4>Where to inspect</h4><ul>{leads}</ul>'
            f'<h4>Validation idea</h4><p>{esc(str(family.get("validation_idea", "")))}</p>'
            f'<p class="caution">{esc(str(family.get("inference_note", "Cues are navigation hints, not findings.")))}</p>'
            '</div></details>'
        )

    docs = inventory.get("documentation_files", [])
    workflow = "".join(f'<li>{esc(str(step))}</li>' for step in report.get("workflow", []))
    surface_cards = "".join(
        f'<article class="surface"><strong>{esc(name)}</strong><p>{esc(str(surfaces.get(name, "")))}</p></article>'
        for name in ("L1", "L2", "L3")
    )
    scope = esc(str(inventory.get("scan_scope", "Bounded static scan.")))
    limitations = esc(str(report.get("limitations", "")))
    css = """
:root{color-scheme:light;--ink:#172334;--muted:#5a6879;--line:#d9e1eb;--panel:#fff;--bg:#f3f6fa;--blue:#2457a7;--amber:#fff2d1}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
header{background:linear-gradient(120deg,#142b49,#2457a7);color:#fff;padding:2.3rem max(1rem,calc((100vw - 1100px)/2)) 1.8rem}header h1{font-size:2rem;margin:0}header p{margin:.4rem 0;color:#e3ecf8}main{max-width:1100px;margin:1.4rem auto;padding:0 1rem 3rem}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:.8rem;margin:1rem 0 1.4rem}.metric,.panel,.family{background:var(--panel);border:1px solid var(--line);border-radius:12px}.metric{padding:.9rem 1rem}.metric strong{display:block;font-size:1.7rem}.metric span,.muted{color:var(--muted)}.panel{padding:1rem 1.2rem;margin:1rem 0}.panel h2,h2{margin:.1rem 0 .7rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:.6rem 1.4rem}.grid h3{font-size:1rem;margin:.6rem 0 .2rem}ul,ol{padding-left:1.3rem}code{background:#edf2f8;padding:.12rem .34rem;border-radius:4px;overflow-wrap:anywhere}.warning,.caution{background:var(--amber);border:1px solid #f0d58f;border-radius:9px;padding:.8rem 1rem}.family{margin:.6rem 0;overflow:hidden}.family summary{display:flex;justify-content:space-between;gap:1rem;align-items:center;padding:.8rem 1rem;cursor:pointer;font-weight:650}.family summary:hover{background:#f8fafd}.family-body{border-top:1px solid var(--line);padding:.1rem 1rem 1rem}.family-body h4{margin:.8rem 0 .2rem}.family-body p{margin:.25rem 0}.pill{display:inline-block;background:#e6eefc;color:#204c8b;padding:.12rem .5rem;border-radius:99px;font-size:.8rem;margin-left:.2rem}.surfaces{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:.7rem}.surface{background:#f7f9fc;border-left:4px solid var(--blue);padding:.7rem .9rem;border-radius:6px}.surface p{margin:.3rem 0}.note{color:var(--muted);font-size:.9rem}footer{color:var(--muted);font-size:.9rem;margin-top:1.5rem;overflow-wrap:anywhere}
"""
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} repository bug map</title><style>{css}</style></head>
<body><header><h1>{title} | Repository bug map</h1>
<p>Evidence-first navigation for finding behavioral mismatches—not a list of asserted bugs.</p>
<p><code>{root}</code></p></header><main>
<section class="metrics">{metric_html}</section>
<div class="warning"><strong>How to read this:</strong> Keyword matches are leads only. A bug requires supported expected behavior that conflicts with observed behavior. This is a bounded static scan; it does not run tests or prove completeness.</div>
<section class="panel"><h2>Repository at a glance</h2><p>{scope}</p><div class="grid">
<div><h3>Source areas</h3><ul>{list_items(inventory.get("likely_source_areas", []), "No source areas surfaced.")}</ul></div>
<div><h3>Test locations</h3><ul>{list_items(inventory.get("test_locations", []), "No test locations surfaced.")}</ul></div>
<div><h3>Docs found</h3><ul>{list_items(docs, "No docs surfaced by this inventory.")}</ul></div>
<div><h3>Possible system boundaries</h3><ul>{list_items(inventory.get("candidate_system_boundaries", []), "No boundary candidates surfaced.")}</ul></div>
</div></section>
<h2>Bug families and validation starts</h2><p class="note">Expand a family to see keyword leads and suggested validation. A missing cue is not evidence the bug family is absent.</p>
{''.join(family_html)}
<section class="panel"><h2>L1 / L2 / L3 comparison surfaces</h2><div class="surfaces">{surface_cards}</div><p><strong>These are comparison lenses, not mandatory gates.</strong> Choose the surfaces relevant to the claim.</p></section>
<section class="panel"><h2>Evidence strength</h2><ul>
<li><strong>Strong:</strong> {esc(str(guidance.get('strong', 'Public docs and API contracts.')))}</li>
<li><strong>Medium:</strong> {esc(str(guidance.get('medium', 'Nearby comments.')))}</li>
<li><strong>Weak:</strong> {esc(str(guidance.get('weak', 'Names and inferred assumptions; probe them.')))}</li>
<li><strong>Tests:</strong> {esc(str(guidance.get('tests', 'Regression evidence, not completeness proof.')))}</li>
</ul></section><section class="panel"><h2>Investigation loop</h2><ol>{workflow}</ol></section>
<footer>Static scan: {esc(str(scan.get('files_seen', 0)))} candidate files; {esc(str(scan.get('text_bytes_read', 0)))} bytes read.<br>{limitations}</footer>
</main></body></html>'''
