# PyPika: SQLite compound queries with offset and no limit

- Upstream: [kayak/pypika](https://github.com/kayak/pypika)
- Baseline: `b607025f9053188e5663332ff3d80dd597eb6f94`
- Tested patch: [fix.patch](fix.patch)
- Existing related work: [#3552](https://github.com/kayak/pypika/pull/3552) fixed ordinary SQLite SELECT pagination; [#746](https://github.com/kayak/pypika/pull/746) addresses default parentheses around SQLite compound operands. This patch is specifically for pagination of compound queries with the existing `wrap_set_operation_queries=False` option.

PyPika renders an offset-only compound query as `... UNION ALL ... OFFSET 1`, which SQLite rejects. Adding `LIMIT -1` before the offset when there is no explicit limit matches SQLite's existing single-SELECT behavior. Explicit limits (including zero), zero offsets, and non-SQLite syntax remain unchanged. This does not change the default operand-parenthesization behavior.

## Evidence

The independent probe executes 24 generated compound queries directly against SQLite and compares each result to a hand-written query against the same fixture. It covers UNION, UNION ALL, INTERSECT, and EXCEPT with six pagination configurations each: positive offset, past-end offset, zero offset, positive explicit limit, zero explicit limit, and a cleared limit. The exact case inputs and expected results are unchanged between runs.

| Check | Baseline | Patched |
|---|---:|---:|
| BloodProof behavioral failures | 12/24 | 0/24 |
| Native verifier exit | 1 | 0 |
| New upstream regression tests | 1 failure + 12 subtest errors | 3 test methods passed |
| Full upstream unittest suite | not run | 1,270 passed |

Verified using Linux, Python 3.12 and its actual in-memory SQLite engine. The upstream tests also verify repeat rendering, explicit limits, and PostgreSQL SQL string compatibility; no PostgreSQL server execution is claimed. Black and git diff whitespace checks passed. The finite observations do not prove every possible query.

## Reproduce

Clone PyPika at the baseline commit above, then run from BloodProof's root:

```sh
python benchmarks/upstream/pypika-compound-pagination/probe.py /path/to/pypika before.json
./bloodproof verify before.json
git -C /path/to/pypika apply "$PWD/benchmarks/upstream/pypika-compound-pagination/fix.patch"
python benchmarks/upstream/pypika-compound-pagination/probe.py /path/to/pypika after.json
./bloodproof verify after.json
```

Raw observations, native verifier output, and the patch are included here. AI assisted in discovering the scoped defect, preparing the patch and running verification. No new dependency on BloodProof is introduced to PyPika.
