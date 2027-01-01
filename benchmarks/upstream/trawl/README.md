# Trawl: capture truncation metadata

- Upstream: [Tuhin-SnapD/trawl](https://github.com/Tuhin-SnapD/trawl)
- Maintainer-reported [issue #2](https://github.com/Tuhin-SnapD/trawl/issues/2)
- Baseline commit: `2e5a72e862727d7c8f184c7745b9358034d1ac9d`
- Tested patch: [trawl-2.patch](trawl-2.patch)
- AI-assisted implementation; BloodProof used as an additional verifier, not a dependency.

The output tail, exit status and independent per-stream length/truncation flags are checked using six actual subprocess executions with non-ASCII text, successful and failing exits, zero/exact/short/long capture limits. Character counts match the existing character-based limit. The checks use the same rules and inputs before and after the patch.

| Measurement | Before | After |
| --- | --- | --- |
| BloodProof checks failed | 24/42 | 0/42 |
| BloodProof exit code | 1 | 0 |
| Added upstream regression tests | 9 failed | 9 passed |
| Full upstream pytest suite | not measured | 49 passed |

Ruff passed on the patched checkout. Tests ran on Linux with Python 3.12. The upstream suite also covers partial output on a timeout; the separate BloodProof probe does not exercise timeout timing. This is finite behavioral evidence, not a proof of all possible behavior or an independent maintainer endorsement. Issue #2 was already reported; BloodProof reproduced and verified the fix rather than discovering it.

## Reproduce

From BloodProof's root, with its verifier built and a separate checkout of upstream at the baseline commit above:

```sh
PYTHONUTF8=1 python benchmarks/upstream/trawl/probe.py /path/to/trawl before.json
./bloodproof verify before.json
git -C /path/to/trawl apply "$PWD/benchmarks/upstream/trawl/trawl-2.patch"
PYTHONUTF8=1 python benchmarks/upstream/trawl/probe.py /path/to/trawl after.json
./bloodproof verify after.json
```

The earlier failing run and passing run are preserved as `before.json` and `after.json`, along with native verifier results and raw observations.
