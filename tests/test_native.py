"""Run against a genuine built Blood executable (no mock)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bloodproof"
sys.path.insert(0, str(ROOT / "integrations/python"))
from bloodproof_trace import Trace

@unittest.skipUnless(BIN.is_file() and os.access(BIN, os.X_OK), "build native bloodproof first")
class NativeTests(unittest.TestCase):
    def verify(self, data):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "test.json"
            p.write_text(json.dumps(data))
            result = subprocess.run([str(BIN),"verify",str(p)],capture_output=True,text=True,timeout=10)
        return result.returncode,json.loads(result.stdout)

    def test_running_application_retry(self):
        # Execute an instrumented in-memory example service. The second charge
        # models a handler that lacks idempotency; no external payment is sent.
        trace = Trace()
        balance = 100
        for _ in range(2):
            balance -= 20
            trace.emit("charged", "order-1", 20)
        self.assertEqual(balance, 60)
        rules = [{"id":"once","kind":"at_most","event":"charged","limit":1}]
        code, report = self.verify(trace.document(rules,complete=True))
        self.assertEqual(code,1)
        self.assertEqual(report["findings"][0]["index"],1)

    def test_mcp_actual_verifier(self):
        proc = subprocess.Popen([sys.executable,str(ROOT/"integrations/mcp_server.py"),"--binary",str(BIN)],
                                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        data = json.loads((ROOT/"examples/duplicate-charge.json").read_text())
        requests = [
            {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}},
            {"jsonrpc":"2.0","method":"notifications/initialized"},
            {"jsonrpc":"2.0","id":2,"method":"tools/list"},
            {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"bloodproof_verify","arguments":{"input":data}}},
        ]
        out,err = proc.communicate("\n".join(map(json.dumps,requests))+"\n",timeout=15)
        self.assertEqual(proc.returncode,0,err)
        responses = [json.loads(s) for s in out.splitlines()]
        self.assertEqual(len(responses),3)
        self.assertEqual(len(responses[1]["result"]["tools"]),3)
        self.assertEqual(json.loads(responses[2]["result"]["content"][0]["text"])["verdict"],"fail")

    def test_partial_trace(self):
        d = json.loads((ROOT/"examples/valid-charge.json").read_text())
        d["complete"] = False
        code, report = self.verify(d)
        self.assertEqual((code,report["verdict"]),(3,"inconclusive"))

if __name__ == "__main__":
    unittest.main()
