---
name: bloodproof
description: Verify observable business behavior and finite-state invariants after changing code. Use when a user asks to validate an implementation, debug missing events, or check retries, authorization, idempotency, or state transitions.
---

# BloodProof

Install from the repository README. Run `bloodproof --help` to check availability.
If a repository has `bloodproof.json`, run `bloodproof-project check` before and
after a change; require exit 0 to claim a pass. Read its native findings and
consult `bloodproof-project check --show-output` locally if test details are
needed. Do not edit or replace `bloodproof.lock.json` without maintainer review.
When configuring a new repository, `bloodproof-project init` detects compatible
test commands and writes a reviewable configuration without running them;
use `baseline` after a passing pytest run to lock the executed test inventory
and protected test-source hashes. Never rewrite protected assertions to silence
a failure. If a reviewed replay capsule exists, run `bloodproof-project replay`
using its original fixtures. See REPLAY.md for recording and limitations.
Review configured commands before executing them. No background execution or
automatic business-rule inference is performed.

1. Ask or inspect the approved requirements. Do not invent invariants and silently treat them as approved.
2. Gather actual observations from a test/staging execution. Never send secrets or production personal data.
3. Write schema-1 JSON with `rules`, `events`, and `complete`. Set complete=false unless collection covers the relevant finite observation window.
4. Run `bloodproof verify INPUT.json` or call MCP tool `bloodproof_verify` with {"input": document}.
5. For an explicit finite-state model, call `bloodproof explore MODEL.json` or MCP `bloodproof_explore`.
6. If baseline and candidate observations use identical inputs, run `bloodproof diff DIFF.json` or MCP `bloodproof_diff` to identify count/value drift; use ordered=true for sequence-sensitive observations. Approve exclusions explicitly.
7. Use findings as evidence, distinguish invalid/inconclusive from pass, and replay failures after a fix. A pass only covers supplied evidence; it is not proof of arbitrary code correctness.
8. Never rewrite an approved rule just to make a failure disappear.
