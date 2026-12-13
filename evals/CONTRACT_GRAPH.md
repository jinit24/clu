# Repository contract graph

For vague, unfamiliar, or large-search-space repository tasks, Clu builds a reviewable contract graph before production edits. It indexes likely repository evidence and production areas; it **does not infer or certify business intent**. Generated contracts are provisional review prompts, not accepted requirements. An authoritative source (or explicit domain-owner decision) must support acceptance.

## Use

From a checkout:

```sh
PYTHONPATH=/path/to/clu/src python -m clu.agents.contract_graph_cli build . --task 'Investigate broad payment failures'
PYTHONPATH=/path/to/clu/src python -m clu.agents.contract_graph_cli show .clu/contract-graph.json
PYTHONPATH=/path/to/clu/src python -m clu.agents.contract_graph_cli check .clu/contract-graph.json
PYTHONPATH=/path/to/clu/src python -m clu.agents.contract_graph_cli verdict .clu/contract-graph.json --id <id> --verdict holds --note 'snippet X'
PYTHONPATH=/path/to/clu/src python -m clu.agents.contract_graph_cli closure .clu/contract-graph.json
```

`build` extracts **unaccepted** contracts from user-facing **docs**, Python **docstrings**, and **comments**. The graph is a **notebook** (cite, compare, record). The **harness** decides whether a hunt may stop (coverage of production work, remaining-candidate reports)—not `closure` / verdict fill. `closure` is an optional progress report, not Harbor’s hidden tests.

The default artifact is `.clu/contract-graph.json`. Build is intentionally non-destructive: if the artifact exists, it is loaded and preserved. Review/edit it deliberately; use version control to audit contract changes. Do not regenerate over reviewed work.

The JSON is directly queryable with standard tools (`jq`, Python, SQLite import). Nodes include sources, areas, contracts; contract evidence fields link back to source IDs. Verification links should identify the check that covers the behavior, without conflating test coverage and source-of-truth.

## Suggested contract lifecycle

- `proposed`: generated or newly inferred; not a gate on behavior yet.
- `disputed`: evidence conflicts or expected behavior is unclear.
- `accepted`: evidence/decision reviewed by a maintainer or domain owner.
- `superseded`: retained for traceability but replaced by another contract.

For each meaningful contract, keep the statement atomic and observable, identify conditions/outcomes/invariants, cite exact evidence locations, include boundary examples, and link appropriate verification. Mark `confidence` (`explicit`, `inferred`, `uncertain`). Distinguish documentation, API/type/caller evidence, implementation observation, and tests. Tests verify claims; passing tests alone do not establish intended business behavior.

## Agent workflow and gate

1. Build/load graph; inspect repository guidance, docs, public APIs/types, callers, and implementation.
2. For the task-relevant areas, turn evidence into a concise contract register. Record source locators, confidence, conflicts, and open questions. Never promote generated/inferred claims to `accepted` on the agent's own authority.
3. Search for mismatches against those claims, considering side effects, errors, ordering, compatibility, and boundary conditions. Tests are one validation source, not the discovery boundary.
4. Before finishing, map each changed behavior and serious candidate to contract IDs, evidence, implementation, and property-focused verification. Note gaps and unresolved expectations.
5. Validate graph structure with `check`; review semantic/business contract changes with an owner. Structure validation is not semantic approval.

The gate is intentionally advisory for semantics: the harness can require a graph and traceability, but cannot prove a business expectation is true. A future CI policy can fail on malformed references or unreviewed changes to accepted contracts. Avoid requiring every contract to have a unit test; choose validation fit for the property (integration, static, compatibility, or human review).
