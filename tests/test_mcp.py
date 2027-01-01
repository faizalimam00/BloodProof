import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integrations"))
import mcp_server as m

class TransportTests(unittest.TestCase):
    def test_initialize_and_discover(self):
        req = {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}}
        self.assertEqual(m.response("/bin/unused", req)["result"]["protocolVersion"], "2025-11-25")
        req["method"] = "tools/list"
        self.assertEqual(len(m.response("/bin/unused", req)["result"]["tools"]), 3)

    def test_notifications_are_silent(self):
        self.assertIsNone(m.response("/bin/unused", {"jsonrpc":"2.0","method":"notifications/initialized"}))

    @patch("mcp_server.subprocess.run")
    def test_failure_is_evidence_not_transport_error(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, b'{"verdict":"fail"}', b"")
        result = m.call_tool("/bin/unused", "bloodproof_verify", {"input":{"schema":1}})
        self.assertFalse(result["isError"])
        self.assertEqual(json.loads(result["content"][0]["text"])["verdict"], "fail")
        self.assertEqual(run.call_args.args[0][:2], ["/bin/unused", "verify"])

    def test_unknown_tool(self):
        with self.assertRaises(ValueError):
            m.call_tool("/bin/unused","shell", {"input":{}})

    @patch("mcp_server.subprocess.run")
    def test_report_mismatch(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, b'{"verdict":"fail"}', b"")
        with self.assertRaises(RuntimeError):
            m.call_tool("/bin/unused", "bloodproof_verify", {"input":{}})

if __name__ == "__main__":
    unittest.main()
