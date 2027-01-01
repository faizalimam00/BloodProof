#!/usr/bin/env python3
"""Run real servers and a local HTTP service; compare measured business invariants.

Uses deterministic generated data or a selected public anonymized retail dataset.
Requires installed server binaries, and creates/destroys only disposable clusters.
"""
import argparse
import asyncio
import contextlib
import importlib.metadata
import hashlib
from decimal import Decimal, ROUND_HALF_UP
import zipfile
import json
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import httpx
import psycopg
import pymongo
import sqlalchemy
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import create_engine, text
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oss"))
from run import verify


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def run_server(command, log, ready):
    with log.open("w+") as output:
        child = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
        try:
            for _ in range(100):
                if child.poll() is not None:
                    raise RuntimeError(f"Server exited ({child.returncode}): {log.read_text()[-3000:]}")
                try:
                    if ready():
                        break
                except (OSError, psycopg.Error, pymongo.errors.PyMongoError):
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError(f"Server readiness timeout: {log.read_text()[-3000:]}")
            yield
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def pg_ready(dsn):
    with psycopg.connect(dsn, connect_timeout=1) as conn:
        return conn.execute("select 1").fetchone() == (1,)


def mongo_ready(uri):
    with pymongo.MongoClient(uri, serverSelectionTimeoutMS=300) as client:
        return client.admin.command("ping")["ok"] == 1


def fixture(count, seed):
    rng = random.Random(seed)
    return [(i, rng.randint(1, 32), rng.choice(("paid", "pending", "refunded")),
             rng.randint(1, 50000), rng.randint(1, 6)) for i in range(1, count + 1)]


