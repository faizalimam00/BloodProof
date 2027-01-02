#!/usr/bin/env python3
"""Replay the pinned upstream failure/fix pairs without changing existing clones."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
CASES = {
    "trawl": {
        "repo": "https://github.com/Tuhin-SnapD/trawl.git",
        "checkout": "trawl",
        "commit": "2e5a72e862727d7c8f184c7745b9358034d1ac9d",
        "patch": "trawl-2.patch",
        "checks": 42,
        "before_failures": 24,
    },
    "pypika-compound-pagination": {
        "repo": "https://github.com/kayak/pypika.git",
        "checkout": "pypika",
        "commit": "b607025f9053188e5663332ff3d80dd597eb6f94",
        "patch": "fix.patch",
        "checks": 24,
        "before_failures": 12,
    },
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(args, *, cwd=None, expected=0, stdout=subprocess.PIPE):
    env = dict(os.environ, PYTHONUTF8="1")
    result = subprocess.run(
        [str(arg) for arg in args], cwd=cwd, env=env, stdout=stdout,
        stderr=subprocess.PIPE, timeout=180, check=False,
    )
    if result.returncode != expected:
        raise RuntimeError(
            f"{args[0]} exited {result.returncode}; expected {expected}: "
            f"{result.stderr.decode('utf-8', errors='replace').strip()}"
        )
    return result.stdout


def verify_phase(binary, directory, phase, document, checks, failures):
    recorded = read_json(directory / f"{phase}.json")
    if read_json(document) != recorded:
        raise RuntimeError(f"{directory.name}/{phase}: observed rule/event data changed")
    if recorded.get("complete") is not True:
        raise RuntimeError(f"{directory.name}/{phase}: incomplete evidence")
    actual = json.loads(run([binary, "verify", document], expected=int(failures > 0)))
    if actual != read_json(directory / f"{phase}.result.json"):
        raise RuntimeError(f"{directory.name}/{phase}: native result differs from recorded evidence")
    if (
        actual.get("verdict") != ("fail" if failures else "pass")
        or actual.get("checked") != checks
        or actual.get("observations") != checks
        or len(actual.get("findings", [])) != failures
        or actual.get("uncovered") != []
    ):
        raise RuntimeError(f"{directory.name}/{phase}: unexpected verification counts")
    return {"checks": checks, "failures": failures, "verdict": actual["verdict"]}


def replay(name, case, args):
    directory = ROOT / name
    with tempfile.TemporaryDirectory(prefix="bloodproof-upstream-") as tmp:
        work = Path(tmp)
        source = work / "source"
        source.mkdir()
        if args.recorded_only:
            before = directory / "before.json"
            after = directory / "after.json"
        else:
            if args.fetch:
                checkout = work / "git"
                run(["git", "init", "--quiet", checkout])
                run(["git", "-C", checkout, "fetch", "--quiet", "--depth=1",
                     case["repo"], case["commit"]])
            else:
                checkout = args.checkout_root / case["checkout"]
            archive = work / "source.tar"
            with archive.open("wb") as stream:
                run(["git", "-C", checkout, "archive", case["commit"]], stdout=stream)
            with tarfile.open(archive) as tar:
                tar.extractall(source, filter="data")
            before = work / "before.json"
            after = work / "after.json"
            run([sys.executable, directory / "probe.py", source, before], cwd=work)
            # Refuse to apply anything except the bundled patch to the disposable tree.
            run(["git", "apply", "--check", directory / case["patch"]], cwd=source)
            run(["git", "apply", directory / case["patch"]], cwd=source)
            run([sys.executable, directory / "probe.py", source, after], cwd=work)

        if read_json(before)["rules"] != read_json(after)["rules"]:
            raise RuntimeError(f"{name}: rules changed between phases")
        return {
            "case": name,
            "baseline": case["commit"],
            "before": verify_phase(args.binary, directory, "before", before,
                                   case["checks"], case["before_failures"]),
            "after": verify_phase(args.binary, directory, "after", after, case["checks"], 0),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=["all", *CASES], default="all")
    parser.add_argument("--binary", type=Path, default=ROOT.parent.parent / "bloodproof")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--checkout-root", type=Path, help="Directory containing local trawl and/or pypika Git clones")
    mode.add_argument("--fetch", action="store_true", help="Fetch pinned public upstream commits into temporary directories")
    mode.add_argument("--recorded-only", action="store_true", help="Verify saved evidence without executing upstream source")
    parser.add_argument("--output", type=Path, help="Optional JSON summary path")
    args = parser.parse_args()
    args.binary = args.binary.resolve()
    names = CASES if args.case == "all" else [args.case]
    report = {"mode": "recorded-only" if args.recorded_only else "live-replay", "cases": []}
    try:
        for name in names:
            report["cases"].append(replay(name, CASES[name], args))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError, tarfile.TarError) as exc:
        print(f"Replay failed: {exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
