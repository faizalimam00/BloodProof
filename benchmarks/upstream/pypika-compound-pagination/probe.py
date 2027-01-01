"""Compare generated PyPika compound queries with hand-written SQL on SQLite."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("checkout", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
sys.path.insert(0, str(args.checkout.resolve()))
from pypika import SQLLiteQuery, Table  # noqa: E402

left, right = Table("current_rows"), Table("archive_rows")
ops = (
    ("union", "UNION"),
    ("union_all", "UNION ALL"),
    ("intersect", "INTERSECT"),
    ("except_of", "EXCEPT"),
)
cases = (
    ("offset", None, 1),
    ("past-end", None, 10),
    ("zero-offset", None, 0),
    ("explicit-limit", 2, 1),
    ("zero-limit", 0, 1),
    ("clear-limit", None, 2),
)
rules, events, observations = [], [], []
with sqlite3.connect(":memory:") as db:
    db.executescript(
        "CREATE TABLE current_rows (id INTEGER);"
        "CREATE TABLE archive_rows (id INTEGER);"
        "INSERT INTO current_rows VALUES (1),(2),(3);"
        "INSERT INTO archive_rows VALUES (2),(3),(4);"
    )
    for method, sql_operator in ops:
        for label, limit, offset in cases:
            first = SQLLiteQuery.from_(left, wrap_set_operation_queries=False).select(left.id)
            second = SQLLiteQuery.from_(right, wrap_set_operation_queries=False).select(right.id)
            query = getattr(first, method)(second).orderby(left.id)
            if label == "clear-limit":
                query = query.limit(1).limit(None)
            elif limit is not None:
                query = query.limit(limit)
            query = query.offset(offset)
            oracle_sql = (
                f"SELECT id FROM current_rows {sql_operator} SELECT id FROM archive_rows "
                f"ORDER BY id LIMIT {limit if limit is not None else -1} OFFSET {offset}"
            )
            expected = db.execute(oracle_sql).fetchall()
            generated = str(query)
            error = None
            try:
                actual = db.execute(generated).fetchall()
            except sqlite3.OperationalError as exc:
                error, actual = str(exc), None
            name = f"{method}-{label}"
            rules.append({"id": name, "kind": "value_min", "event": name, "limit": 1})
            events.append({"name": name, "entity": name, "value": int(actual == expected)})
            observations.append(
                {
                    "case": name, "generated_sql": generated, "oracle_sql": oracle_sql,
                    "expected_rows": expected, "actual_rows": actual, "error": error,
                }
            )
args.output.write_text(json.dumps({"schema": 1, "complete": True, "rules": rules, "events": events}, indent=2) + "\n")
args.output.with_suffix(".observations.json").write_text(json.dumps(observations, indent=2) + "\n")
