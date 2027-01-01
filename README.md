# BloodProof

**Independent evidence for AI-assisted software changes.**

BloodProof is an experimental, local-first verification CLI written in [Blood](https://blood-lang.org/). It catches violations of explicitly declared business rules in observed event traces and returns short counterexamples in finite-state models. It is designed for developers and coding agents, not as an LLM wrapper.

> v0.1.0 development MVP. Blood is pre-alpha; the pinned compiler is 0.0.30. Do not use this as the sole production safety gate. No performance or adoption claims have been validated.

## Quick start

With Git and supported Clang already installed, bootstrap in one line:

```sh
git clone https://github.com/faizalimam00/BloodProof.git && cd BloodProof && sh scripts/bootstrap.sh
```

Bootstrap downloads the pinned upstream Blood installer only if needed, builds the verifier and prints MCP configuration. It does not modify the AI client's settings. Inspect scripts first if you prefer manual installation below.

Requirements: macOS Apple Silicon or Linux x86-64/arm64 supported by Blood, Clang 16+ (18+ on Linux arm64), Git, and Python 3 only if using MCP.

```sh
git clone https://github.com/faizalimam00/BloodProof.git
cd BloodProof
# Official upstream installer; inspect before executing.
curl -fsSL https://blood-lang.org/install.sh -o /tmp/blood-install.sh
sh /tmp/blood-install.sh --version 0.0.30
export PATH="$HOME/.blood/bin:$HOME/.local/bin:$PATH"
sh scripts/install.sh
bloodproof verify examples/valid-charge.json
bloodproof verify examples/duplicate-charge.json  # exits 1 intentionally
bloodproof explore examples/payment-model.json    # exits 1 intentionally
bloodproof diff examples/side-effect-diff.json    # exits 1 intentionally
```

No account, tokens, cloud service, Docker or Kubernetes required. Once Blood is installed, verification runs locally. GitHub Actions builds a Linux binary artifact for successful runs; native binaries for other operating systems are not yet published.

## One-command repository integration

After installation, enter your application repository and run:

```sh
bloodproof-project init
bloodproof-project check
bloodproof-project baseline  # optional, passing pytest suite only
```

The companion creates a reviewable config, runs the existing tests with
native Blood verification, emits machine-readable results, and can detect
missing/skipped baseline test identities. It also supports custom commands
and approved business-rule trace producers. The core verifier remains Blood;
the companion is a thin Python orchestration layer.

[Full integration guide](PROJECT.md) · [GitHub Action](action.yml) ·
[Real HTTPX integration results](benchmarks/project/README.md)

## Plug into an AI agent

**Universal prompt** (for any coding assistant with a shell):

> Clone https://github.com/faizalimam00/BloodProof and follow its README. Read skills/bloodproof/SKILL.md. Use BloodProof on my approved business requirements and real test observations, report its JSON verdict, and reproduce failures before claiming the fix works.

For an MCP-capable host, add the following stdio server using absolute paths on your machine. Client configuration formats vary; use the host's documented MCP settings.

```json
{
  "mcpServers": {
    "bloodproof": {
      "command": "python3",
      "args": [
        "/absolute/path/to/BloodProof/integrations/mcp_server.py",
        "--binary",
        "/absolute/path/to/.local/bin/bloodproof"
      ]
    }
  }
}
```

Generate this config automatically with `python3 scripts/agent_config.py` (after installation). The three tools are `bloodproof_verify`, `bloodproof_explore`, and `bloodproof_diff` with an inline `{"input": {...}}` argument. Copy the skill folder to your host's supported skills location if desired. MCP is a thin transport; the verifier itself is Blood. Hosted chat-only assistants need a connected execution environment or an MCP host to actually run the tool.

## Observed behavior

Input example:

```json
{
  "schema": 1,
  "complete": true,
  "rules": [
    {"id": "one-charge", "kind": "at_most", "event": "charged", "limit": 1},
    {"id": "authorized", "kind": "requires_prior", "event": "charged", "other": "authorized"}
  ],
  "events": [
    {"name": "authorized", "entity": "order-1"},
    {"name": "charged", "entity": "order-1"},
    {"name": "charged", "entity": "order-1"}
  ]
}
```

Each rule applies separately to each entity. Event array order is observed order, not wall-clock time. The CLI reports JSON containing verdict, rule count, observation count, uncovered rules, and findings with zero-based event indexes.

| Rule | Meaning |
|---|---|
| at_most | Count the named event per entity; limit is a nonnegative integer. |
| requires_prior | Each named event needs an earlier matching other event on that entity. |
| requires_after | Each named event needs a later matching other event on that entity. |
| forbid | The named event must never occur. |
| value_min | Event value must be >= limit. |
| value_max | Event value must be <= limit. |

Event value defaults to 0; emit an explicit numeric value for value rules. A partial trace cannot establish an absence; set complete=true only for the relevant closed observation window. Unexercised rules produce an inconclusive result rather than a vacuous pass, except an absent forbidden event in an explicitly complete, nonempty observation window. Positive observed violations such as duplicate charges can fail on partial traces. The tool does not automatically collect traces. Use the small explicit recorders in `integrations/python/bloodproof_trace.py` or `integrations/typescript/bloodproof_trace.ts` to emit observations during tests.

## Finite-state exploration

```sh
bloodproof explore examples/payment-model.json
```

Supply schema, initial state, distinct named states, directed transitions (from/action/to), forbidden states and optional max_depth (default 32). Breadth-first exploration returns a shortest path to a forbidden state. A depth-limited result is inconclusive unless a violation is found. A pass applies only to the provided finite graph, not source code or unstated transitions.

## Behavioral diff

Run `bloodproof diff examples/side-effect-diff.json`. Provide schema 1, complete, baseline and candidate event arrays, and optional allow_events (explicitly approved event names to exclude). The engine compares exact event name/entity/value tuples by multiplicity. It does not compare causal order or infer semantic equivalence; use the ordering rules in verify mode for sequence requirements. Use matching test inputs and known-complete observation windows for both runs.

## Verdict contract

| Exit | Verdict | Meaning |
|---|---|---|
| 0 | pass | Supplied evidence satisfies exercised rules, or all reachable model states were checked. |
| 1 | fail | Observed rule violation or reachable forbidden model state. |
| 2 | invalid | Input, invocation or I/O error. |
| 3 | inconclusive | Incomplete evidence, uncovered rules, or exploration depth limit. |

CLI input cap: 8 MB, 100 rules, 10,000 observations; model cap: 1,000 states, 10,000 transitions. The CLI is for trusted local files. Do not expose it directly as an untrusted network endpoint. MCP accepts inline input, uses a private temporary directory, never invokes a shell, and times out after 30 seconds. Never include real credentials or personal data in reports.

## Development and phases

```sh
blood check
blood lint
blood test --engine vm
blood test                 # native, requires Clang
blood build --release -o bloodproof
python3 -m unittest discover -s tests -v
```

- Phase 1: native-language rule verification, explicit input contracts, reproducible examples and tests.
- Phase 2: finite graph exploration and shortest counterexamples.
- Phase 3: local MCP transport, agent skill, installer and CI.
- Phase 4: explicit Python/TypeScript recorders, observed event multiset diff, generated MCP configuration, and native end-to-end adapter tests. Automated recording/replay capsules and broader differential execution remain planned.
- Phase 5 screening: reproducible executed toy-workflow benchmark (`python3 benchmarks/screen.py` after building). Followed by Phase 6 historical regression validation on real upstream releases.

The current BFS is implemented in Blood and is bounded to explicit state graphs. It does not claim to formally verify arbitrary programs or automatically model external systems.

## Screening benchmark

Run `python3 benchmarks/screen.py --binary ./bloodproof`. It executes five small instrumented example workflows, ten values per workflow, with both a deliberately broken and corrected implementation. It measures 100 independent CLI invocations with generated input documents. This is an initial screening suite, not a benchmark of independent real-world defects, competing tools, or developer adoption. On a local Linux x86-64 run, the suite detected 50/50 deliberately seeded failures and passed 50/50 corrected cases (median subprocess plus verification time approximately 1.03 ms). Timing is environment-specific.

## Real open-source application benchmark

Phase 6 validates 11 documented regressions in unmodified released versions of
**sqlite-utils, Ruff and Black**. All 11 older-release defects were flagged,
and all 17 fixed-release or smoke checks passed. All 28 verdicts matched
ordinary direct assertions; this is not a claim of superiority or new bug
discovery. The probes are project-specific, and external developer validation
remains pending.

```sh
python3 benchmarks/oss/run.py --binary ./bloodproof \
  --cache /tmp/bloodproof-oss-packages --install
```

See [the reproducible benchmark, issue links and limitations](benchmarks/oss/README.md)
and [the recorded verification evidence](benchmarks/oss/evidence.json).
The benchmark downloads pinned historical releases into an isolated cache;
it requires no AI subscription or service accounts.

## Live application validation and discovery

- [Live test harness](benchmarks/live/README.md): PostgreSQL, MongoDB,
  SQLAlchemy, Pydantic, Starlette and HTTPX. Verified 14 contracts on 1,000
  generated transactions and again on 10,000 actual public UCI retail invoice
  lines (28/28 checks). Real local database processes, no mocks.
- [HTTPX discovery experiment](benchmarks/discovery/README.md): a property
  sweep found an empty-sequence mapping inconsistency in HTTPX 0.29.0 and an
  unmodified upstream revision. One candidate bug, 26/57 failing input
  variants, 57/57 passing with the local repair. All 831 existing model tests
  and five new regression tests passed after the patch. Novelty and upstream
  acceptance remain unverified. No claims of superiority or automatic repair.

## License

MIT.
