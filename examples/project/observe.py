"""Example: observe real SQLite database effects with approved external rules."""
import json
import os
from pathlib import Path
import sqlite3

with sqlite3.connect(":memory:") as db:
    db.execute("create table charge (id text primary key, cents integer not null)")
    for _ in range(2):
        db.execute("insert into charge values (?, ?) on conflict(id) do nothing", ("order-1", 1200))
    count, total = db.execute("select count(*), sum(cents) from charge").fetchone()
events = [{"name": "charge_count", "entity": "order-1", "value": count},
          {"name": "charge_total", "entity": "order-1", "value": total}]
Path(os.environ["BLOODPROOF_TRACE"]).write_text(json.dumps({"complete": True, "events": events}))
