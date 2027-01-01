#!/usr/bin/env python3
"""Repository-level orchestration for BloodProof's native verifier.

Runs only explicitly configured local commands, without a shell. Does not
install dependencies, generate business rules, or execute commands over MCP.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

MAX_BYTES = 8_000_000
MAX_CHECKS = 32
CODES = {"pass": 0, "fail": 1, "invalid": 2, "inconclusive": 3}
CONFIG = "bloodproof.json"
LOCK = "bloodproof.lock.json"
AGENT = """# BloodProof repository verification

Before and after functional code changes, inspect the reviewed `bloodproof.json`
configuration and run `bloodproof-project check` from the repository root.
Read the JSON verdict and findings; only exit 0 means pass. For a failure,
reproduce the behavior, fix the implementation and rerun. Do not weaken the
configuration, delete tests, fabricate observations or regenerate an approved
baseline to make a failure disappear. If the config or baseline needs to change,
explain why and get the maintainer's approval. Use disposable test data, not
production credentials or customer records. This is bounded functional
verification, not a proof of all behavior.
"""


def unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def read_json(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("JSON file exceeds 8 MB")
    return json.loads(raw, object_pairs_hook=unique_pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def write_new(path, value):
    with path.open("x", encoding="utf-8") as f:
        f.write(json.dumps(value, indent=2, ensure_ascii=True) + "\n")


def write_report(path, value):
    # Write only at the user's explicitly requested path.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(json.dumps(value, indent=2, ensure_ascii=True) + "\n")
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_config(config):
    require(isinstance(config, dict) and set(config) == {"schema", "checks"} and type(config["schema"]) is int and config["schema"] == 1,
            "expected schema-1 config with checks")
    checks = config["checks"]
    require(isinstance(checks, list) and 1 <= len(checks) <= MAX_CHECKS, "expected 1..32 checks")
    ids = set()
    for c in checks:
        require(isinstance(c, dict), "check must be an object")
        require(set(c) <= {"id", "kind", "argv", "timeout_seconds", "rules"}, "unknown check field")
        id_ = c.get("id")
        require(isinstance(id_, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", id_) and id_ not in ids, "invalid or duplicate check id")
        ids.add(id_)
        kind = c.get("kind")
        require(kind in ("pytest", "command", "trace"), "unsupported check kind")
        argv = c.get("argv")
        require(isinstance(argv, list) and 1 <= len(argv) <= 128 and all(isinstance(a, str) and a and "\x00" not in a for a in argv), "argv must contain nonempty strings")
        timeout = c.get("timeout_seconds", 120)
        require(type(timeout) is int and 1 <= timeout <= 3600, "timeout must be 1..3600 seconds")
        if kind == "pytest":
            require(not any(a.startswith(("--junitxml", "--junit-xml")) for a in argv), "pytest report path is managed by BloodProof")
        if kind == "trace":
            require(isinstance(c.get("rules"), list) and 1 <= len(c["rules"]) <= 100, "trace check needs explicit rules")
        else:
            require("rules" not in c, "rules are only supported for trace checks")
    return checks


def binary_path(value):
    if value:
        path = shutil.which(value)
    else:
        candidates = [Path(sys.argv[0]).resolve().with_name("bloodproof"), Path(__file__).resolve().parents[1] / "bloodproof"]
        path = next((str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), None) or shutil.which("bloodproof")
    require(path is not None, "native BloodProof binary not found; install it or pass --binary")
    return str(Path(path).resolve())


def native_verify(binary, rules, events, complete=True):
    doc = {"schema": 1, "complete": complete, "rules": rules, "events": events}
    raw = canonical(doc)
    require(len(raw) <= MAX_BYTES, "native input exceeds 8 MB")
    with tempfile.TemporaryDirectory(prefix="bp-verify-") as d:
        path = Path(d) / "trace.json"
        path.write_bytes(raw)
        proc = subprocess.run([binary, "verify", str(path)], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30)
    require(len(proc.stdout) <= MAX_BYTES, "native output exceeds 8 MB")
    result = json.loads(proc.stdout)
    require(isinstance(result, dict) and result.get("verdict") in CODES and CODES[result["verdict"]] == proc.returncode,
            "native verifier output/exit mismatch")
    return result


def metric_rules(bounds):
    return [{"id": f"{name}-{'max' if kind == 'value_max' else 'min'}", "kind": kind,
             "event": name, "limit": value} for name, kind, value in bounds]


def metrics(binary, id_, observed, bounds):
    return native_verify(binary, metric_rules(bounds),
                         [{"name": name, "entity": id_, "value": value} for name, value in observed.items()])


def parse_junit(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "JUnit report exceeds 8 MB")
    # No DTD/entity expansion. Pytest uses plain XML.
    require(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(), "DTD not allowed in JUnit")
    root = ET.fromstring(raw)
    require(root.tag in ("testsuite", "testsuites"), "invalid JUnit root")
    test_ids = []
    failing = []
    counts = {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for t in root.iter("testcase"):
        counts["tests"] += 1
        ident = [t.get("classname", ""), t.get("name", ""), t.get("file", "")]
        require(bool(ident[1]), "JUnit testcase missing name")
        # Hash identities for the baseline, never save parameter values by default.
        test_hash = digest(ident)
        if t.find("error") is not None:
            test_ids.append(test_hash)
            counts["errors"] += 1
            failing.append(test_hash)
        elif t.find("failure") is not None:
            test_ids.append(test_hash)
            counts["failed"] += 1
            failing.append(test_hash)
        elif t.find("skipped") is not None:
            counts["skipped"] += 1
        else:
            test_ids.append(test_hash)
            counts["passed"] += 1
    return counts, sorted(test_ids), failing[:100]


def run_command(argv, project, env, timeout, show_output):
    start = time.monotonic()
    with tempfile.TemporaryFile() as output:
        proc = subprocess.Popen(argv, cwd=project, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.STDOUT, start_new_session=(os.name == "posix"))
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()
            proc.wait()
            raise
        finally:
            if show_output:
                output.seek(max(0, output.seek(0, os.SEEK_END) - 8192))
                print(output.read().decode("utf-8", errors="replace"), file=sys.stderr)
    return code, round((time.monotonic() - start) * 1000)


def one_check(binary, project, c, inventory, show_output):
    from collections import Counter
    id_, kind = c["id"], c["kind"]
    base = {"id": id_, "kind": kind}
    try:
        if kind == "trace":
            preflight = native_verify(binary, c["rules"], [], complete=False)
            require(preflight["verdict"] == "inconclusive", "native verifier rejected configured rules")
        with tempfile.TemporaryDirectory(prefix="bp-project-") as temporary:
            report_path = Path(temporary) / ("junit.xml" if kind == "pytest" else "trace.json")
            argv = list(c["argv"])
            env = os.environ.copy()
            # The child cannot accidentally reuse a stale external trace path.
            env.pop("BLOODPROOF_TRACE", None)
            if kind == "pytest":
                argv.append(f"--junitxml={report_path}")
            elif kind == "trace":
                env["BLOODPROOF_TRACE"] = str(report_path)
            code, ms = run_command(argv, project, env, c.get("timeout_seconds", 120), show_output)
            base.update({"exit_code": code, "duration_ms": ms})
            if code < 0:
                return {**base, "verdict": "inconclusive", "reason": "command terminated by signal"}
            # Pytest exit 1 is test failure; 2+ is collection/usage/no-test failure.
            if kind == "pytest":
                if code not in (0, 1):
                    return {**base, "verdict": "inconclusive", "reason": "pytest did not finish a normal test execution"}
                require(report_path.is_file(), "missing fresh JUnit report")
                counts, test_ids, failing = parse_junit(report_path)
                if counts["tests"] == 0 or (counts["passed"] == 0 and counts["failed"] == 0 and counts["errors"] == 0):
                    return {**base, "verdict": "inconclusive", "reason": "no executed, non-skipped tests", "metrics": counts}
                observed = {**counts, "exit_code": code}
                bounds = [("tests", "value_min", 1), ("passed", "value_min", 1), ("failed", "value_max", 0),
                          ("errors", "value_max", 0), ("exit_code", "value_max", 0)]
                if inventory is not None:
                    observed["missing_baseline_tests"] = sum((Counter(inventory) - Counter(test_ids)).values())
                    bounds.append(("missing_baseline_tests", "value_max", 0))
                report = metrics(binary, id_, observed, bounds)
                return {**base, "verdict": report["verdict"], "metrics": observed, "native": report,
                        "test_inventory": test_ids, "failed_test_hashes": failing}
            transport = metrics(binary, id_, {"exit_code": code}, [("exit_code", "value_max", 0)])
            if code != 0 or kind == "command":
                return {**base, "verdict": transport["verdict"], "native": transport}
            require(report_path.is_file(), "command did not produce a fresh trace at BLOODPROOF_TRACE")
            trace = read_json(report_path)
            require(isinstance(trace, dict) and set(trace) == {"complete", "events"} and type(trace["complete"]) is bool and isinstance(trace["events"], list),
                    "trace must contain only complete (boolean) and events (array); rules come from config")
            report = native_verify(binary, c["rules"], trace["events"], trace["complete"])
            return {**base, "verdict": report["verdict"], "native": report, "trace_sha256": digest(trace)}
    except subprocess.TimeoutExpired:
        return {**base, "verdict": "inconclusive", "reason": "execution or verifier timeout"}
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError, RecursionError) as exc:
        return {**base, "verdict": "invalid", "reason": str(exc)[:300]}


def load_lock(path, config, checks):
    lock = read_json(path)
    require(isinstance(lock, dict) and set(lock) == {"schema", "config_sha256", "pytest_inventory"} and type(lock["schema"]) is int and lock["schema"] == 1,
            "invalid baseline format")
    require(lock["config_sha256"] == digest(config), "config differs from approved baseline; review before replacing baseline")
    inv = lock["pytest_inventory"]
    require(isinstance(inv, dict) and set(inv) == {c["id"] for c in checks if c["kind"] == "pytest"}, "baseline test inventory does not match config")
    for values in inv.values():
        require(isinstance(values, list) and 1 <= len(values) <= 100000 and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in values),
                "invalid baseline test identity")
    return inv


def inspect_project(project):
    try:
        subprocess.run(["git", "-C", str(project), "rev-parse", "--is-inside-work-tree"], check=True, capture_output=True, timeout=5)
        rev = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], check=True, capture_output=True, text=True, timeout=5).stdout.strip()
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"], check=True, capture_output=True, timeout=5).stdout
        return {"git_revision": rev, "git_dirty": bool(status)}
    except (OSError, subprocess.SubprocessError):
        return {}


def execute(args, project, config_path, lock_path):
    config = read_json(config_path)
    checks = validate_config(config)
    binary = binary_path(args.binary)
    inventory = load_lock(lock_path, config, checks) if lock_path.exists() and not (args.action == "baseline" and args.replace) else {}
    if args.action == "baseline" and lock_path.exists() and not args.replace:
        raise ValueError("baseline already exists; use --replace only after review")
    # Capture revision before commands (test runs can produce artifacts).
    source = inspect_project(project)
    results = [one_check(binary, project, c, inventory.get(c["id"]), args.show_output) for c in checks]
    verdicts = {r["verdict"] for r in results}
    verdict = next(v for v in ("invalid", "fail", "inconclusive", "pass") if v in verdicts)
    report = {"schema": 1, "verdict": verdict, "config_sha256": digest(config),
              "baseline_used": bool(inventory) or (lock_path.exists() and args.action == "check"),
              **source, "checks": results}
    if args.action == "baseline" and verdict == "pass":
        pytest_inventory = {r["id"]: r["test_inventory"] for r in results if r["kind"] == "pytest"}
        require(bool(pytest_inventory), "baseline requires at least one pytest check")
        value = {"schema": 1, "config_sha256": digest(config), "pytest_inventory": pytest_inventory}
        if args.replace:
            write_report(lock_path, value)
        else:
            write_new(lock_path, value)
        report["baseline_written"] = True
    return report


def init_project(args, project, config_path):
    require(not config_path.exists(), f"{config_path.name} already exists; never overwriting")
    argv = list(args.argv)
    if argv and argv[0] == "--":
        argv.pop(0)
    profile = args.profile
    if profile == "auto":
        require(not argv, "explicit argv requires --profile")
        # Only detect existing tests; do not create or run them.
        python = (project / "tests").is_dir() and any((project / "tests").rglob("test_*.py"))
        npm = False
        if (project / "package.json").is_file():
            package = read_json(project / "package.json")
            scripts = package.get("scripts") if isinstance(package, dict) else None
            npm = isinstance(scripts, dict) and isinstance(scripts.get("test"), str)
        require(python != npm, "no unambiguous test suite found; choose --profile and optionally argv")
        profile = "pytest" if python else "command"
        if npm:
            argv = ["npm", "test"]
    if profile == "pytest" and not argv:
        argv = ["python3", "-m", "pytest"]
    require(bool(argv), "command profile needs explicit argv after --")
    config = {"schema": 1, "checks": [{"id": "tests", "kind": profile, "argv": argv, "timeout_seconds": 300}]}
    validate_config(config)
    write_new(config_path, config)
    agent_path = project / "AGENTS.md"
    created = False
    if not args.no_agent_file and not agent_path.exists():
        with agent_path.open("x", encoding="utf-8") as f:
            f.write(AGENT)
        created = True
    return {"schema": 1, "status": "initialized", "config": str(config_path),
            "agent_file_created": created, "existing_agent_file_preserved": not created and agent_path.exists(),
            "next": "Review bloodproof.json and run bloodproof-project check; baseline only after a passing run."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root")
    parser.add_argument("--binary", default=os.getenv("BLOODPROOF_BIN"))
    sub = parser.add_subparsers(dest="action", required=True)
    init = sub.add_parser("init", help="create configuration; no commands executed")
    init.add_argument("--profile", choices=("auto", "pytest", "command"), default="auto")
    init.add_argument("--no-agent-file", action="store_true")
    init.add_argument("argv", nargs=argparse.REMAINDER)
    for name in ("check", "baseline"):
        action = sub.add_parser(name, help="run configured checks" if name == "check" else "record passing pytest inventory")
        action.add_argument("--output", type=Path, help="optional JSON report path")
        action.add_argument("--show-output", action="store_true", help="show bounded command output on stderr (may contain local data)")
        if name == "baseline":
            action.add_argument("--replace", action="store_true", help="replace reviewed baseline")
    args = parser.parse_args()
    project = args.project.resolve()
    code = 2
    try:
        require(project.is_dir(), "project root is not a directory")
        config_path, lock_path = project / CONFIG, project / LOCK
        if args.action == "init":
            report = init_project(args, project, config_path)
            code = 0
        else:
            if args.output:
                require(args.output.resolve() not in {config_path.resolve(), lock_path.resolve()},
                        "report path cannot overwrite config or baseline")
            report = execute(args, project, config_path, lock_path)
            code = CODES[report["verdict"]]
            if args.output:
                write_report(args.output, report)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError) as exc:
        code = 2
        report = {"schema": 1, "verdict": "invalid", "reason": str(exc)[:300]}
    print(json.dumps(report, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
