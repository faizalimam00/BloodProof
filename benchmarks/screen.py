#!/usr/bin/env python3
"""Deterministic screening suite of executed toy applications, not a market benchmark.

Ten seeds per category, one buggy and one repaired case for each = 100 executions.
The oracle and cases are fixed independently of the verifier. No model calls.
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

def run_case(case, i, buggy):
    # Execute small business operations and emit events at actual state mutations.
    events = []
    entity = f"case-{i}"
    def emit(name, value=0):
        events.append({"name": name, "entity": entity, "value": value})
    if case == "retry":
        charged = False
        for _ in range(2):
            if not charged or buggy:
                emit("charge", 10+i)
                charged = True
        rules = [{"id":"once","kind":"at_most","event":"charge","limit":1}]
    elif case == "authorization":
        authorized = not buggy
        if authorized:
            emit("authorized")
        if authorized or buggy:
            emit("write")
        rules = [{"id":"auth","kind":"requires_prior","event":"write","other":"authorized"}]
    elif case == "shipment":
        emit("paid")
        reserved = not buggy
        if reserved:
            emit("shipment")
        rules = [{"id":"fulfill","kind":"requires_after","event":"paid","other":"shipment"}]
    elif case == "balance":
        balance = i+5
        requested = balance+1 if buggy else balance-1
        balance -= requested
        emit("balance", balance)
        rules = [{"id":"nonnegative","kind":"value_min","event":"balance","limit":0}]
    elif case == "forbidden":
        # Lock policy implementation. A marker records each completed test
        # operation, so there is a covered positive rule when no writes occur.
        locked = True
        emit("checked")
        if not locked or buggy:
            emit("locked_write")
        rules = [{"id":"checked","kind":"at_most","event":"checked","limit":1},
                 {"id":"locked","kind":"forbid","event":"locked_write"}]
    return {"schema":1,"complete":True,"rules":rules,"events":events}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--binary",default="./bloodproof")
    args=p.parse_args()
    binary=str(Path(args.binary).resolve())
    totals={"buggy_detected":0,"buggy_total":0,"benign_failed":0,"benign_passed":0,"benign_inconclusive":0,"benign_total":0}
    timings=[]
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/"input.json"
        for kind in ("retry","authorization","shipment","balance","forbidden"):
            for i in range(10):
                for buggy in (False,True):
                    data=run_case(kind,i,buggy)
                    path.write_text(json.dumps(data))
                    start=time.perf_counter()
                    p=subprocess.run([binary,"verify",str(path)],capture_output=True,text=True,timeout=10)
                    timings.append((time.perf_counter()-start)*1000)
                    report=json.loads(p.stdout)
                    verdict=report["verdict"]
                    if buggy:
                        totals["buggy_total"]+=1
                        totals["buggy_detected"]+=verdict=="fail" and p.returncode==1
                    else:
                        totals["benign_total"]+=1
                        totals["benign_failed"]+=verdict in ("fail","invalid")
                        totals["benign_passed"]+=verdict=="pass"
                        totals["benign_inconclusive"]+=verdict=="inconclusive"
    print(json.dumps({**totals,"median_cli_ms":round(statistics.median(timings),3),
                      "scope":"five executed toy workflows, ten seeded values each; not independent real-world regressions"},indent=2))
    return 0 if totals["buggy_detected"]==totals["buggy_total"] and totals["benign_passed"]==totals["benign_total"] else 1

if __name__=="__main__":
    raise SystemExit(main())
