#!/usr/bin/env python3
"""Reproduce replay behavior on real sqlite-utils and HTTPX, no mutations."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, default=ROOT / "bloodproof")
    p.add_argument("--sqlite-fixed", type=Path, required=True)
    p.add_argument("--sqlite-old", type=Path, required=True)
    p.add_argument("--httpx-fixed", type=Path, required=True, help="Local candidate-patched upstream checkout")
    p.add_argument("--httpx-old", type=Path, required=True, help="Unmodified checkout of same commit")
    p.add_argument("--httpx-deps", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    results = {}
    with tempfile.TemporaryDirectory(prefix="bp-real-replay-") as temp:
        for project, fixed, old in (
            ("sqlite-utils", str(a.sqlite_fixed.resolve()), str(a.sqlite_old.resolve())),
            ("httpx", os.pathsep.join([str(a.httpx_fixed.resolve()), str(a.httpx_deps.resolve())]),
             os.pathsep.join([str(a.httpx_old.resolve()), str(a.httpx_deps.resolve())])),
        ):
            target = Path(temp) / project
            shutil.copytree(HERE / project, target)
            def invoke(action, paths, expected):
                env = {**os.environ, "PYTHONPATH": paths, "PYTHONNOUSERSITE": "1"}
                proc = subprocess.run([sys.executable, str(ROOT / "integrations/project.py"), "--binary", str(a.binary.resolve()),
                                       "--project", str(target), action], env=env, capture_output=True, text=True, timeout=120)
                result = json.loads(proc.stdout)
                if proc.returncode != expected:
                    raise RuntimeError(f"{project}/{action}: expected {expected}: {result} {proc.stderr}")
                return result
            record = invoke("record", fixed, 0)
            stable = invoke("replay", fixed, 0)
            check = invoke("check", old, 0)
            drift = invoke("replay", old, 1)
            changes = drift["comparisons"][0]["native"]["changes"]
            results[project] = {"record": record, "stable_replay": stable, "unmodified_rule_check_on_affected": check,
                                "affected_replay": drift, "changed_event_tuples": len(changes)}
            print(f"{project}: record={record['verdict']} stable={stable['verdict']} affected_check={check['verdict']} affected_replay={drift['verdict']} ({len(changes)} changed tuples)")
    a.output.write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
