"""Explicit local test observation recorder; no tracing or network dependencies."""
import json
from pathlib import Path

class Trace:
    def __init__(self):
        self.events = []

    def emit(self, name: str, entity: str, value: int = 0):
        if not isinstance(name, str) or not name or not isinstance(entity, str) or not entity:
            raise ValueError("name and entity must be nonempty strings")
        if type(value) is not int or not -(2**63) <= value < 2**63:
            raise ValueError("value must fit a signed 64-bit integer")
        if len(self.events) >= 10000:
            raise ValueError("observation limit exceeded")
        self.events.append({"name": name, "entity": entity, "value": value})

    def document(self, rules, *, complete: bool):
        if type(complete) is not bool:
            raise ValueError("complete must be explicitly boolean")
        return {"schema": 1, "complete": complete, "rules": list(rules), "events": list(self.events)}

    def write(self, path, rules, *, complete: bool):
        Path(path).write_text(json.dumps(self.document(rules, complete=complete), ensure_ascii=True), encoding="utf-8")
