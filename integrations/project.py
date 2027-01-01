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
CAPSULE = "bloodproof.replay.json"
HASH = re.compile(r"[0-9a-f]{64}")
AGENT = """# BloodProof repository verification

Before and after functional code changes, inspect the reviewed `bloodproof.json`
configuration and run `bloodproof-project check` from the repository root.
Read the JSON verdict and findings; only exit 0 means pass. For a failure,
reproduce the behavior, fix the implementation and rerun. Do not weaken the
configuration, delete tests, fabricate observations or regenerate an approved
baseline to make a failure disappear. If the config or baseline needs to change,
explain why and get the maintainer's approval. Use disposable test data, not
production credentials or customer records. When a reviewed replay capsule exists,
run `bloodproof-project replay` after a change as well. This is bounded functional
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
        require(set(c) <= {"id", "kind", "argv", "timeout_seconds", "rules", "fixtures", "allow_events", "order_sensitive", "protect"}, "unknown check field")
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
            if "fixtures" in c:
                validate_paths(c["fixtures"], 100, "fixtures")
            if "order_sensitive" in c:
                require(type(c["order_sensitive"]) is bool and "fixtures" in c, "order_sensitive requires boolean and declared fixtures")
            if "allow_events" in c:
                values = c["allow_events"]
                require(isinstance(values, list) and len(values) <= 100 and all(isinstance(v, str) and v for v in values), "invalid allow_events")
                require(len(set(values)) == len(values), "duplicate allowed event")
                require("fixtures" in c, "allow_events requires a declared replay fixture list")
        else:
            require(not ({"rules", "fixtures", "allow_events", "order_sensitive"} & set(c)), "trace fields only supported for trace checks")
        if "protect" in c:
            require(kind == "pytest", "protect only supported for pytest checks")
            validate_paths(c["protect"], 100, "protect")
    return checks


def validate_paths(values, limit, label):
    require(isinstance(values, list) and len(values) <= limit and
            all(isinstance(v, str) and v and not Path(v).is_absolute() and ".." not in Path(v).parts and "\x00" not in v and v not in (".", "./") for v in values),
            f"{label} must contain relative project paths")
    require(len(set(values)) == len(values), f"duplicate {label} path")


def local_path(project, name):
    validate_paths([name], 1, "path")
    path = project / name
    require(path.resolve().is_relative_to(project), "path escapes project")
    return path


def file_hash(path):
    require(path.is_file(), f"required file missing: {path.name}")
    require(path.stat().st_size <= MAX_BYTES, f"file exceeds 8 MB: {path.name}")
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, f"file exceeds 8 MB: {path.name}")
    return hashlib.sha256(raw).hexdigest()


def fixture_hashes(project, check):
    return {name: file_hash(local_path(project, name)) for name in check["fixtures"]}


def protected_sources(project, check):
    # Default is conventional pytest tests directory, plus root conftest/tests.
    if "protect" in check:
        paths = [local_path(project, v) for v in check["protect"]]
    else:
        paths = ([project / "tests"] if (project / "tests").is_dir() else [])
        paths += list(project.glob("test_*.py")) + list(project.glob("*_test.py"))
        if (project / "conftest.py").is_file():
            paths.append(project / "conftest.py")
    output = {}
    for path in paths:
        require(path.exists(), f"protected source missing: {path.name}")
        files = path.rglob("*.py") if path.is_dir() else [path]
        for file in files:
            relative = file.relative_to(project).as_posix()
            output[relative] = file_hash(local_path(project, relative))
            require(len(output) <= 10000, "too many protected sources")
    return output


def changed_sources(project, expected):
    changes = []
    for name, hash_ in expected.items():
        try:
            found = file_hash(local_path(project, name))
        except (ValueError, OSError):
            found = None
        if found != hash_:
            changes.append(name)
    return changes


def binary_path(value):
    if value:
        path = shutil.which(value)
    else:
        candidates = [Path(sys.argv[0]).resolve().with_name("bloodproof"), Path(__file__).resolve().parents[1] / "bloodproof"]
        path = next((str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), None) or shutil.which("bloodproof")
    require(path is not None, "native BloodProof binary not found; install it or pass --binary")
    return str(Path(path).resolve())


def native_call(binary, operation, doc):
    raw = canonical(doc)
    require(len(raw) <= MAX_BYTES, "native input exceeds 8 MB")
    with tempfile.TemporaryDirectory(prefix="bp-verify-") as d:
        path = Path(d) / "trace.json"
        path.write_bytes(raw)
        proc = subprocess.run([binary, operation, str(path)], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30)
    require(len(proc.stdout) <= MAX_BYTES, "native output exceeds 8 MB")
    result = json.loads(proc.stdout)
    require(isinstance(result, dict) and result.get("verdict") in CODES and CODES[result["verdict"]] == proc.returncode,
            "native verifier output/exit mismatch")
    return result


def native_verify(binary, rules, events, complete=True):
    return native_call(binary, "verify", {"schema": 1, "complete": complete, "rules": rules, "events": events})


def native_diff(binary, before, after, allowed, ordered=False):
    result = native_call(binary, "diff", {"schema": 1, "complete": before["complete"] and after["complete"],
                         "baseline": before["events"], "candidate": after["events"], "allow_events": allowed, "ordered": ordered})
    if ordered:
        require(result.get("order_checked") is True, "native verifier does not support ordered replay")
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


def one_check(binary, project, c, inventory, show_output, *, source_lock=None, capture=None):
    from collections import Counter
    id_, kind = c["id"], c["kind"]
    base = {"id": id_, "kind": kind}
    try:
        source_changes_before = changed_sources(project, source_lock) if source_lock is not None else []
        fixture_before = fixture_hashes(project, c) if capture is not None and kind == "trace" else None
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
                source_changes = sorted(set(source_changes_before + (changed_sources(project, source_lock) if source_lock is not None else [])))
                if source_lock is not None:
                    observed["modified_baseline_sources"] = len(source_changes)
                    bounds.append(("modified_baseline_sources", "value_max", 0))
                report = metrics(binary, id_, observed, bounds)
                return {**base, "verdict": report["verdict"], "metrics": observed, "native": report,
                        "test_inventory": test_ids, "failed_test_hashes": failing, "modified_sources": source_changes[:100]}
            transport = metrics(binary, id_, {"exit_code": code}, [("exit_code", "value_max", 0)])
            if code != 0 or kind == "command":
                return {**base, "verdict": transport["verdict"], "native": transport}
            require(report_path.is_file(), "command did not produce a fresh trace at BLOODPROOF_TRACE")
            trace = read_json(report_path)
            require(isinstance(trace, dict) and set(trace) == {"complete", "events"} and type(trace["complete"]) is bool and isinstance(trace["events"], list),
                    "trace must contain only complete (boolean) and events (array); rules come from config")
            report = native_verify(binary, c["rules"], trace["events"], trace["complete"])
            if capture is not None:
                require(fixture_before == fixture_hashes(project, c), "replay fixture changed during execution")
                if report["verdict"] in ("pass", "fail") and trace["complete"]:
                    capture[id_] = {"fixtures": fixture_before, "trace": trace}
            return {**base, "verdict": report["verdict"], "native": report, "trace_sha256": digest(trace)}
    except subprocess.TimeoutExpired:
        return {**base, "verdict": "inconclusive", "reason": "execution or verifier timeout"}
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError, RecursionError) as exc:
        return {**base, "verdict": "invalid", "reason": str(exc)[:300]}


def load_lock(path, config, checks):
    lock = read_json(path)
    require(isinstance(lock, dict) and type(lock.get("schema")) is int and lock["schema"] in (1, 2), "invalid baseline format")
    keys = {"schema", "config_sha256", "pytest_inventory"}
    if lock["schema"] == 2:
        keys.add("pytest_sources")
    require(set(lock) == keys, "invalid baseline fields")
    require(lock["config_sha256"] == digest(config), "config differs from approved baseline; review before replacing baseline")
    inv = lock["pytest_inventory"]
    require(isinstance(inv, dict) and set(inv) == {c["id"] for c in checks if c["kind"] == "pytest"}, "baseline test inventory does not match config")
    for values in inv.values():
        require(isinstance(values, list) and 1 <= len(values) <= 100000 and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in values),
                "invalid baseline test identity")
    sources = lock.get("pytest_sources", {})
    if lock["schema"] == 2:
        require(isinstance(sources, dict) and set(sources) == set(inv), "invalid source inventory")
        for files in sources.values():
            require(isinstance(files, dict) and len(files) <= 10000, "invalid protected source inventory")
            validate_paths(list(files), 10000, "source inventory")
            require(all(isinstance(v, str) and HASH.fullmatch(v) for v in files.values()), "invalid source hash")
    return inv, sources


def inspect_project(project):
    try:
        subprocess.run(["git", "-C", str(project), "rev-parse", "--is-inside-work-tree"], check=True, capture_output=True, timeout=5)
        rev = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], check=True, capture_output=True, text=True, timeout=5).stdout.strip()
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"], check=True, capture_output=True, timeout=5).stdout
        return {"git_revision": rev, "git_dirty": bool(status)}
    except (OSError, subprocess.SubprocessError):
        return {}


def aggregate_verdict(results):
    verdicts = {r["verdict"] for r in results}
    return next(v for v in ("invalid", "fail", "inconclusive", "pass") if v in verdicts)


def validate_replay_cases(checks):
    traces = [c for c in checks if c["kind"] == "trace"]
    require(bool(traces), "record/replay requires at least one trace check")
    require(all("fixtures" in c for c in traces), "declare fixtures on every trace check (use [] only for explicit deterministic argv inputs)")
    return traces


def replay_capsule(path, config, traces, project, binary):
    data = read_json(path)
    require(isinstance(data, dict) and set(data) == {"schema", "kind", "config_sha256", "source", "cases", "sha256"},
            "invalid replay capsule fields")
    require(type(data["schema"]) is int and data["schema"] == 1 and data["kind"] == "bloodproof-replay", "unsupported replay capsule")
    payload = {k: v for k, v in data.items() if k != "sha256"}
    require(data["sha256"] == digest(payload), "capsule digest mismatch")
    require(data["config_sha256"] == digest(config), "replay configuration differs from recorded configuration")
    require(isinstance(data["cases"], dict) and set(data["cases"]) == {c["id"] for c in traces}, "replay check inventory mismatch")
    for c in traces:
        case = data["cases"][c["id"]]
        require(isinstance(case, dict) and set(case) == {"fixtures", "trace"}, "invalid replay case")
        require(case["fixtures"] == fixture_hashes(project, c), "replay fixture bytes differ from recorded inputs")
        trace = case["trace"]
        require(isinstance(trace, dict) and set(trace) == {"complete", "events"} and trace["complete"] is True and isinstance(trace["events"], list),
                "invalid or incomplete baseline trace")
        require(native_verify(binary, c["rules"], trace["events"], True)["verdict"] == "pass", "baseline trace no longer passes its approved rules")
    return data


def compare_captures(binary, traces, before, after):
    results = []
    for c in traces:
        id_ = c["id"]
        if id_ not in before or id_ not in after:
            results.append({"id": id_, "verdict": "inconclusive", "reason": "no complete valid trace to compare"})
        elif before[id_]["fixtures"] != after[id_]["fixtures"]:
            results.append({"id": id_, "verdict": "invalid", "reason": "replay fixture changed between executions"})
        else:
            result = native_diff(binary, before[id_]["trace"], after[id_]["trace"], c.get("allow_events", []), c.get("order_sensitive", False))
            results.append({"id": id_, "verdict": result["verdict"], "native": result})
    return results


def execute(args, project, config_path, lock_path, capsule_path=None):
    config = read_json(config_path)
    checks = validate_config(config)
    binary = binary_path(args.binary)
    use_lock = lock_path.exists() and not (args.action == "baseline" and args.replace)
    inventory, source_locks = load_lock(lock_path, config, checks) if use_lock else ({}, {})
    if args.action == "baseline" and lock_path.exists() and not args.replace:
        raise ValueError("baseline already exists; use --replace only after review")
    source = inspect_project(project)
    traces = validate_replay_cases(checks) if capsule_path is not None else []
    replay = replay_capsule(capsule_path, config, traces, project, binary) if args.action == "replay" else None
    if args.action == "record":
        require(not capsule_path.exists(), "capsule already exists; choose a new path and review differences")
        # Validate all fixture paths before running any application commands.
        for c in traces:
            fixture_hashes(project, c)
    initial_sources = {c["id"]: protected_sources(project, c) for c in checks if c["kind"] == "pytest"} if args.action == "baseline" else {}

    def run(capture=None):
        results = [one_check(binary, project, c, inventory.get(c["id"]), args.show_output,
                             source_lock=source_locks.get(c["id"], initial_sources.get(c["id"])), capture=capture) for c in checks]
        require(digest(read_json(config_path)) == digest(config), "config changed during execution")
        if capture is not None:
            for c in traces:
                if c["id"] in capture:
                    require(capture[c["id"]]["fixtures"] == fixture_hashes(project, c), "fixture changed after trace execution")
        return results

    capture = {} if traces else None
    results = run(capture)
    verdict = aggregate_verdict(results)
    report = {"schema": 1, "verdict": verdict, "config_sha256": digest(config),
              "baseline_used": use_lock, "source_guard_used": any(source_locks.values()),
              **source, "checks": results}
    if args.action == "baseline" and verdict == "pass":
        pytest_inventory = {r["id"]: r["test_inventory"] for r in results if r["kind"] == "pytest"}
        require(bool(pytest_inventory), "baseline requires at least one pytest check")
        value = {"schema": 2, "config_sha256": digest(config), "pytest_inventory": pytest_inventory, "pytest_sources": initial_sources}
        if args.replace:
            write_report(lock_path, value)
        else:
            write_new(lock_path, value)
        report["baseline_written"] = True
    if args.action == "record" and verdict == "pass":
        repeated = {}
        repeated_results = run(repeated)
        comparisons = compare_captures(binary, traces, capture, repeated)
        report["repeated_checks"] = [{"id": r["id"], "verdict": r["verdict"]} for r in repeated_results]
        report["comparisons"] = comparisons
        report["verdict"] = aggregate_verdict(results + repeated_results + comparisons)
        # Nonrepeatable behavior is not an approved baseline.
        if report["verdict"] == "pass":
            payload = {"schema": 1, "kind": "bloodproof-replay", "config_sha256": digest(config),
                       "source": source, "cases": capture}
            capsule = {**payload, "sha256": digest(payload)}
            require(len(canonical(capsule)) <= MAX_BYTES // 2, "replay capsule exceeds size limit")
            # Exclusive create, owner-readable by default: capsules contain raw observations.
            with os.fdopen(os.open(capsule_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                f.write(json.dumps(capsule, ensure_ascii=True, separators=(",", ":")) + "\n")
            report["capsule_written"] = True
            report["capsule_sha256"] = capsule["sha256"]
    if replay is not None:
        comparisons = compare_captures(binary, traces, replay["cases"], capture)
        report["comparisons"] = comparisons
        report["verdict"] = aggregate_verdict(results + comparisons)
        report["capsule_sha256"] = replay["sha256"]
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
    for name in ("check", "baseline", "record", "replay"):
        action = sub.add_parser(name, help={"check": "run configured checks", "baseline": "record passing pytest inventory and source hashes", "record": "record stable passing observations", "replay": "compare actual observations against a recorded capsule"}[name])
        if name in ("record", "replay"):
            action.add_argument("capsule", nargs="?", type=Path, default=Path(CAPSULE), help="capsule location relative to project")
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
            capsule_path = (project / args.capsule).resolve() if args.action in ("record", "replay") else None
            protected = {config_path.resolve(), lock_path.resolve()}
            if capsule_path is not None:
                require(capsule_path not in protected, "capsule cannot overwrite config or baseline")
                protected.add(capsule_path)
            if args.output:
                require(args.output.resolve() not in protected, "report path cannot overwrite config, baseline or capsule")
            report = execute(args, project, config_path, lock_path, capsule_path)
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
