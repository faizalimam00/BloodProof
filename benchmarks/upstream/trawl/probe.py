"""Independent verification of trawl issue #2; no pytest dependency."""
import argparse
import json
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("checkout", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
sys.path.insert(0, str(args.checkout.resolve() / "src"))
from trawl import run_commands  # noqa: E402

rules, events, observations = [], [], []
for code, limit in [(0, 0), (0, 2), (0, 6), (0, 8), (3, 2), (3, 6)]:
    label = f"exit{code}-limit{limit}"
    full = {"stdout": "abcéfg", "stderr": "xy"}
    script = f"import sys; sys.stdout.write({full['stdout']!r}); sys.stderr.write('xy'); sys.exit({code})"
    result = run_commands([[sys.executable, "-c", script]], capture_limit=limit).outcomes[0]
    value = result.value
    observations.append({"case": label, "ok": result.ok, "value": value})
    checks = {"exit": result.ok == (code == 0)}
    for stream, original in full.items():
        checks[f"{stream}-tail"] = value[stream] == (original[-limit:] if limit else "")
        checks[f"{stream}-length"] = value.get(f"{stream}_chars") == len(original)
        checks[f"{stream}-flag"] = value.get(f"{stream}_truncated") is (len(original) > limit)
    for check, passed in checks.items():
        name = f"{label}-{check}"
        rules.append({"id": name, "kind": "value_min", "event": name, "limit": 1})
        events.append({"name": name, "entity": label, "value": int(passed)})
args.output.write_text(json.dumps({"schema": 1, "complete": True, "rules": rules, "events": events}, indent=2)+"\n")
args.output.with_suffix(".observations.json").write_text(json.dumps(observations, indent=2)+"\n")