def retail_fixture(path, count):
    """Select first eligible positive invoice lines, excluding all customer IDs."""
    import openpyxl
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    with zipfile.ZipFile(path) as archive, archive.open("Online Retail.xlsx") as data:
        # The XLSX reader requires a seekable input; ZipExtFile supports seek.
        book = openpyxl.load_workbook(data, read_only=True, data_only=True)
        try:
            records = book.active.values
            headings = next(records)
            columns = {name: i for i, name in enumerate(headings)}
            rows = []
            for row in records:
                invoice = str(row[columns["InvoiceNo"]])
                stock = str(row[columns["StockCode"]])
                quantity = row[columns["Quantity"]]
                price = row[columns["UnitPrice"]]
                if invoice.startswith("C") or not quantity or quantity <= 0 or not price or price <= 0:
                    continue
                # Stable stock-code buckets, not actual account or customer identifiers.
                bucket = int(hashlib.sha256(stock.encode()).hexdigest()[:8], 16) % 32 + 1
                minor_units = int((Decimal(str(price)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                rows.append((len(rows) + 1, bucket, "sale", minor_units, int(quantity)))
                if len(rows) == count:
                    break
        finally:
            book.close()
    if len(rows) != count:
        raise ValueError(f"Only {len(rows)} eligible retail rows found")
    return rows, {"kind": "UCI Online Retail public invoice lines", "source": "https://archive.ics.uci.edu/dataset/352/online+retail",
                  "archive_sha256": digest, "currency_unit": "GBP pence", "selection": "first positive non-cancelled lines; stock code hashed to 32 buckets; no customer IDs", "rows": len(rows)}


def reference(rows, qualifying_status):
    totals = defaultdict(lambda: [0, 0])
    for _, account, status, cents, qty in rows:
        if status == qualifying_status:
            totals[account][0] += 1
            totals[account][1] += cents * qty
    return sorted((account, *values) for account, values in totals.items())


def measurements(actual, expected):
    return {"groups": len(actual), "orders": sum(r[1] for r in actual),
            "total_minor_units": int(sum(r[2] for r in actual)),
            "different_groups": sum(a != b for a, b in zip(actual, expected)) + abs(len(actual) - len(expected))}


def expected_metrics(groups):
    return measurements(groups, groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="./bloodproof")
    parser.add_argument("--postgres-bin", type=Path, required=True)
    parser.add_argument("--postgres-share", type=Path)
    parser.add_argument("--mongod", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--retail-zip", type=Path, help="Public UCI Online Retail ZIP; optional alternative to generated fixture")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.rows <= 10000:
        parser.error("--rows must be 1..10000")
    binary = str(Path(args.binary).resolve())
    if args.retail_zip:
        rows, fixture_info = retail_fixture(args.retail_zip, args.rows)
        qualifying_status = "sale"
    else:
        rows = fixture(args.rows, args.seed)
        fixture_info = {"rows": len(rows), "seed": args.seed, "kind": "generated commerce transactions", "currency_unit": "test cents"}
        qualifying_status = "paid"
    expected = reference(rows, qualifying_status)
    results = []

    def record(project, case, actual, want):
        report, trace, elapsed = verify(binary, case, want, actual)
        result = {"project": project, "case": case, "report": report, "trace": trace,
                  "direct_assertion": "pass" if actual == want else "fail", "verification_ms": elapsed}
        results.append(result)
        print(f"{project:14} {case:26} {report['verdict']} {actual}", flush=True)

    with tempfile.TemporaryDirectory(prefix="bloodproof-live-") as d:
        root = Path(d)
        pgport, mongoport = free_port(), free_port()
        pgdata, mongodata = root / "pg", root / "mongo"
        mongodata.mkdir()
        pg = args.postgres_bin.resolve()
        init = [str(pg / "initdb"), "-D", str(pgdata), "-U", "bp", "--auth=trust", "--no-locale", "--encoding=UTF8"]
        if args.postgres_share:
            init += ["-L", str(args.postgres_share.resolve())]
        subprocess.run(init, capture_output=True, check=True, timeout=60)
        dsn = f"host=127.0.0.1 port={pgport} user=bp dbname=postgres"
        uri = f"mongodb://127.0.0.1:{mongoport}/"
        with run_server([str(pg / "postgres"), "-D", str(pgdata), "-h", "127.0.0.1", "-p", str(pgport),
                         "-c", "unix_socket_directories=", "-c", "shared_buffers=32MB"], root / "pg.log", lambda: pg_ready(dsn)),              run_server([str(args.mongod.resolve()), "--dbpath", str(mongodata), "--bind_ip", "127.0.0.1",
                         "--port", str(mongoport), "--nounixsocket"], root / "mongo.log", lambda: mongo_ready(uri)):
            sql = f"select account, count(*), sum(cents::bigint * qty) from orders where status='{qualifying_status}' group by account order by account"
            with psycopg.connect(dsn) as conn:
                pgversion = conn.execute("show server_version").fetchone()[0]
                conn.execute("create table orders(id integer primary key, account integer not null, status text not null, cents integer not null, qty integer not null)")
                conn.cursor().executemany("insert into orders values(%s,%s,%s,%s,%s)", rows)
                conn.commit()
                actual = conn.execute(sql).fetchall()
                record("PostgreSQL", "aggregate-reconciliation", measurements(actual, expected), expected_metrics(expected))
                conn.execute("create index orders_status on orders(status, account)")
                conn.execute("set enable_seqscan=off")
                record("PostgreSQL", "indexed-reconciliation", measurements(conn.execute(sql).fetchall(), expected), expected_metrics(expected))
                conn.rollback()
                conn.execute("update orders set cents=cents+100")
                conn.rollback()
                record("PostgreSQL", "rollback", measurements(conn.execute(sql).fetchall(), expected), expected_metrics(expected))
                conn.rollback()
                conn.execute("insert into orders values(%s,%s,%s,%s,%s) on conflict(id) do nothing", rows[0])
                record("PostgreSQL", "idempotent-insert", {"rows": conn.execute("select count(*) from orders").fetchone()[0]}, {"rows": len(rows)})
                conn.commit()
            engine = create_engine(f"postgresql+psycopg://bp@127.0.0.1:{pgport}/postgres")
            try:
                with engine.connect() as conn:
                    result = [tuple(r) for r in conn.execute(text(sql))]
                    record("SQLAlchemy", "query-roundtrip", measurements(result, expected), expected_metrics(expected))
                with engine.connect() as conn:
                    tx = conn.begin()
                    conn.execute(text("update orders set qty=qty+1"))
                    tx.rollback()
                    result = [tuple(r) for r in conn.execute(text(sql))]
                    record("SQLAlchemy", "transaction-rollback", measurements(result, expected), expected_metrics(expected))
            finally:
                engine.dispose()
            with pymongo.MongoClient(uri, serverSelectionTimeoutMS=2000) as client:
                mongoversion = client.server_info()["version"]
                collection = client.bloodproof.orders
                collection.insert_many([dict(zip(("_id", "account", "status", "cents", "qty"), row)) for row in rows])
                pipeline = [{"$match": {"status": qualifying_status}}, {"$group": {"_id": "$account", "count": {"$sum": 1},
                            "total": {"$sum": {"$multiply": ["$cents", "$qty"]}}}}, {"$sort": {"_id": 1}}]

                def aggregate(**kwargs):
                    return [(r["_id"], r["count"], r["total"]) for r in collection.aggregate(pipeline, **kwargs)]

                record("MongoDB", "aggregate-reconciliation", measurements(aggregate(), expected), expected_metrics(expected))
                collection.create_index([("status", 1), ("account", 1)])
                record("MongoDB", "indexed-reconciliation", measurements(aggregate(hint="status_1_account_1"), expected), expected_metrics(expected))
                collection.update_one({"_id": rows[0][0]}, {"$setOnInsert": {"account": 999}}, upsert=True)
                record("MongoDB", "idempotent-upsert", {"rows": collection.count_documents({})}, {"rows": len(rows)})
                results_before = aggregate()
                collection.update_one({"_id": rows[0][0]}, {"$set": {"status": rows[0][2]}})
                record("MongoDB", "unchanged-update", measurements(aggregate(), results_before), expected_metrics(results_before))

            class Order(BaseModel):
                id: int = Field(gt=0)
                account: int = Field(gt=0)
                status: str
                cents: int = Field(ge=0)
                qty: int = Field(gt=0)

            models = [Order(id=i, account=a, status=s, cents=c, qty=q) for i,a,s,c,q in rows]
            roundtrip = [Order.model_validate_json(model.model_dump_json()) for model in models]
            record("Pydantic", "json-roundtrip", {"rows": len(roundtrip), "different": sum(a != b for a,b in zip(models,roundtrip))},
                   {"rows": len(rows), "different": 0})
            rejects = 0
            for model in models[:min(100, len(models))]:
                try:
                    Order.model_validate({**model.model_dump(), "qty": 0})
                except ValidationError:
                    rejects += 1
            record("Pydantic", "invalid-quantity", {"rejected": rejects}, {"rejected": min(100, len(models))})

            async def orders(request):
                pairs = request.query_params.getlist("account")
                data = [r for r in expected if str(r[0]) in pairs]
                return JSONResponse({"rows": data})

            async def asgi():
                app = Starlette(routes=[Route("/orders", orders)])
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", trust_env=False) as client:
                    chosen = [str(x[0]) for x in expected[:5]]
                    p = await client.get("/orders", params=[("account", x) for x in chosen])
                    actual = [tuple(r) for r in p.json()["rows"]]
                    record("Starlette", "repeated-query-params", {**measurements(actual, expected[:5]), "status": p.status_code},
                           {**expected_metrics(expected[:5]), "status": 200})
            asyncio.run(asgi())

            class Echo(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass
                def do_POST(self):
                    payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    data = json.dumps({"rows": payload, "params": parse_qsl(urlsplit(self.path).query, keep_blank_values=True)}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with httpx.Client(trust_env=False, timeout=10) as client:
                    chosen = [("account", "1"), ("account", "2"), ("location", "Mumbai & Pune")]
                    payload = [m.model_dump() for m in models]
                    p = client.post(f"http://127.0.0.1:{server.server_port}/orders", params=chosen, json=payload)
                    parsed = p.json()
                    record("HTTPX", "loopback-json-roundtrip", {"status": p.status_code, "rows": len(parsed["rows"]),
                           "different_rows": sum(a != b for a,b in zip(payload,parsed["rows"])),
                           "different_params": int(parsed["params"] != [list(x) for x in chosen])},
                           {"status": 200, "rows": len(rows), "different_rows": 0, "different_params": 0})
            finally:
                server.shutdown()
                thread.join()
                server.server_close()
    versions = {"PostgreSQL": pgversion, "MongoDB": mongoversion}
    versions.update({p: importlib.metadata.version(p) for p in ("psycopg", "pymongo", "sqlalchemy", "pydantic", "starlette", "httpx")})
    report = {"versions": versions, "fixture": fixture_info,
              "checks": len(results), "passed": sum(r["report"]["verdict"] == "pass" for r in results),
              "results": results}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k:v for k,v in report.items() if k != "results"}, indent=2))
    return int(report["passed"] != report["checks"])


if __name__ == "__main__":
    raise SystemExit(main())
