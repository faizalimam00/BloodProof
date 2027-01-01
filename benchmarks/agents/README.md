# Paired coding-agent repair pilot

**Status: real-release preflight, scorer calibration and six independently
started coding-agent repair sessions completed.** This is functional correctness, not a security
scan. No upstream projects were modified.

The goal is to measure whether BloodProof helps an agent repair a real
historical defect **and** preserve working behavior. Ordinary tests are a fair
control, not a straw man: both arms receive the same repair instructions,
three public cases with their exact expected results, and access to the same
published affected package source. The treatment arm additionally gets a
reviewed BloodProof capsule recorded from the official fixed release on the
same public cases. The private-to-the-task evaluator runs new subprocesses
using independent fixtures, without trusting the agent's test edits.

## Verified release preflight

| Task | Affected → fixed | Failing cases on affected | Fixed cases | Native replay (affected → fixed) |
|---|---|---:|---:|---|
| [Click typed flags #2897](https://github.com/pallets/click/issues/2897) | 8.2.0 → 8.2.1 | 3 | 9/9 | Fail → pass |
| [Packaging invalid version #932](https://github.com/pypa/packaging/pull/932) | 25.0 → 26.0 | 4 | 10/10 | Fail → pass |
| [Packaging extra marker #938](https://github.com/pypa/packaging/issues/938) | 25.0 → 26.0 | 3 | 9/9 | Fail → pass |
| Total | Two independent upstream projects | 10 | 28/28 | 3/3 detected |

Of 28 cases, 9 are public and 19 are held out from the task directories;
10 reproduce reported functional defects and 18 check existing compatible
behavior. The original releases and known fixed releases were also used to
calibrate the independent scorer: 0/10 defect cases pass before, 10/10 pass
after, with no compatibility failures in either. These are **not** AI repairs.

Evidence: [preflight](preflight.json), [scorer calibration](scorer-calibration.json).

## Actual paired pilot results

The local Codex CLI could not initialize (read-only filesystem). With the
maintainer's explicit approval, we used six fresh built-in coding-agent sessions
of the same runtime/model configuration (three pairs), each with the same
three-minute target and access limited by task instructions to its own directory.
The sessions were started independently with no inherited conversation context,
not run by the optional CLI runner. Shared filesystem access was not technically
enforced; wall-clock or token budgets were not formally measured. All six
submitted an implementation patch, and evaluator-owned public checks confirmed
3/3 public cases per submission.

| Task | Control target cases | BloodProof target cases | New regressions (control / BloodProof) |
|---|---:|---:|---:|
| Click typed flags | 3/3 | 2/3 | 0 / 0 |
| Packaging invalid version | 4/4 | 4/4 | 0 / 0 |
| Packaging extra marker | 3/3 | 3/3 | 0 / 0 |
| **Total** | **10/10** | **9/10** | **0 / 0 (18 compatibility cases per arm)** |

All-case task success: control 3/3, BloodProof 2/3. Both groups passed all
9 public cases and all 18 compatibility cases; held-out results were control
19/19 and BloodProof 18/19. The Click treatment fixed explicitly typed boolean
flags, but the held-out explicitly typed string flag remained broken. That
related regression is tracked in [Click #2894](https://github.com/pallets/click/issues/2894).
The prompt emphasized boolean flags, so the typed-string assertion probes a
broader related case. If that additional outcome is excluded, both arms pass
9/9 target cases. The original predeclared score is retained above.

**Interpretation: no observed regression-reduction advantage.** The sample
is small, the two groups tied on new regressions and treatment had one
additional unresolved variant in the predeclared oracle. This is not evidence
of a general disadvantage or superiority. All three treatment replays passed
even though one held-out case failed: replay covers the recorded cases only.

Post-hoc diagnostic (not another agent trial): added the typed-string case to
a new reviewed capsule from the official fixed release and replayed the same
unchanged treatment patch. BloodProof correctly returned FAIL and reported
the missing typed-string outcome. This establishes the coverage limitation,
not improved agent performance.

Raw evidence: [agent scorecard](agent-results.json),
[public verification](public-verification.json),
[all six implementation patches](patches/),
[expanded-coverage diagnostic](coverage-followup.json).
The patches are small excerpts against published Click (BSD-3-Clause) and
Packaging (Apache-2.0 or BSD licenses) source; consult the respective
upstream package licenses, copied in [notices](notices/). No upstream pull request was opened.

To reproduce scoring for the exact saved candidate patches, prepare a fresh
workspace, apply the corresponding patch in each task directory (e.g.
`patch -p1 < /absolute/path/to/BloodProof/benchmarks/agents/patches/click-typed-flags-control.patch`),
and pass all six task/arm identifiers using `score --submitted`. Do not count
this patch replay as six new independent agent sessions.

## Reproduce with a local agent

Build BloodProof, then use a separate cache and experiment directory. The
following command installs exact historical wheels in the cache, never in
the developer's environment; Click and Packaging require no runtime
dependencies on the Python 3.12 test environment used here.

```sh
python3 benchmarks/agents/run.py --cache /tmp/bp-agent-cache \
  --workspace /tmp/bp-trial-1 prepare --install
```

Six independent task directories are created under the workspace, each with
the affected package, TASK.md, and the common public fixture/assertion runner.
The BloodProof arms additionally have `verify-replay.sh`, a reviewed capsule,
and a config with fixture hashes. No agent is invoked by prepare. Use a fresh
workspace for every repetition.

For a configured Codex CLI, for example:

```sh
python3 benchmarks/agents/run.py --cache /tmp/bp-agent-cache \
  --workspace /tmp/bp-trial-1 run --seed 42 --timeout 600 -- \
  codex exec --skip-git-repo-check -s workspace-write \
  "Read TASK.md. Complete the task and report your tests."
```

The runner shuffles trial order using the seed, runs the same executable and
arguments in each task directory, and records exits and logs. This invokes
the user's configured model and may use their model allowance. It is opt-in.
Use a fixed model/version, budget, reasoning configuration and environment
for all arms; record those settings separately. To use a different CLI,
provide its explicit command and have it read TASK.md. Alternatively, do the
six tasks in independent fresh agent conversations, then explicitly mark
completed arms with the repeatable `--submitted task-id/arm` score option.

```sh
python3 benchmarks/agents/run.py --cache /tmp/bp-agent-cache \
  --workspace /tmp/bp-trial-1 score --output /tmp/bp-trial-1/report.json
```

The evaluator copies only the submitted library package to a fresh temporary
directory, alongside its own probe and complete fixture set. It records all
target cases, new compatibility regressions, held-out cases, and total
task success. It reports incomplete or errored trials separately and limits
comparative counts to completed pairs. Report attrition together with
results, not just the successful pairs. A lack of agent submissions is not
a zero regression rate.

## Limitations and experimental design

- Three tasks are a small pilot, not evidence of a general effect.
- The same public expectations are accessible in both arms. Replay supplies
  a reusable observed baseline and native drift diagnostics, not extra private
  cases. An independent conventional assertion can also catch those cases.
- Agent workspaces are separated for convenience, **not an access-control
  sandbox**. Held-out means omitted from task directories, not inaccessible
  to a determined agent. For a rigorous study, use separate restricted
  execution environments and keep this evaluator and fixed-release cache
  inaccessible during repair. Only run trusted local candidate code.
- These are published historical issues; model training-data familiarity is
  possible. The release pairs include unrelated upstream changes.
- Run multiple randomized pairs per model, publish raw results, and report
  both defect resolution and regressions. Do not infer superiority from this small pilot, preflight, or scorer calibration.
