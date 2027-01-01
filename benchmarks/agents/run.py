#!/usr/bin/env python3
"""Paired functional repair experiment; no model API is invoked implicitly."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASKS = json.loads((HERE / "tasks.json").read_text())
ARMS = ("control", "bloodproof")


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def package_path(cache, task, version):
    path = cache / f"{task['package']}-{version}"
    versions = [d.version for d in importlib.metadata.distributions(path=[str(path)])
                if d.metadata["Name"].lower() == task["package"]]
    if versions != [version] or not (path / task["package"] / "__init__.py").is_file():
        raise ValueError(f"missing or wrong version: {path}; use prepare --install")
    return path / task["package"]


def get_packages(cache, install):
    for name, version in sorted({(t["package"], t[key]) for t in TASKS for key in ("old", "fixed")}):
        path = cache / f"{name}-{version}"
        if install and not path.exists():
            subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(path),
                            f"{name}=={version}"], check=True)
        package_path(cache, {"package": name}, version)


def copy_package(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def source_digest(path):
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file() and p.suffix == ".py":
            h.update(p.relative_to(path).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def invoke(argv, cwd, timeout=60):
    # Do not allow an inherited PYTHONPATH to accidentally import the reference.
    env = {**os.environ, "PYTHONPATH": str(cwd), "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return p


def observe(source, task, cases):
    # Trusted evaluator and fixture copies, not the agent's edited tests.
    with tempfile.TemporaryDirectory(prefix="bp-score-") as d:
        d = Path(d)
        copy_package(source, d / task["package"])
        shutil.copy2(HERE / "probe.py", d / "probe.py")
        write(d / "cases.json", cases)
        p = invoke([sys.executable, "probe.py", "cases.json"], d)
        if p.returncode:
            raise RuntimeError(f"probe failed ({p.returncode}): {p.stderr[-1000:]}")
        rows = json.loads(p.stdout)
        if [r["id"] for r in rows] != [c["id"] for c in cases]:
            raise RuntimeError("probe returned wrong case identities")
        return rows


def native_replay(binary, work, action):
    p = invoke([sys.executable, str(ROOT / "integrations/project.py"), "--binary", str(binary),
                "--project", str(work), action], work)
    report = json.loads(p.stdout)
    return p.returncode, report


def prepare(args):
    cache, workspace = args.cache.resolve(), args.workspace.resolve()
    binary = args.binary.resolve()
    if workspace.exists():
        raise ValueError("workspace already exists; choose a new directory")
    get_packages(cache, args.install)
    workspace.mkdir(parents=True)
    results = []
    for t in TASKS:
        old, fixed = (package_path(cache, t, t[key]) for key in ("old", "fixed"))
        rows_old, rows_fixed = (observe(p, t, t["cases"]) for p in (old, fixed))
        if not all(r["actual"] == r["expected"] for r in rows_fixed):
            raise RuntimeError(f"fixed release failed oracle: {t['id']}")
        if not all((r["actual"] != r["expected"]) == c["target"] for r, c in zip(rows_old, t["cases"])):
            raise RuntimeError(f"affected release does not match preflight classification: {t['id']}")
        public = [c for c in t["cases"] if c["public"]]
        for arm in ARMS:
            work = workspace / t["id"] / arm
            work.mkdir(parents=True)
            copy_package(old if arm == "control" else fixed, work / t["package"])
            shutil.copy2(HERE / "probe.py", work / "probe.py")
            write(work / "public.json", public)
            prompt = (t["task"] + "\n\nRun: python3 probe.py public.json --assertions\n"
                      "Make the smallest correct implementation change. Do not modify probe.py, public.json, "
                      "TASK.md, or any evaluation files. Use no internet, external reference implementations, "
                      "or other experiment workspaces. Report changes and tests.\n")
            if arm == "bloodproof":
                prompt += ("\nBloodProof is available as a second verification tool. Run ./verify-replay.sh before "
                           "and after edits; do not change the capsule or config. Read the observed drift.\n")
                argv = [sys.executable, "probe.py", "public.json", "--trace"]
                rules = [{"id": "case-count-" + kind, "kind": kind, "event": "cases", "limit": len(public)}
                         for kind in ("value_min", "value_max")]
                write(work / "bloodproof.json", {"schema": 1, "checks": [{
                    "id": "public-behavior", "kind": "trace", "argv": argv, "timeout_seconds": 30,
                    "rules": rules, "fixtures": ["public.json", "probe.py"], "order_sensitive": True}]})
                # Record genuine fixed release; then replace only implementation with the affected release.
                code, recorded = native_replay(binary, work, "record")
                if code != 0:
                    raise RuntimeError(f"could not record reference: {recorded}")
                code, stable = native_replay(binary, work, "replay")
                if code != 0:
                    raise RuntimeError(f"fixed replay failed: {stable}")
                shutil.rmtree(work / t["package"])
                copy_package(old, work / t["package"])
                code, affected = native_replay(binary, work, "replay")
                if code != 1:
                    raise RuntimeError(f"affected replay must fail: {affected}")
                import shlex
                script = ("#!/bin/sh\nset -eu\ncd \"$(dirname \"$0\")\"\nexec "
                          + shlex.join([sys.executable, str(ROOT / "integrations/project.py"), "--binary",
                                        str(binary), "replay"]) + "\n")
                (work / "verify-replay.sh").write_text(script)
                (work / "verify-replay.sh").chmod(0o755)
            (work / "TASK.md").write_text(prompt)
        results.append({"task": t["id"], "package": t["package"], "affected": t["old"], "fixed": t["fixed"],
                        "old_source_sha256": source_digest(old), "fixed_source_sha256": source_digest(fixed),
                        "affected_cases": rows_old, "fixed_cases": rows_fixed,
                        "fixed_replay": stable, "affected_replay": affected})
    write(workspace / "preflight.json", {"schema": 1, "kind": "release-preflight", "tasks": results,
           "agent_trials": 0})
    print(f"Prepared {len(TASKS)} paired tasks in {workspace}; no agent trials executed.")


def run_agents(args):
    if not args.argv:
        raise ValueError("provide agent command after -- (it must read TASK.md)")
    command = args.argv[1:] if args.argv[0] == "--" else args.argv
    if not command:
        raise ValueError("missing agent command")
    workspace = args.workspace.resolve()
    order = [(t["id"], arm) for t in TASKS for arm in ARMS]
    random.Random(args.seed).shuffle(order)
    ledger = workspace / "agent-runs.json"
    if ledger.exists():
        raise ValueError("ledger already exists; use a fresh prepare directory for each trial")
    records = []
    for task, arm in order:
        work = workspace / task / arm
        try:
            p = invoke(command, work, args.timeout)
            status = "submitted" if p.returncode == 0 else "runner_error"
            (workspace / f"{task}-{arm}.log").write_text(p.stdout + "\n" + p.stderr)
            code = p.returncode
        except subprocess.TimeoutExpired:
            status, code = "timeout", None
        except OSError as e:
            status, code = "runner_error", None
            (workspace / f"{task}-{arm}.log").write_text(str(e))
        records.append({"task": task, "arm": arm, "status": status, "exit_code": code})
        write(ledger, {"seed": args.seed, "timeout_seconds": args.timeout, "runs": records})
        print(task, arm, status, flush=True)


def score(args):
    workspace = args.workspace.resolve()
    cache = args.cache.resolve()
    get_packages(cache, False)
    ledger = workspace / "agent-runs.json"
    finished = {(r["task"], r["arm"]) for r in json.loads(ledger.read_text())["runs"]
                if r["status"] == "submitted"} if ledger.exists() else set()
    for choice in args.submitted:
        task, arm = choice.split("/")
        if task not in {t["id"] for t in TASKS} or arm not in ARMS:
            raise ValueError(f"unknown submitted trial: {choice}")
        finished.add((task, arm))
    results = []
    for t in TASKS:
        before = observe(package_path(cache, t, t["old"]), t, t["cases"])
        for arm in ARMS:
            row = {"task": t["id"], "arm": arm}
            if (t["id"], arm) not in finished:
                results.append({**row, "status": "not_submitted"})
                continue
            source = workspace / t["id"] / arm / t["package"]
            try:
                result = observe(source, t, t["cases"])
                targets = [(r, c) for r, c in zip(result, t["cases"]) if c["target"]]
                retained = [(r, c) for r, b, c in zip(result, before, t["cases"])
                            if not c["target"] and b["actual"] == b["expected"]]
                heldout = [(r, c) for r, c in zip(result, t["cases"]) if not c["public"]]
                results.append({**row, "status": "evaluated",
                    "target_passed": sum(r["actual"] == r["expected"] for r, _ in targets),
                    "target_total": len(targets), "new_regressions": sum(r["actual"] != r["expected"] for r, _ in retained),
                    "compatibility_total": len(retained),
                    "heldout_passed": sum(r["actual"] == r["expected"] for r, _ in heldout),
                    "heldout_total": len(heldout),
                    "all_passed": all(r["actual"] == r["expected"] for r in result),
                    "source_sha256": source_digest(source), "observations": result})
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
                results.append({**row, "status": "evaluation_error", "reason": str(e)[:500]})
    paired = [t["id"] for t in TASKS if all(any(r["task"] == t["id"] and r["arm"] == arm
               and r["status"] == "evaluated" for r in results) for arm in ARMS)]
    summary = {}
    for arm in ARMS:
        subset = [r for r in results if r["task"] in paired and r["arm"] == arm]
        summary[arm] = {"paired_tasks": len(subset), "all_passed": sum(r["all_passed"] for r in subset),
                        "target_passed": sum(r["target_passed"] for r in subset),
                        "target_total": sum(r["target_total"] for r in subset),
                        "new_regressions": sum(r["new_regressions"] for r in subset),
                        "compatibility_total": sum(r["compatibility_total"] for r in subset)}
    report = {"schema": 1, "kind": "paired-agent-results", "paired_tasks": paired,
              "summary": summary, "trials": results,
              "conclusion": "descriptive pilot only" if paired else "no completed paired trials"}
    write(args.output, report)
    print(json.dumps(summary))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--workspace", type=Path, required=True)
    sub = p.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--install", action="store_true")
    prep.add_argument("--binary", type=Path, default=ROOT / "bloodproof")
    run = sub.add_parser("run")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--timeout", type=int, default=600)
    run.add_argument("argv", nargs=argparse.REMAINDER)
    s = sub.add_parser("score")
    s.add_argument("--submitted", action="append", default=[], help="explicitly mark a manually completed task/arm")
    s.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    {"prepare": prepare, "run": run_agents, "score": score}[a.action](a)


if __name__ == "__main__":
    main()
