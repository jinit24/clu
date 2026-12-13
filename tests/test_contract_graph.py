import json
import tempfile
import unittest
from pathlib import Path

from clu.agents.contract_graph import (
    add_contract_proposals,
    build_contract_graph,
    discover_contract_proposals,
    graph_summary,
    hunt_closure_problems,
    hunt_is_closed,
    hunt_open_ids,
    load_contract_graph,
    set_contract_verdict,
    validate_contract_graph,
)
from clu.agents.contract_graph_cli import main


class ContractGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        (self.root / "src" / "payments").mkdir(parents=True)
        (self.root / "tests").mkdir()
        (self.root / "README.md").write_text("Payments are idempotent.\n")
        (self.root / "AGENTS.md").write_text("Repository guidance.\n")
        (self.root / "pyproject.toml").write_text("[project]\nname='example'\n")
        (self.root / "src" / "payments" / "api.py").write_text("def charge(): pass\n")
        (self.root / "tests" / "test_api.py").write_text("def test_charge(): pass\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_indexes_sources_and_areas_without_claiming_authority(self):
        report = build_contract_graph(self.root, task="Review payment behavior")
        self.assertTrue(report.created)
        graph = load_contract_graph(report.path)
        self.assertEqual(graph["repository"]["task"], "Review payment behavior")
        self.assertEqual([a["id"] for a in graph["areas"]], ["src/payments"])
        placeholders = [c for c in graph["contracts"] if c["id"].startswith("repo.area.")]
        self.assertEqual(len(placeholders), 1)
        claim = placeholders[0]
        self.assertEqual(claim["status"], "proposed")
        self.assertEqual(claim["confidence"], "uncertain")
        self.assertEqual(claim["verdict"], "open")
        self.assertIn("source:AGENTS.md", claim["evidence"])
        self.assertNotIn("tests/test_api.py", claim["scope"])
        self.assertGreaterEqual(graph["repository"]["discovery"]["proposal_count"], 1)
        self.assertIn("not a complete", graph["repository"]["warning"])
        self.assertEqual(validate_contract_graph(graph), [])

    def test_existing_graph_is_preserved(self):
        first = build_contract_graph(self.root)
        original = first.path.read_text()
        (self.root / "src" / "payments" / "new.py").write_text("x=1")
        second = build_contract_graph(self.root)
        self.assertFalse(second.created)
        self.assertEqual(second.path.read_text(), original)

    def test_validation_catches_unknown_evidence_and_duplicate_ids(self):
        graph = build_contract_graph(self.root).graph
        graph["contracts"][0]["evidence"] = ["missing"]
        graph["areas"].append(dict(graph["areas"][0]))
        with self.assertRaises(ValueError) as raised:
            validate_contract_graph(graph)
        self.assertIn("duplicate id", str(raised.exception))
        self.assertIn("invalid evidence reference", str(raised.exception))

    def test_discovery_uses_docs_docstrings_and_comments(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "usage.rst").write_text(
            "Usage\n=====\n\nPath conversion resolves symbolic links when resolve_path is enabled.\n"
        )
        (self.root / "src" / "payments" / "api.py").write_text(
            'def charge(amount):\n'
            '    """Charge the customer exactly once for the given amount."""\n'
            '    # Env presence should apply flag_value, not the raw environment string.\n'
            '    return amount\n'
        )
        report = discover_contract_proposals(self.root)
        kinds = {p["kind"] for p in report["proposals"]}
        self.assertTrue({"documentation", "docstring", "comment"} <= kinds)
        statements = " ".join(p["statement"] for p in report["proposals"])
        self.assertIn("symbolic links", statements)
        self.assertIn("exactly once", statements)
        self.assertIn("flag_value", statements)

    def test_discovery_proposes_cited_contracts_and_never_accepts_them(self):
        (self.root / "README.md").write_text("A repeated charge request must not create another payment.\n")
        report = discover_contract_proposals(self.root, task="Payment replay")
        self.assertGreaterEqual(len(report["proposals"]), 1)
        proposal = report["proposals"][0]
        self.assertEqual(proposal["status"], "proposed")
        self.assertEqual(proposal["confidence"], "inferred")
        self.assertEqual(proposal["evidence"][0]["path"], "README.md")
        self.assertGreater(proposal["evidence"][0]["line"], 0)
        graph = build_contract_graph(self.root).graph
        updated = add_contract_proposals(graph, report["proposals"])
        self.assertTrue(any(c["id"] == proposal["id"] for c in updated["contracts"]))
        self.assertTrue(all(c["status"] != "accepted" for c in updated["contracts"]))
        self.assertEqual(add_contract_proposals(updated, report["proposals"]), updated)

    def test_discovery_rejects_acceptance_escalation(self):
        graph = build_contract_graph(self.root).graph
        with self.assertRaisesRegex(ValueError, "only proposed"):
            add_contract_proposals(graph, [{"id": "x", "status": "accepted", "confidence": "explicit"}])

    def test_cli_build_check_show(self):
        self.assertEqual(main(["build", str(self.root)]), 0)
        graph_path = self.root / ".clu" / "contract-graph.json"
        self.assertEqual(main(["check", str(graph_path)]), 0)
        self.assertIn("1 areas", graph_summary(json.loads(graph_path.read_text())))
        self.assertEqual(main(["show", str(graph_path)]), 0)

    def test_hunt_closes_only_after_every_cited_contract_has_a_verdict(self):
        (self.root / "README.md").write_text(
            "A repeated charge request must not create another payment.\n"
            "Refunds must never exceed the captured amount.\n"
            "Charge endpoints shall return an error when the idempotency key is reused with a different body.\n"
        )
        graph = build_contract_graph(self.root).graph
        cited = [c for c in graph["contracts"] if not c["id"].startswith("repo.area.")]
        self.assertGreaterEqual(len(cited), 3)
        self.assertFalse(hunt_is_closed(graph))
        self.assertEqual(main(["closure", str(self.root / ".clu" / "contract-graph.json")]), 1)
        updated = graph
        for contract in cited:
            updated = set_contract_verdict(updated, contract["id"], "holds", note="checked against docs")
        self.assertFalse(hunt_open_ids(updated))
        self.assertTrue(hunt_is_closed(updated))

    def test_mass_blocked_is_not_closed(self):
        (self.root / "README.md").write_text(
            "A repeated charge request must not create another payment.\n"
            "Refunds must never exceed the captured amount.\n"
            "Charge endpoints shall return an error when the idempotency key is reused with a different body.\n"
        )
        graph = build_contract_graph(self.root).graph
        cited = [c for c in graph["contracts"] if not c["id"].startswith("repo.area.")]
        updated = graph
        for contract in cited:
            with self.assertRaisesRegex(ValueError, "specific note"):
                set_contract_verdict(
                    updated,
                    contract["id"],
                    "blocked",
                    note="Repository-wide hunt could not verify this contract within the bounded inspection.",
                )
            contract["verdict"] = "blocked"
            contract["verdict_note"] = "Repository-wide hunt could not verify this contract within the bounded inspection."
        self.assertIn("no_checked_verdicts", hunt_closure_problems(updated))
        self.assertFalse(hunt_is_closed(updated))


if __name__ == "__main__":
    unittest.main()
