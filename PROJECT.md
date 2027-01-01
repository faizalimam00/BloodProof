# Adopt BloodProof in an existing repository

The `bloodproof-project` companion is a stdlib-only Python orchestrator; all
contract checks call the compiled native Blood verifier. It is installed by
`scripts/install.sh` and the regular bootstrap. No app dependencies are
installed on the developer's behalf.

## Quick start

With BloodProof installed and your app's own test dependencies available:

```sh
cd /path/to/your/app
bloodproof-project init
bloodproof-project check
bloodproof-project baseline   # optional: only for a passing pytest suite
```

`init` detects an existing Python `tests/test_*.py` suite (pytest) or an
`npm test` script (command mode). When both or neither match, select a profile.
It does not execute tests, modify existing files, or infer requirements.
It writes `bloodproof.json` and creates `AGENTS.md` only when none exists;
use `--no-agent-file` to opt out. If an agent instruction file already
exists, add your own reviewed instruction to run `bloodproof-project check`
before/after changes. Never overwrite other instructions.

For explicit selection:

```sh
bloodproof-project init --profile pytest -- python3 -m pytest tests -q
bloodproof-project init --profile command -- npm test
```

These are alternatives on a fresh project; `init` never overwrites a config.
The CLI can be run directly from the BloodProof checkout if not installed:

```sh
python3 /path/to/BloodProof/integrations/project.py \
  --binary /path/to/BloodProof/bloodproof --project /path/to/your/app check
```

## Check types

- **pytest:** automatically appends a temporary JUnit XML destination, counts
  executed, failed, errored and skipped cases, and verifies the result in Blood.
  Nonzero return code with actual failures is a fail. An interrupted run, no
  tests, all skipped tests or a timeout is not a pass.
- **command:** runs an existing command by argv (e.g. npm, Go, Cargo or another
  test runner). Blood validates the exit code only; this does not collect test
  inventory or prove the command actually tested anything.
- **trace:** invokes an existing test/probe which writes measured events to
  the temporary path in `BLOODPROOF_TRACE`. The approved rules are kept
  separately in configuration. The command may not supply or replace them.
  Missing, malformed or incomplete traces do not pass.

All checks run from the selected project root, sequentially, with the
developer's normal process environment. Commands must be reviewed and trusted:
this is not a sandbox. They are executed as configured, with no shell
interpretation; an explicit executable such as a shell is still capable of
arbitrary actions. Always use disposable test data and no production secrets.

Example configuration:

```json
{
  "schema": 1,
  "checks": [
    {
      "id": "test-suite",
      "kind": "pytest",
      "argv": ["python3", "-m", "pytest", "tests", "-q"],
      "timeout_seconds": 300
    },
    {
      "id": "payment-contract",
      "kind": "trace",
      "argv": ["python3", "tests/observe_payments.py"],
      "timeout_seconds": 60,
      "rules": [
        {"id": "one-charge", "kind": "at_most", "event": "charged", "limit": 1},
        {"id": "paid-before-shipping", "kind": "requires_prior", "event": "shipped", "other": "paid"}
      ]
    }
  ]
}
```

A trace producer writes only measurements and explicit completeness:

```python
import json
import os
from pathlib import Path

# Populate events from the actual execution under test.
def save(events, complete):
    Path(os.environ["BLOODPROOF_TRACE"]).write_text(
        json.dumps({"complete": complete, "events": events})
    )
```

Never fabricate observations. A trace contract needs a real adapter; the
generic runner does not instrument arbitrary code automatically. See the
working [SQLite retry fixture](examples/project) and the existing
[Python/TypeScript recorders](integrations).

## Baseline guard

`bloodproof-project baseline` runs the reviewed config and, only if it passes,
creates `bloodproof.lock.json` containing the config SHA-256, a sorted multiset of **executed, non-skipped
pytest test identity hashes**, and SHA-256 hashes of protected test-source
files (lock schema 2). By default, protect Python files under tests/, root
test_*.py, *_test.py, and conftest.py. Set a pytest check's optional `protect`
list to explicit project-relative files or directories for other layouts.
Directories are scanned for Python files. Schema-1 locks remain inventory-only. Commit both
the configuration and reviewed baseline to your application repository.

On subsequent checks, the presence of this baseline automatically enables a
missing-test rule. Adding tests in new files is allowed; modifying a protected file is
flagged even if all test identities still run. Removing or skipping a previously
executed test fails even if pytest itself returns success. Changing the config
makes the baseline mismatch invalid. After a maintainer reviews intentional
test renames, removals or config changes, run:

```sh
bloodproof-project baseline --replace
```

This is not a tamper-proof barrier: an agent with write access could delete
or modify the config or baseline, or change an unprotected helper or assertion. The source guard is conservative:
it detects byte changes, not test semantics. Even an intended edit to a
protected file requires review and an explicit baseline refresh. Review diffs
and use normal branch protection/code review.
The lock does not freeze every future added test until explicitly refreshed.

## Behavioral replay

See [Replay](REPLAY.md) for recording stable observations from reviewed fixtures,
then replaying them against later code and identifying behavioral drift.

## Agent and CI workflow

Agents with a shell can run the companion directly from their existing
workflow. The command emits JSON on stdout and uses native exit semantics:
0 pass, 1 fail, 2 invalid, 3 inconclusive. A report includes the config digest,
Git revision/dirty state (when available), test counts, native findings and
hashed test identities. No test logs are included by default. Explicit
`--show-output` displays a bounded tail of command stdout/stderr locally;
it may include sensitive data. Use `--output /path/to/report.json` to save the
report. No network, telemetry, model API, or credentials are required by the
runner itself.

Keep the existing MCP tools for verifying user-supplied data. They do not
execute arbitrary repository commands. Repository execution is explicitly
invoked by the agent or the project's CI.

A composite GitHub Action is included in the root of this repository.
In your own application workflow, checkout the app, install its dependencies
and required runtime (Python 3 for the companion, Clang for the native build),
then add the following step, replacing the placeholder with a reviewed
BloodProof commit SHA:

```yaml
- name: BloodProof functional verification
  uses: faizalimam00/BloodProof@<reviewed-commit-sha>
  with:
    project: .
    report: bloodproof-report.json
```

The action builds the pinned Blood toolchain by default, or accepts an
existing native binary with the `binary` input. It uses the app repository's
checked-in config and optional lock. Set the optional `capsule` input to the
reviewed capsule path to run replay instead of check. Set it up with standard CI events and
branch protection if desired; no workflow is silently installed or enabled
by `init`. As with other test runners, do not provide secrets to untrusted
pull-request code.

## Real integration result

The [HTTPX onboarding experiment](benchmarks/project/README.md) demonstrates
the workflow on 831 upstream tests and five additional reproduction tests,
including a deliberately deleted-test experiment where pytest returned
success but BloodProof rejected the incomplete baseline.
