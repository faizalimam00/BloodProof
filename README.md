<p align="center">
  <img src="docs/brand/bloodproof-banner.svg" alt="BloodProof — Verify behavior. Replay the evidence." width="100%">
</p>

<p align="center">
  <a href="https://github.com/faizalimam00/BloodProof/actions/workflows/ci.yml"><img src="https://github.com/faizalimam00/BloodProof/actions/workflows/ci.yml/badge.svg" alt="BloodProof CI"></a>
  <a href="https://blood-lang.org/"><img src="https://img.shields.io/badge/Blood-0.0.30-E5304B?style=flat-square" alt="Blood 0.0.30"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-AD1535?style=flat-square" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/runtime-local--first-240D16?style=flat-square" alt="Local-first">
</p>

<p align="center">
  <a href="#quick-start">Install</a> ·
  <a href="#replay">Replay</a> ·
  <a href="#connect-your-ai">AI integration</a> ·
  <a href="#real-world-evidence">Evidence</a> ·
  <a href="PROJECT.md">Docs</a>
</p>

---

## Passing tests don't always mean correct behavior.

An AI agent can make every test green and still change an observable outcome.
BloodProof gives developers and agents an independent, repeatable evidence
gate: **verify business rules, compare real behavior, and detect regressions
without asking an LLM to grade its own work.**

