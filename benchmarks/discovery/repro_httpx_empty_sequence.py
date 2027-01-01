"""Independent minimal reproduction: no BloodProof dependency."""
import httpx

q = httpx.QueryParams({"filter": []})
print("HTTPX", httpx.__version__)
print("wire", repr(str(q)))
print("multi_items", q.multi_items())
print("len", len(q))
print("contains", "filter" in q)
print("get", q.get("filter", "absent"))
print("items", list(q.items()))
assert not q
assert dict(q) == {}
