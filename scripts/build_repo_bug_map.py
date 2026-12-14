"""Regenerate docs/repo-bug-map.html for the current checkout."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clu.agents.repo_bug_map_web import render_repo_bug_map
from clu.tools.repo_bug_map import RepoBugMapTool


if __name__ == "__main__":
    result = RepoBugMapTool(cwd=ROOT).call({})
    if "error" in result:
        raise SystemExit(result["error"])
    output = ROOT / "docs" / "repo-bug-map.html"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_repo_bug_map(result["repository_bug_map"]), encoding="utf-8")
    print(f"Wrote {output}")
