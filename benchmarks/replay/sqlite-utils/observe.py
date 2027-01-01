"""Capture actual table rows from sqlite-utils; no expected verdict embedded."""
import json
import os
from pathlib import Path
from sqlite_utils import Database

fixture = json.loads(Path("fixtures.json").read_text())
db = Database(memory=True)
table = db.table("inventory")
try:
    table.insert_all(fixture["initial"], pk="id")
    table.upsert_all(fixture["updates"], pk="id")
    rows = sorted(table.rows, key=lambda row: row["id"])
    events = [{"name": "rows", "entity": "inventory", "value": len(rows)}]
    # Separate presence and value events; zero is used only when SQL NULL.
    for row in rows:
        for name in ("price", "stock"):
            value = row[name]
            events.append({"name": name + "_present", "entity": str(row["id"]), "value": int(value is not None)})
            events.append({"name": name, "entity": str(row["id"]), "value": value if value is not None else 0})
finally:
    db.close()
Path(os.environ["BLOODPROOF_TRACE"]).write_text(json.dumps({"complete": True, "events": events}))
