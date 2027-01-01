#!/usr/bin/env python3
"""Execute historical upstream regressions with identical fixtures/contracts."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
PROJECTS = {
    "sqlite-utils": ("4.2.1", "4.2.2"),
    "ruff": ("0.4.8", "0.4.9"),
    "black": ("25.11.0", "25.12.0"),
}
FMT = {"first_exit": 0, "second_exit": 0, "valid_output": 1, "changed_on_second_pass": 0}
# Each integer is an exact expected measurement, not an expected verifier verdict.
# Issue links describe the independent, upstream behavioral specification.
CASES = {
    "mixed-upsert": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/873", {"1_stock": 11, "1_price": 20, "2_stock": 30, "2_price": 41}),
    "required-upsert": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/878", {"integrity_errors": 0, "qty": 9}),
    "conversion": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/946", {"stored_cents": 800}),
    "collation": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/954", {"matching_rows": 1}),
    "null-analysis": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/887", {"null_count": 2, "nulls_in_frequency": 2}),
    "empty-truncate": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/935", {"remaining_rows": 0}),
    "zero-limit": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/964", {"returned_rows": 0}),
    "csv-newlines": ("sqlite-utils", "https://github.com/simonw/sqlite-utils/issues/895", {"carriage_returns": 1, "line_feeds": 1}),
    "ruff-idempotence": ("ruff", "https://github.com/astral-sh/ruff/issues/11724", FMT),
    "black-fmt-block": ("black", "https://github.com/psf/black/issues/4841", FMT),
    "black-fmt-skip": ("black", "https://github.com/psf/black/issues/4731", FMT),
    "sqlite-smoke": ("sqlite-utils", None, {"rows": 1, "value": 15}),
    "ruff-smoke": ("ruff", None, FMT),
    "black-smoke": ("black", None, FMT),
}


def package_dir(cache, project, version, install):
    path = (cache / f"{project}-{version}").resolve()
    if not path.exists():
        if not install:
            raise RuntimeError(f"Missing {path}; run with --install to download pinned releases")
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staging = Path(tmp) / "package"
            subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                            "--target", str(staging), "-c", str(HERE / "constraints.txt"),
                            f"{project}=={version}"], check=True, timeout=180)
            staging.rename(path)
    found = next((d.version for d in importlib.metadata.distributions(path=[str(path)])
                  if d.metadata["Name"].lower().replace("_", "-") == project), None)
    if found != version:
        raise RuntimeError(f"Expected {project} {version} in {path}; found {found}")
    return path


def observe(case, path):
    env = {**os.environ, "PYTHONPATH": str(path), "BP_PACKAGE_DIR": str(path),
           "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run([sys.executable, "-S", str(HERE / "probe.py"), case],
                           env=env, cwd=cwd, text=True, capture_output=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(f"Probe infrastructure failed ({case}): {p.stderr}")
    result = json.loads(p.stdout)
    if not isinstance(result, dict) or any(type(v) is not int for v in result.values()):
        raise RuntimeError(f"Bad observation: {result}")
    return result


def verify(binary, case, expected, observed):
    if set(expected) != set(observed):
        raise RuntimeError("Missing or unexpected measurement; refusing incomplete trace")
    rules = [{"id": f"{event}-{bound}", "kind": f"value_{bound}", "event": event, "limit": value}
             for event, value in expected.items() for bound in ("min", "max")]
    trace = {"schema": 1, "complete": True, "rules": rules,
             "events": [{"name": event, "entity": case, "value": value} for event, value in observed.items()]}
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "trace.json"
        file.write_text(json.dumps(trace))
        start = time.perf_counter()
        p = subprocess.run([binary, "verify", str(file)], capture_output=True, text=True, timeout=10)
        elapsed_ms = (time.perf_counter() - start) * 1000
    report = json.loads(p.stdout)
    if (report["verdict"], p.returncode) not in {("fail", 1), ("pass", 0)}:
        raise RuntimeError(f"Verifier returned {report['verdict']} ({p.returncode})")
    return report, trace, round(elapsed_ms, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="./bloodproof")
    parser.add_argument("--cache", type=Path, required=True, help="Directory for isolated upstream packages")
    parser.add_argument("--install", action="store_true", help="Explicitly download pinned upstream packages from pip")
    parser.add_argument("--output", type=Path, help="Write full trace, verdict and baseline evidence to JSON")
    args = parser.parse_args()
    binary = str(Path(args.binary).resolve())
    results = []
    for project, versions in PROJECTS.items():
        for version in versions:
            pkg = package_dir(args.cache, project, version, args.install)
            for case, (owner, issue, expected) in CASES.items():
                if owner != project:
                    continue
                observed = observe(case, pkg)
                report, trace, elapsed = verify(binary, case, expected, observed)
                baseline = "pass" if observed == expected else "fail"
                target = "fail" if issue and version == versions[0] else "pass"
                result = {"project": project, "version": version, "case": case, "issue": issue,
                          "expected_verdict": target, "direct_assertion": baseline, "verifier": report,
                          "trace": trace, "verification_ms": elapsed}
                results.append(result)
                print(f"{project:12} {version:8} {case:20} direct={baseline:4} BloodProof={report['verdict']}", flush=True)
    counts = {
        "historical_defects": sum(r["expected_verdict"] == "fail" for r in results),
        "historical_detected": sum(r["expected_verdict"] == "fail" and r["verifier"]["verdict"] == "fail" for r in results),
        "fixed_and_smoke_total": sum(r["expected_verdict"] == "pass" for r in results),
        "fixed_and_smoke_passed": sum(r["expected_verdict"] == "pass" and r["verifier"]["verdict"] == "pass" for r in results),
        "matches_direct_assertion": sum(r["direct_assertion"] == r["verifier"]["verdict"] for r in results),
        "executions": len(results),
    }
    output = {"environment": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                              "system": platform.system(), "arch": platform.machine()},
              "versions": PROJECTS, "summary": counts, "results": results}
    if args.output:
        args.output.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps(counts, indent=2))
    return 0 if all(r["expected_verdict"] == r["direct_assertion"] == r["verifier"]["verdict"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
