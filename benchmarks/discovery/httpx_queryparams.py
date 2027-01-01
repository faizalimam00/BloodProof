#!/usr/bin/env python3
"""Generate inputs and check QueryParams mapping/wire consistency with BloodProof.

This probes public methods, not source or a list of known bugs. It records
actual mismatches; a Python stdlib URL decoder defines the comparison oracle.
"""
import argparse
import itertools
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl, urlencode

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oss"))
from run import verify


def first_values(pairs):
    out = {}
    for k, v in pairs:
        out.setdefault(k, v)
    return out


def check(source):
    q = httpx.QueryParams(source)
    # Independent expected wire data, with strings only (no bool or None coercion).
    expected_pairs = parse_qsl(urlencode(source, doseq=True), keep_blank_values=True)
    expected = first_values(expected_pairs)
    observations = {"wire_mismatch": int(parse_qsl(str(q), keep_blank_values=True) != expected_pairs),
                    "length_mismatch": int(len(q) != len(expected)),
                    "truth_mismatch": int(bool(q) != bool(expected)),
                    "keys_mismatch": int(list(q.keys()) != list(expected)),
                    "lookup_errors": 0, "mapping_errors": 0, "mapping_mismatches": 0}
    for k in source:
        try:
            observations["lookup_errors"] += int(q.get(k, "missing") != expected.get(k, "missing"))
            observations["lookup_errors"] += int((k in q) != (k in expected))
            try:
                value = q[k]
            except KeyError:
                value = "missing"
            observations["lookup_errors"] += int(value != expected.get(k, "missing"))
        except IndexError:
            observations["lookup_errors"] += 1
    for name, fn, want in (
        ("items", lambda: list(q.items()), list(expected.items())),
        ("values", lambda: list(q.values()), list(expected.values())),
        ("dict", lambda: dict(q), expected),
    ):
        try:
            observations["mapping_mismatches"] += int(fn() != want)
        except IndexError:
            observations["mapping_errors"] += 1
    return observations


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--expect", choices=("discover", "clean"), default="discover")
    a = p.parse_args()
    binary = str(Path(a.binary).resolve())
    alphabet = ([], (), [""], ["1"], ["red", "blue"], "x", "")
    cases = [{"filter": x, "page": y} for x, y in itertools.product(alphabet, repeat=2)]
    cases += [{"filter": x} for x in alphabet] + [{}]
    results = []
    for i, case in enumerate(cases):
        observed = check(case)
        expected = dict.fromkeys(observed, 0)
        report, trace, elapsed = verify(binary, f"params-{i}", expected, observed)
        results.append({"fixture": case, "report": report, "trace": trace, "verification_ms": elapsed})
    failures = [r for r in results if r["report"]["verdict"] == "fail"]
    minimal = min(failures, key=lambda r: len(r["fixture"])) if failures else None
    summary = {"httpx_version": httpx.__version__, "executions": len(cases),
               "failures": len(failures), "passes": len(cases)-len(failures),
               "minimal_failure": minimal}
    a.output.write_text(json.dumps({**summary, "results": results}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return int(bool(failures)) if a.expect == "clean" else 0


if __name__ == "__main__":
    raise SystemExit(main())
