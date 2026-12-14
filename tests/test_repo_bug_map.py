import tempfile
import unittest
from pathlib import Path

from clu.tools.repo_bug_map import RepoBugMapTool
from clu.agents.repo_bug_map_web import render_repo_bug_map
from clu.run.factory import build_agent


class RepoBugMapToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "tests").mkdir()
        (self.root / "src" / "api.py").write_text(
            '"""Resolve paths and honor public contract."""\n'
            'import os\ndef load(path): return os.environ.get(path)\n'
        )
        (self.root / "tests" / "test_api.py").write_text("def test_load(): pass\n")
        (self.root / "README.md").write_text("API docs\n")
        (self.root / "pyproject.toml").write_text("[project]\n")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "vendor.ts").write_text("class Foo {}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_tool_maps_sources_boundaries_and_validation_without_claiming_bugs(self):
        result = RepoBugMapTool(cwd=self.root).call({})["repository_bug_map"]
        inventory = result["inventory"]
        self.assertEqual(inventory["source_files"], 1)
        self.assertEqual(inventory["test_files"], 1)
        self.assertIn("README.md", inventory["documentation_files"])
        self.assertEqual(inventory["candidate_system_boundaries"], ["src/api.py"])
        self.assertIn("L1", result["comparison_surfaces"])
        self.assertTrue(all("candidate_evidence" in family for family in result["bug_families"]))
        self.assertIn("not establish", result["bug_families"][0]["inference_note"])
        self.assertIn("do not infer", result["limitations"])

    def test_relative_root_and_invalid_root(self):
        tool = RepoBugMapTool(cwd=self.root.parent)
        self.assertEqual(tool.call({"root": "repo"})["repository_bug_map"]["root"], str(self.root.resolve()))
        self.assertIn("error", tool.call({"root": "missing"}))

    def test_schema_is_read_only_oriented_and_root_optional(self):
        schema = RepoBugMapTool(cwd=self.root).schema
        self.assertEqual(schema["name"], "repo_bug_map")
        self.assertFalse(schema["parameters"]["additionalProperties"])
        self.assertIn("root", schema["parameters"]["properties"])

    def test_html_view_renders_families_and_escapes_repo_content(self):
        report = RepoBugMapTool(cwd=self.root).call({})["repository_bug_map"]
        report["root"] = "<repo>"
        page = render_repo_bug_map(report)
        self.assertIn("&lt;repo&gt;", page)
        self.assertIn("L1 / L2 / L3 comparison surfaces", page)
        self.assertIn("Logic, boundary &amp; input handling", page)
        self.assertEqual(page.count("<details class=\"family\">"), 9)

    def test_agent_factory_exposes_map_for_research_reuse(self):
        agent = build_agent(
            model_provider="demo",
            model="demo",
            cwd=str(self.root),
            max_cost=1,
            max_loops=1,
            schedule_root=None,
            enable_subagents=False,
            enable_web=False,
        )
        self.assertIn("repo_bug_map", agent.tool_registry.names())
        self.assertIn("repo_bug_map", {schema["name"] for schema in agent.tool_schemas()})


if __name__ == "__main__":
    unittest.main()
