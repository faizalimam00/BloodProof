# Upstream contribution replay

Run from the BloodProof root after building the verifier. Requires Python 3.12+
and Git; no package installation is needed for the current two probes.

| Replay | Baseline failures | Patched failures |
| --- | ---: | ---: |
| [Trawl #14](trawl/README.md) | 24/42 | 0/42 |
| [PyPika #3652](pypika-compound-pagination/README.md) | 12/24 | 0/24 |

```sh
python3 benchmarks/upstream/replay.py --fetch
```

This opts into fetching the two exact public upstream commits and running their
code with the bundled probes, then applying the respective patch to the isolated
temporary source tree. Use only in a controlled development environment. No
upstream services, production data, Docker, or Python dependencies are needed.

For offline replay, use `--checkout-root /path/to/parent` in place of
`--fetch`; the parent must contain Git clones named `trawl` and `pypika` with
the pinned commits available locally. Current working-tree changes are ignored
and untouched because Git archives the pinned commit directly.

Use `--case trawl` or `--case pypika-compound-pagination` for a single case,
`--binary /path/to/bloodproof` to override the verifier, and
`--output report.json` to save the summary. The runner checks that rule
definitions, collected event data, native verdicts, and finding counts match the
published evidence. Any mismatch fails the command.

`--recorded-only` is an offline check of stored evidence, not a fresh execution
of the upstream applications. A successful replay confirms these finite
observations, not general source-code correctness or upstream adoption.
