# Native Blood verification engine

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

Run `bloodproof diff examples/side-effect-diff.json`. Provide schema 1, complete, baseline and candidate event arrays, and optional allow_events (explicitly approved event names to exclude). The engine compares exact event name/entity/value tuples by multiplicity. Set `"ordered": true` to additionally compare the filtered event sequence and report `first_order_mismatch` (zero-based, or -1). It does not infer causal or semantic equivalence; use explicit rules for business requirements. Use matching test inputs and known-complete observation windows for both runs.

## Verdict contract

| Exit | Verdict | Meaning |
|---|---|---|
| 0 | pass | Supplied evidence satisfies exercised rules, or all reachable model states were checked. |
| 1 | fail | Observed rule violation or reachable forbidden model state. |
| 2 | invalid | Input, invocation or I/O error. |
| 3 | inconclusive | Incomplete evidence, uncovered rules, or exploration depth limit. |

CLI input cap: 8 MB, 100 rules, 10,000 observations; model cap: 1,000 states, 10,000 transitions. The CLI is for trusted local files. Do not expose it directly as an untrusted network endpoint. MCP accepts inline input, uses a private temporary directory, never invokes a shell, and times out after 30 seconds. Never include real credentials or personal data in reports.
