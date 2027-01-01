"""Record actual HTTPX QueryParams behavior on reviewed fixed inputs."""
import json
import os
from pathlib import Path
import httpx

cases = json.loads(Path("fixtures.json").read_text())
events = [{"name": "cases", "entity": "suite", "value": len(cases)}]
for i, fixture in enumerate(cases):
    params = httpx.QueryParams(fixture)
    entity = str(i)
    events.append({"name": "keys", "entity": entity, "value": len(params)})
    events.append({"name": "truth", "entity": entity, "value": int(bool(params))})
    errors = 0
    for operation in (lambda: list(params.items()), lambda: list(params.values()), lambda: dict(params)):
        try:
            operation()
        except IndexError:
            errors += 1
    events.append({"name": "mapping_errors", "entity": entity, "value": errors})
Path(os.environ["BLOODPROOF_TRACE"]).write_text(json.dumps({"complete": True, "events": events}))
