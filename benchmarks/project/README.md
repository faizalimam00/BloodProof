# Real repository onboarding: HTTPX

The repository runner was tested on a disposable checkout of HTTPX at
[e347fb5e93b91f7cf63a575f595f33db8d90fe20](https://github.com/encode/httpx/commit/e347fb5e93b91f7cf63a575f595f33db8d90fe20)
with its actual existing model tests, Python 3.12, and the real BloodProof
native executable. No changes were made to the upstream repository.

| Stage | Existing test runner | BloodProof |
|---|---:|---|
| Approved baseline | 831 passed | Pass; 831 executed test identities recorded |
| Add five independently authored regression tests | 832 passed, 4 failed | Fail |
| Apply the candidate repair | 836 passed | Pass |
| Deliberately remove existing test_queryparams.py (14 cases) | 822 passed; exit 0 | **Fail: 14 missing baseline tests** |

The last stage is an intentional test-deletion experiment, not an upstream
defect. The test file was restored. The local patch and new regression tests
are the same artifact from [the discovery experiment](../discovery/README.md);
this does not establish novelty or upstream acceptance.

[Evidence](httpx-evidence.json) contains the measured counts, configuration
hash and actual native verdicts for each run. The full local reports include
hashed test identities; they are omitted here to keep the checked-in evidence
compact. All stages used the same reviewed config.

## Reproduce

Follow the dependency and clone instructions in
[the discovery benchmark](../discovery/README.md), using a **fresh unpatched**
checkout of the same commit. Set `BP` to the absolute path of BloodProof and
`HTTPX` to the absolute path of the checkout.

```sh
# In a Python environment with the HTTPX test dependencies installed:
python "$BP/integrations/project.py" --binary "$BP/bloodproof" --project "$HTTPX" \
  init --profile pytest --no-agent-file -- \
  python -m pytest -p anyio.pytest_plugin -o filterwarnings= -q tests/models
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python "$BP/integrations/project.py" \
  --binary "$BP/bloodproof" --project "$HTTPX" baseline
# Apply the tests in isolation; this should fail with exit 1.
git -C "$HTTPX" apply --include=tests/models/test_empty_sequence_candidate.py \
  "$BP/benchmarks/discovery/httpx-empty-sequence.patch"
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python "$BP/integrations/project.py" \
  --binary "$BP/bloodproof" --project "$HTTPX" check
# Apply only the implementation changes; now should pass.
git -C "$HTTPX" apply --include=httpx/_urls.py "$BP/benchmarks/discovery/httpx-empty-sequence.patch"
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python "$BP/integrations/project.py" \
  --binary "$BP/bloodproof" --project "$HTTPX" check
# Optional deliberate removal in this disposable checkout only:
mv "$HTTPX/tests/models/test_queryparams.py" "$HTTPX/test_queryparams.removed"
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python "$BP/integrations/project.py" \
  --binary "$BP/bloodproof" --project "$HTTPX" check
# Restore even though the expected verdict was fail.
mv "$HTTPX/test_queryparams.removed" "$HTTPX/tests/models/test_queryparams.py"
```

This is verification of executed tests and preservation of their identities,
not proof that all test assertions are unchanged. A maintainer still reviews
source, configuration, baseline and CI changes.
