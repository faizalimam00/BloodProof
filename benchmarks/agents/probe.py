"""Execute real public APIs; outcome codes preserve bool type and exceptions."""
import argparse
import json
import os
from pathlib import Path


def observe(case):
    op = case["op"]
    if op == "flag":
        import click
        from click.testing import CliRunner

        options = dict(case["options"])
        if "type" in options:
            options["type"] = {"BOOL": click.BOOL, "bool": bool, "str": str}[options["type"]]
        observed = []

        @click.command()
        @click.option("--flag", **options)
        def cli(flag):
            observed.append(flag)

        result = CliRunner().invoke(cli, case["args"])
        if result.exit_code != 0 or len(observed) != 1:
            raise RuntimeError(f"Click command did not complete: {result.exit_code}")
        value = observed[0]
    elif op == "contains":
        from packaging.specifiers import Specifier, SpecifierSet
        from packaging.version import InvalidVersion
        cls = SpecifierSet if case["set"] else Specifier
        try:
            value = cls(case["specifier"]).contains(case["version"], **case.get("kwargs", {}))
        except InvalidVersion:
            return -1
    elif op == "marker":
        from packaging.markers import Marker
        from packaging.version import InvalidVersion
        try:
            value = Marker(case["marker"]).evaluate(case["environment"])
        except InvalidVersion:
            return -1
    else:
        raise ValueError(f"unknown operation: {op}")
    if value is False:
        return 0
    if value is True:
        return 1
    if value is None:
        return 2
    if type(value) is str and value in ("True", "False"):
        return {"True": 3, "False": 4}[value]
    raise ValueError(f"unexpected outcome type/value for {case['id']}: {value!r}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("fixture", type=Path)
    p.add_argument("--trace", action="store_true")
    p.add_argument("--assertions", action="store_true")
    a = p.parse_args()
    cases = json.loads(a.fixture.read_text())
    rows = [{"id": c["id"], "actual": observe(c), "expected": c["expected"]} for c in cases]
    if a.trace:
        events = [{"name": "cases", "entity": "suite", "value": len(rows)}]
        events.extend({"name": "outcome", "entity": r["id"], "value": r["actual"]} for r in rows)
        Path(os.environ["BLOODPROOF_TRACE"]).write_text(json.dumps({"complete": True, "events": events}))
    else:
        print(json.dumps(rows))
    return int(a.assertions and any(r["actual"] != r["expected"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
