# Real application replay benchmark

The runner compares fixed and affected versions of real libraries in independent
subprocesses, using identical checked-in fixtures. Coarse rules only require
the expected number of rows or query cases. They intentionally don't encode the
finer behavior captured by Replay.

| Application | Stable record/replay | Affected ordinary check | Affected replay | Changed event tuples |
|---|---|---|---|---:|
| sqlite-utils 4.2.2 vs 4.2.1 | Pass / pass | Pass | Fail | 8 |
| HTTPX e347fb5 local repair vs pristine | Pass / pass | Pass | Fail | 60 |

SQLite-utils uses an in-memory SQLite database and a real upsert operation.
HTTPX runs 57 checked-in query-parameter inputs, collecting length, truthiness
and mapping enumeration errors. The HTTPX repair is the existing candidate
patch, not an upstream release or accepted contribution. This experiment
demonstrates detection of drift, not a new independent defect discovery.
Changed tuples are not bug counts.

[Full JSON evidence](evidence.json).

## Reproduce

Build BloodProof; use separate dependency directories and checkouts. Obtain
sqlite-utils versions via pip, and prepare patched and pristine HTTPX checkouts
at e347fb5e93b91f7cf63a575f595f33db8d90fe20 as described in
[the discovery experiment](../discovery/README.md).

```sh
python3 -m pip install --target /tmp/bp-sqlite-fixed sqlite-utils==4.2.2
python3 -m pip install --target /tmp/bp-sqlite-old sqlite-utils==4.2.1
python3 -m pip install --target /tmp/bp-httpx-deps httpx==0.29.0
python3 benchmarks/replay/run.py --binary ./bloodproof \
  --sqlite-fixed /tmp/bp-sqlite-fixed --sqlite-old /tmp/bp-sqlite-old \
  --httpx-fixed /tmp/httpx-patched --httpx-old /tmp/httpx-pristine \
  --httpx-deps /tmp/bp-httpx-deps --output /tmp/replay-evidence.json
```

Use the paths for your actual isolated installations. No cloud services,
production data, database server, or model API is needed.
