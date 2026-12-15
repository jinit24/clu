# Contract graphs (optional tooling)

The former contract-graph workflow is not required for repository bug hunts. It
added an extraction/CLI/notebook layer without reliably helping agents establish
what users expect or compare it with runtime behavior. Do not build, fill, validate,
or close a graph as a prerequisite or completion signal.

Keep the useful practice lightweight and in the working analysis:

- Capture a few high-value expected-versus-observed comparisons, with source,
  evidence strength, confidence, and outcome. Expand only when the register helps
  organize investigation; it is not a quota or stop condition.
- Treat public user-facing documentation as strong expected behavior; public
  docstrings and types as strong; nearby comments as medium; names/signatures as
  weak; and caller assumptions as inferred and uncertain. Existing tests are
  regression evidence, not evidence that all expected behavior has been captured.
- Docs can be incomplete or stale. Record conflicts and probe uncertain expectations
  rather than enforcing a questionable statement blindly. A bug is a clear mismatch
  between an expected behavior and observed behavior, not merely a surprise.
- Compare at three surfaces as useful search lenses, not extra gates: inside a unit;
  between interacting units; and across process/platform/filesystem/stream boundaries.
  Match evidence to the surface: small probes, caller-to-callee scenarios, or
  boundary/environment fixtures.
- Search beyond written claims by mutating public inputs and environmental conditions
  (for example empty/None, repeated use, relative paths, streams, and platforms).
  Treat unexpected behavior as a candidate; state and label inferred expectations
  uncertain before calling it a bug.

No graph, register size, probe count, test count, or verdict count establishes that a
broad hunt is complete. Report what was examined, what was verified, and any remaining
candidates or blocked areas.

## Reusable repository bug map

Clu also exposes the built-in `repo_bug_map` tool for bug research. It performs a
bounded, read-only static inventory and returns likely source/test/docs areas,
possible system boundaries, bug-family navigation cues, evidence-strength
guidance, L1/L2/L3 comparison surfaces, and validation ideas. It is a navigation
aid, not a contract oracle: cue matches are not findings, inferred expectations
must be probed, and it neither executes tests nor establishes completeness.
Reuse its report during the investigation, then verify each candidate against
repository contracts and observed behavior; choose only the surfaces relevant
to each claim.
