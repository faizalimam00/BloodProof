# Real upstream regression validation

This is a local, opt-in, reproducible **historical regression** benchmark of
unmodified upstream releases. No synthetic bugs, mock applications, API keys,
external customer data, or LLM calls. All fixtures and databases are temporary.
The probe code is intentionally separate from the Blood verifier.

## Reproduce

On Linux x86-64 with Python 3.12 and the built native BloodProof executable:

```sh
python3 benchmarks/oss/run.py --binary ./bloodproof \
  --cache /tmp/bloodproof-oss-packages --install --output /tmp/bloodproof-oss.json
```

`--install` explicitly allows downloads of the historical packages from the
configured pip index, under an isolated cache directory. Omit it to re-run with
the existing cache. Do not install these older packages in a production
environment. Runtime dependencies are constrained to the measured versions;
package release versions are validated before execution. The probes use
public APIs or actual CLI subprocesses with disposable files. Formatter tests
observe both exit codes, nonempty parseable output, and second-pass changes.

The JSON report includes each observed trace, approved integer bounds, the
native BloodProof verdict/counterexample, an ordinary Python equality assertion
baseline, target verdict, package version and issue link. Any infrastructure
error fails the run instead of being counted as a detected defect.
The checked-in [evidence.json](evidence.json) is the first successful run.

## Results

| Project | Affected release | Fixed release | Distinct historical issues | Fixed/smoke checks passed |
|---|---|---|---:|---:|
| [sqlite-utils](https://github.com/simonw/sqlite-utils) | 4.2.1 | 4.2.2 | 8/8 | 10/10 |
| [Ruff](https://github.com/astral-sh/ruff) | 0.4.8 | 0.4.9 | 1/1 | 3/3 |
| [Black](https://github.com/psf/black) | 25.11.0 | 25.12.0 | 2/2 | 4/4 |
| Total | | | 11/11 | 17/17 |

All 28 verdicts matched direct assertions on the same observations. The 17
passing checks consist of 11 fixed-release cases plus six smoke runs (one per
project on each release). No performance or superiority claim is made.

| Upstream issue | Actual failing measurement | Actual fixed measurement |
|---|---|---|
| sqlite-utils [#873](https://github.com/simonw/sqlite-utils/issues/873) | Omitted fields become NULL | Original price 20 and stock 30 retained |
| [#878](https://github.com/simonw/sqlite-utils/issues/878) | One integrity error; quantity 5 | No error; quantity 9 |
| [#946](https://github.com/simonw/sqlite-utils/issues/946) | 80,000 cents | 800 cents |
| [#954](https://github.com/simonw/sqlite-utils/issues/954) | 0 case-insensitive matches after rename | 1 match |
| [#887](https://github.com/simonw/sqlite-utils/issues/887) | Null frequency 4 | Null frequency 2 |
| [#935](https://github.com/simonw/sqlite-utils/issues/935) | Empty replacement retains 1 row | 0 rows |
| [#964](https://github.com/simonw/sqlite-utils/issues/964) | Limit zero returns 2 rows | 0 rows |
| [#895](https://github.com/simonw/sqlite-utils/issues/895) | Embedded carriage return lost | 1 carriage return retained |
| Ruff [#11724](https://github.com/astral-sh/ruff/issues/11724) | Second format changes output | No change |
| Black [#4841](https://github.com/psf/black/issues/4841) | CLI exit 123 | CLI exit 0 |
| Black [#4731](https://github.com/psf/black/issues/4731) | CLI exit 123 | CLI exit 0 |

The `-1` measurement in the mixed-upsert trace is a sentinel for an observed
SQL NULL in a fixture whose stock and price must be positive. This is an
explicit adapter mapping, not a native JSON null assertion.

### Existing upstream tests: sqlite-utils comparison

The fixed release's own selected 29 parameterized regression checks were run
against both unmodified source revisions. On 4.2.1, **20 failed and 9 passed**;
on 4.2.2, **29 passed**. Some parameterizations already worked on the old
release. This is a selected test subset, not either project's full test suite.
Upstream regression tests also catch the relevant underlying bugs; BloodProof
does not replace them or claim greater accuracy.

To reproduce this secondary comparison, from a clean directory:

```sh
git clone --branch 4.2.2 https://github.com/simonw/sqlite-utils.git fixed
git -C fixed worktree add --detach ../old 28dc6278cc03a9245325d056e6986818544abc68
git -C fixed rev-parse HEAD  # b8ded2b6bea8417bae67e0a0c412a0ca23f6396f
python3 -m pip install --target ./deps -c /path/to/BloodProof/benchmarks/oss/constraints.txt sqlite-utils==4.2.2 pytest==9.2.0
for revision in old fixed; do
  PYTHONPATH="$PWD/$revision:$PWD/deps" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  python3 -m pytest --import-mode=importlib -q \
    fixed/tests/test_upsert.py::test_upsert_all_mixed_columns_leaves_omitted_columns_unchanged \
    fixed/tests/test_upsert.py::test_upsert_existing_row_omitting_not_null_column \
    fixed/tests/test_conversions.py::test_upsert_conversion_once \
    fixed/tests/test_cli.py::test_transform_preserves_column_collation \
    fixed/tests/test_analyze_tables.py::test_analyze_column_nulls_plus_one_value \
    fixed/tests/test_cli_insert.py::test_insert_truncate_empty \
    fixed/tests/test_cli_insert.py::test_insert_csv_tsv_preserves_carriage_returns_in_quoted_fields
done
```

Run from the parent of the checkouts, not inside `fixed`, so Python imports the
intended source version. The old revision's pytest exit 1 is intentional.

## What this establishes (and does not)

It establishes that the Blood engine can independently assess observed behavior
from real applications, with the same contracts across two authentic releases.
The harness selects known issues and defines project-specific probes and
explicit expected measurements; it is **not** automatic discovery of new bugs,
a representative estimate of general bug detection, or evidence of adoption.
Direct assertions are sufficient for these particular contracts; the possible
added value is a common agent-readable verdict and reusable evidence format
across applications. Test more independent projects, blind changes, integration
effort, and comparative tooling before recommending a production rollout.
