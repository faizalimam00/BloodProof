# BloodProof Replay

Record reviewed behavior, run the same probe on changed software, and compare
the actual observations. Replay makes subtle regressions visible even when
coarse business rules and ordinary tests still pass.

## Record once; replay after changes

From a configured project with deterministic trace producers and reviewed rules:

```sh
bloodproof-project record                     # writes bloodproof.replay.json
bloodproof-project replay                     # reruns checks, compares observations
bloodproof-project replay --output evidence.json
```

The optional positional path selects another capsule. Record runs all configured
checks twice and saves only a stable, passing baseline. It never overwrites an
existing capsule. Replay requires at least one trace check; it also executes
ordinary checks and enforces any existing pytest lock.

Add these fields to each trace check in bloodproof.json:

```json
{
  "fixtures": ["fixtures/orders.json"],
  "order_sensitive": true,
  "allow_events": ["approved_timing_marker"]
}
```

- **fixtures** (required for replay): explicit project-relative input files.
  Use an empty list only if the probe is self-contained and deterministic.
- **order_sensitive** (optional, default false): compare the observed event
  sequence as well as tuple multiplicities, after approved exclusions.
- **allow_events** (optional): explicitly reviewed event names to exclude from
  comparisons, never from independent verification rules.

The capsule contains actual complete observations, fixture SHA-256 hashes,
configuration digest, source metadata if Git is available, and a content digest.
Fixture hashes are checked before and after execution. Unstable recordings,
changed fixtures/configuration, incomplete observations, and malformed capsules
cannot silently pass. An ordered comparison returns a zero-based first mismatch
index, or -1 if sequences match. Changes also report exact tuple multiplicities.

## Test-source guard

With a passing pytest configuration, run `bloodproof-project baseline`.
Schema-2 locks retain executed test identities **and protected source hashes**.
A weakened assertion in the same test is flagged as a source modification,
even if pytest passes. This is a conservative byte-level guard, not semantic
analysis. Review legitimate changes and regenerate with `baseline --replace`.
Older schema-1 locks keep inventory-only behavior until explicitly refreshed.

## CI

Use the composite action in [PROJECT.md](PROJECT.md) with its optional
`capsule` input pointing to a reviewed replay baseline. Do not record a new
baseline automatically on every pull request: that would defeat comparison.

## Real results and boundaries

See the [Replay benchmark](benchmarks/replay/README.md) for real sqlite-utils
and HTTPX examples. The engine compares only supplied events; it does not infer
expected behavior, capture every syscall, snapshot a database, reproduce
arbitrary external state or prove semantic equivalence. The caller must arrange
a deterministic environment, pin dependencies as needed and reset test state.
A capsule digest detects accidental alteration, not malicious replacement.
Capsules contain raw observation data: never record secrets or personal data.
Review and protect approved baselines using ordinary code review.