The verifier is written in [Blood](https://blood-lang.org/). The local Python
companion orchestrates approved tests; the native engine issues the verdict.
No AI API key, account, Docker, Kubernetes or paid service is required.

> Experimental development MVP. Blood is pre-alpha, pinned to compiler 0.0.30.
> Use alongside normal testing and review, not as a sole correctness guarantee.

| Capability | What it does |
|---|---|
| **Verify** | Check explicit event counts, values, and ordering rules. |
| **Explore** | Find shortest counterexamples in an explicit finite-state graph. |
| **Diff** | Compare event multiplicities and optional sequence order. |
| **Replay** | Record stable behavior on approved fixtures; detect later drift. |
| **Baseline guard** | Flag removed/skipped pytest tests and changed protected test sources. |
| **Agent integration** | Expose native verification via CLI, MCP, agent skills and CI. |

## Quick start

Install on supported macOS Apple Silicon or Linux x86-64/arm64 with Git,
Clang 16+ (18+ on Linux arm64), and Python 3 for the project companion:

```sh
git clone https://github.com/faizalimam00/BloodProof.git
cd BloodProof
sh scripts/bootstrap.sh
export PATH="$HOME/.blood/bin:$HOME/.local/bin:$PATH"
```

Bootstrap builds the pinned native compiler target and prints MCP configuration.
Inspect the script first; it downloads the official Blood installer if needed.
It does not configure AI clients automatically.

**Bring it to an existing repository:**

```sh
cd /path/to/your/app
bloodproof-project init
bloodproof-project check
bloodproof-project baseline   # optional, after passing pytest checks
```

`init` detects pytest or npm scripts and creates a reviewable config. No tests
are executed on initialization; application dependencies must already be
installed. Native trace checks require explicitly instrumented tests or probes.

[Repository configuration and CI](PROJECT.md) · [Native engine manual](docs/ENGINE.md)

## Replay

**Same reviewed inputs. New execution. Independent verdict.**

From the BloodProof checkout, try the included real SQLite retry example:

```sh
bloodproof-project --project examples/project record /tmp/bp-example.replay.json
bloodproof-project --project examples/project replay /tmp/bp-example.replay.json
```

For your own repository, add reviewed trace checks and fixture paths to
`bloodproof.json`, then:

```sh
bloodproof-project record
# Change the implementation, leaving approved fixtures and expectations intact.
bloodproof-project replay --output replay-report.json
```

Recording runs the same checks twice and rejects unstable evidence. The capsule
includes configuration and fixture hashes and actual observations, not AI-made
predictions. Replay executes the real probe again and uses the native engine to
compare its output. It can fail even when ordinary checks stay green.

Additionally, pytest baseline locks protect both executed test identities and
the content of protected test files. Changing an assertion without renaming
the test no longer evades the source guard. Legitimate source edits require
maintainer review and an explicit baseline refresh.

[Replay reference](REPLAY.md) · [Reproducible real-library experiment](benchmarks/replay/README.md)

## Connect your AI

For any coding agent with shell access, use this prompt:

> Install BloodProof from https://github.com/faizalimam00/BloodProof.
> Read skills/bloodproof/SKILL.md and my reviewed project configuration.
> Run checks and any existing Replay capsule before and after changes.
> Report actual verdicts and fix implementation failures without weakening
> the requirements, deleting tests or regenerating reviewed evidence.

For MCP hosts, generate a local configuration from the installed repository:

```sh
python3 scripts/agent_config.py
```

Available MCP tools: `bloodproof_verify`, `bloodproof_explore` and
`bloodproof_diff`. All accept a JSON document as an inline `input` argument.
MCP does not expose arbitrary command execution; the project companion is a
separate, explicitly invoked CLI for reviewed commands.

Copy [the agent skill](skills/bloodproof/SKILL.md) to a supported skill directory.
Hosted chat-only assistants need a connected runtime or MCP host.

## Real world evidence

These are locally executed experiments, not adoption statistics or claims of
superiority to conventional tests.

| Experiment | Measured result |
|---|---|
| [Historical OSS regressions](benchmarks/oss/README.md) — sqlite-utils, Ruff, Black | 11/11 affected releases flagged; 17/17 fixed-release and smoke checks passed |
| [Live application validation](benchmarks/live/README.md) — PostgreSQL, MongoDB, SQLAlchemy, Pydantic, Starlette, HTTPX | 28/28 contract checks across 1,000 generated transactions and 10,000 public retail invoice lines |
| [HTTPX bug candidate](benchmarks/discovery/README.md) | 26/57 input variants initially failed; 57/57 passed after a local patch; 831 existing model tests and 5 new tests passed |
| [HTTPX project integration](benchmarks/project/README.md) | Missing-test experiment flagged despite pytest returning success |
| [Real-application replay](benchmarks/replay/README.md) — sqlite-utils, HTTPX | Both stable replays passed; both affected runs passed coarse checks but failed replay (8 and 60 changed event tuples) |
| [Paired agent repair pilot](benchmarks/agents/README.md) — Click, Packaging | Six agents; 0 new regressions in either arm; control 10/10 target cases vs BloodProof 9/10 |
| [Screening benchmark](benchmarks/screen.py) | 50/50 seeded failures detected; 50/50 corrected examples passed |

The HTTPX candidate was independently reproduced. Novelty and upstream
maintainer acceptance remain unverified; it is not an accepted upstream fix.
Changed event tuples and failing variants are not independent bug counts.

## Upstream contributions

BloodProof has been used as an additional, reproducible behavioral verifier
for these AI-assisted contributions to external open-source projects. They do
not add BloodProof as a dependency. Open PRs are not maintainer endorsements.

| Upstream pull request | Reproducible evidence | Status on 2027-01-02 |
|---|---|---|
| [Trawl #14](https://github.com/Tuhin-SnapD/trawl/pull/14) — command-output truncation metadata | [42 checks; 24 failing before, 0 after](benchmarks/upstream/trawl/README.md) | **Merged** on 2027-01-02 ([upstream commit](https://github.com/Tuhin-SnapD/trawl/commit/899b1c8deb13fccb30f2d6a7dd6ee4406f9cf0ba)); automated review reported no actionable findings |
| [PyPika #3652](https://github.com/kayak/pypika/pull/3652) — SQLite compound pagination | [24 real SQLite query comparisons; 12 failing before, 0 after](benchmarks/upstream/pypika-compound-pagination/README.md) | Open; awaiting review |

The Trawl issue was already reported. The PyPika defect was independently
reproduced and no matching issue or patch for its exact scope was found in
our search; upstream confirmation is pending.

### Reproduce the upstream fixes

With BloodProof built and Python 3.12+, run the two upstream probes against
their pinned commits and the bundled patches. The runner uses temporary
directories and does not modify existing checkouts.

```bash
# Fetch the pinned public commits and rerun both real probes
python3 benchmarks/upstream/replay.py --fetch

# Offline: use local Git clones under ../upstream
python3 benchmarks/upstream/replay.py --checkout-root ../upstream

# Verify only the saved inputs and native verdicts (not a fresh upstream run)
python3 benchmarks/upstream/replay.py --recorded-only
```

A successful live replay reproduces **66 checks, 36 failures before the fixes,
and zero failures after**. The runner compares the fresh rule/event data and
native verdicts with the published records, and exits nonzero on any mismatch.
See [replay details](benchmarks/upstream/README.md).

## Verdicts, not promises

| Exit | Verdict | Meaning |
|---:|---|---|
| 0 | PASS | Supplied evidence satisfies exercised rules or matches the baseline. |
| 1 | FAIL | Observed violation, drift, or reachable forbidden state. |
| 2 | INVALID | Malformed input, execution or configuration error. |
| 3 | INCONCLUSIVE | Insufficient evidence or exploration limit. |

BloodProof does not automatically instrument arbitrary code, infer business
requirements, snapshot production systems, prove arbitrary programs, or
guarantee that all regressions are detected. Replay needs stable fixtures and
controlled test state; protected source hashes detect byte changes, not semantic
weakening. Commit only non-sensitive evidence and review baseline changes.

## Develop and contribute

```sh
blood check
blood lint
blood test --engine vm
blood test
blood build --release -o bloodproof
python3 -m unittest discover -s tests -v
```

The integration tests use pytest. The core CLI and orchestration require no
model API. See [AGENTS.md](AGENTS.md), the [native engine](docs/ENGINE.md),
[project guide](PROJECT.md) and [Replay guide](REPLAY.md) before contributing.

---

<p align="center">
  <strong>Built in Blood. Backed by evidence.</strong><br>
  <a href="https://blood-lang.org/">Blood language</a> · <a href="LICENSE">MIT License</a> · <a href="https://github.com/faizalimam00/BloodProof/issues">Open an issue</a>
</p>
