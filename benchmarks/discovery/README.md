# HTTPX discovery: empty sequences in QueryParams

**Status: reproduced functional bug candidate, local patch validated; novelty
and maintainer acceptance not confirmed.** This is not a security vulnerability
claim, and no issue or PR has been submitted upstream.

## Method and evidence

A generated property sweep compares QueryParams' public mapping operations
against an independent standard-library URL encoding/decoding oracle. For each
of 57 inputs, seven integer measurements are checked by native BloodProof.
The sweep covers empty sequences, empty strings, normal strings, repeated
values and combinations. It does not rely on a known defect or mutate upstream
sources before the first run. The same 26 variants failed on the released
HTTPX 0.29.0 package and the unmodified upstream checkout at
[e347fb5](https://github.com/encode/httpx/commit/e347fb5e93b91f7cf63a575f595f33db8d90fe20).
Those are 26 input variants of **one** underlying inconsistency, not 26
independently discovered bugs.

Minimal standalone reproduction (no BloodProof):

```python
import httpx

q = httpx.QueryParams({"filter": []})
print(str(q))               # empty string
print(q.multi_items())      # []
print(len(q))               # 1 on unmodified HTTPX
print("filter" in q)        # True on unmodified HTTPX
print(q.get("filter"))      # IndexError on unmodified HTTPX
```

The class implements a mapping yet a key with no serialized values is exposed
by membership and length; looking up or enumerating that key raises
IndexError. The proposed behavior treats zero-value sequences as absent from
the public mapping while leaving empty strings as real values and preserving
the existing serialized effect of merging an empty sequence.

Public web searches and GitHub issue/PR discovery were attempted using
`QueryParams`, `empty list`, `empty sequence`, and `IndexError`.
No exact duplicate was located. GitHub issue search returned zero even for
a broad query, so it was not reliable enough to certify novelty. A distinct
known [QueryParams hash-consistency PR #4008](https://github.com/encode/httpx/pull/4008)
was excluded from this candidate. Maintainers may know of an existing report.
Do not advertise this as a confirmed previously unreported defect.

## Reproduce and test the candidate fix

```sh
# From the BloodProof repository; build the Blood binary first.
BP="$PWD"
python3 -m venv /tmp/bloodproof-httpx-venv
. /tmp/bloodproof-httpx-venv/bin/activate
python -m pip install httpx==0.29.0
python "$BP/benchmarks/discovery/httpx_queryparams.py" \
  --binary "$BP/bloodproof" --output /tmp/httpx-release.json
python "$BP/benchmarks/discovery/repro_httpx_empty_sequence.py" # expected IndexError

# Separate temporary checkout; no upstream write.
git clone https://github.com/encode/httpx.git /tmp/bloodproof-httpx-src
git -C /tmp/bloodproof-httpx-src checkout e347fb5e93b91f7cf63a575f595f33db8d90fe20
cd /tmp/bloodproof-httpx-src
PYTHONPATH="$PWD" python "$BP/benchmarks/discovery/httpx_queryparams.py" \
  --binary "$BP/bloodproof" --output /tmp/httpx-before.json
git apply "$BP/benchmarks/discovery/httpx-empty-sequence.patch"
PYTHONPATH="$PWD" python "$BP/benchmarks/discovery/httpx_queryparams.py" \
  --binary "$BP/bloodproof" --expect clean --output /tmp/httpx-after.json
PYTHONPATH="$PWD" python "$BP/benchmarks/discovery/repro_httpx_empty_sequence.py"
python -m pip install pytest==8.4.1 trio==0.31.0 trio-typing==0.10.0 \
  trustme uvicorn cryptography chardet==5.2.0 brotli zstandard
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -p anyio.pytest_plugin \
  -o filterwarnings= -q tests/models
```

The patch was authored by an AI coding agent after reading the native findings,
and independently validated by unmodified upstream tests and the standalone
reproduction. The original HTTPX code is BSD-3-Clause licensed; the patch
contains only minimal context and our changes. Refer to the upstream license.

| Validation | Unmodified | Local patch |
|---|---:|---:|
| Property inputs passed | 31/57 | 57/57 |
| Direct minimal reproduction | IndexError | Pass |
| Existing upstream model tests | 831/831 | 831/831 |
| New independent regression tests | 1/5 | 5/5 |
| Combined model suite | 831 original + 5 new considered separately | 836/836 |

The unchanged failing contract was sent to the actual MCP `bloodproof_verify`
tool before and after the fix: [before](mcp-before.json), [after](mcp-after.json).
The native findings identified length, truth, keys, lookup and enumeration
mismatches, then returned pass on the same contract after the patch.

[Condensed evidence](evidence.json) includes each case's actual measurements
and verdict, one full trace per run and test totals.
[Full candidate patch](httpx-empty-sequence.patch) includes five regression
tests. The runner writes full machine-readable traces for all 57 inputs.

This is a real example of agent-guided property testing and a validated local
repair. It is not proof of autonomous bug discovery, uniqueness, advantage
over direct assertions, project-wide correctness, or upstream acceptance.
