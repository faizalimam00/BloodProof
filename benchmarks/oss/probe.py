"""Black-box observations of real sqlite-utils, Ruff and Black releases.

No expected outcomes here: contracts live in run.py. Each probe is executed in
an isolated child process against an installed upstream version.
"""
import ast
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def sqlite_probe(case, root):
    from sqlite_utils import Database
    dbpath = root / "data.db"
    db = Database(str(dbpath))
    table = db.table("items")
    observations = {}
    if case == "mixed-upsert":
        table.insert_all([{"id": 1, "stock": 10, "price": 20}, {"id": 2, "stock": 30, "price": 40}], pk="id")
        table.upsert_all([{"id": 1, "stock": 11}, {"id": 2, "price": 41}], pk="id")
        for row in table.rows:
            observations[f"{row['id']}_stock"] = row["stock"] if row["stock"] is not None else -1
            observations[f"{row['id']}_price"] = row["price"] if row["price"] is not None else -1
    elif case == "required-upsert":
        table.insert({"id": 1, "sku": "SKU-1", "qty": 5}, pk="id", not_null={"sku"})
        error = 0
        try:
            table.upsert({"id": 1, "qty": 9})
        except sqlite3.IntegrityError:
            error = 1
        observations = {"integrity_errors": error, "qty": table.get(1)["qty"]}
    elif case == "conversion":
        table.upsert({"id": 1, "price": 7}, pk="id", conversions={"price": "? * 100"})
        table.upsert({"id": 1, "price": 8}, pk="id", conversions={"price": "? * 100"})
        observations = {"stored_cents": table.get(1)["price"]}
    elif case == "collation":
        db.execute("create table items (id integer primary key, label text collate nocase)")
        table.insert({"id": 1, "label": "Alpha"})
        table.transform(rename={"label": "title"})
        observations = {"matching_rows": db.execute("select count(*) from items where title = 'ALPHA'").fetchone()[0]}
    elif case == "null-analysis":
        table.insert_all([{"v": None}, {"v": None}, {"v": "x"}, {"v": "x"}])
        result = table.analyze_column("v")
        observations = {"null_count": result.num_null, "nulls_in_frequency": dict(result.most_common).get(None, 0)}
    elif case == "empty-truncate":
        table.insert({"id": 1, "name": "old"}, pk="id")
        table.insert_all([], truncate=True)
        observations = {"remaining_rows": table.count}
    elif case == "zero-limit":
        table.insert_all([{"id": 1}, {"id": 2}], pk="id")
        db.close()
        p = subprocess.run([sys.executable, "-S", "-m", "sqlite_utils", "rows", str(dbpath), "items", "--limit", "0"], capture_output=True, text=True, check=True)
        return {"returned_rows": len(json.loads(p.stdout))}
    elif case == "csv-newlines":
        db.close()
        p = subprocess.run([sys.executable, "-S", "-m", "sqlite_utils", "insert", str(dbpath), "items", "-", "--csv", "--no-detect-types"], input=b'id,note\r\n1,"first\r\nsecond"\r\n', capture_output=True, check=True)
        with sqlite3.connect(dbpath) as conn:
            value = conn.execute("select note from items").fetchone()[0]
        return {"carriage_returns": value.count("\r"), "line_feeds": value.count("\n")}
    elif case == "sqlite-smoke":
        table.insert({"id": 1, "value": 10}, pk="id")
        table.upsert({"id": 1, "value": 15})
        observations = {"rows": table.count, "value": table.get(1)["value"]}
    else:
        raise ValueError(case)
    db.close()
    return observations


def formatter_probe(case, root):
    if case.startswith("ruff"):
        cmd = [str(Path(os.environ["BP_PACKAGE_DIR"]) / "bin" / "ruff"), "format", "--isolated", "-"]
        # Issue 11724: zero-width control character on its own docstring line.
        source = "\n'''\n\x15\n\n'''" if case == "ruff-idempotence" else "x=  1\n"
    else:
        cmd = [sys.executable, "-S", "-m", "black", "--quiet", "-"]
        if case == "black-fmt-block":
            # Adapted from psf/black#4841.
            source = "[\n    (10, 20),\n    # # fmt: off\n    # (30,\n    # 40),\n    # # fmt: on\n    (50, 60),\n]\n"
        elif case == "black-fmt-skip":
            source = """class ClassWithAVeryLongName:
    A = 1
    B = 2
    C = 3

def check():
    if (
        'first' == 'first'
        and 'second' == 'second'
        and 1 in (
            ClassWithAVeryLongName.A,
            ClassWithAVeryLongName.B,
            ClassWithAVeryLongName.C, # fmt: skip
        ) # fmt: skip
    ):
        return True
    return False
"""
        else:
            source = "x=  1\n"
    first = subprocess.run(cmd, input=source, text=True, capture_output=True, cwd=root, timeout=20)
    second = subprocess.run(cmd, input=first.stdout, text=True, capture_output=True, cwd=root, timeout=20)
    valid = 0
    try:
        ast.parse(first.stdout)
        valid = int(bool(first.stdout.strip()))
    except SyntaxError:
        pass
    return {"first_exit": first.returncode, "second_exit": second.returncode,
            "valid_output": valid, "changed_on_second_pass": int(first.stdout != second.stdout)}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        case = sys.argv[1]
        result = formatter_probe(case, Path(temp)) if case.startswith(("ruff", "black")) else sqlite_probe(case, Path(temp))
        print(json.dumps(result, sort_keys=True))
