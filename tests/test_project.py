"""Project runner integration tests using the actual native Blood binary."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bloodproof"
RUNNER = ROOT / "integrations/project.py"
HAS_PYTEST = importlib.util.find_spec("pytest") is not None


@unittest.skipUnless(BIN.is_file() and os.access(BIN, os.X_OK), "build native BloodProof first")
class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)

    def cli(self, *args):
        env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
        p = subprocess.run([sys.executable, str(RUNNER), "--binary", str(BIN), "--project", str(self.project), *args],
                           capture_output=True, text=True, env=env, timeout=30)
        return p.returncode, json.loads(p.stdout)

    def config(self, *checks):
        (self.project / "bloodproof.json").write_text(json.dumps({"schema": 1, "checks": list(checks)}))

    def command(self, script, **kwargs):
        return {"id": "test", "kind": "command", "argv": [sys.executable, "-c", script], **kwargs}

    def trace_check(self, body, **kwargs):
        return {"id": "business", "kind": "trace", "argv": [sys.executable, "-c", body],
                "rules": [{"id": "balance", "kind": "value_min", "event": "balance", "limit": 0}], **kwargs}

    def trace_script(self, value, complete=True):
        return ("import json,os; from pathlib import Path; "
                f"Path(os.environ['BLOODPROOF_TRACE']).write_text(json.dumps({{'complete':{complete},"
                f"'events':[{{'name':'balance','entity':'a','value':{value}}}]}}))")

    def test_init_no_execution_and_preserve_existing(self):
        path = self.project / "AGENTS.md"
        path.write_text("KEEP ME")
        code, result = self.cli("init", "--profile", "command", "--", sys.executable, "-c", "raise SystemExit(1)")
        self.assertEqual(code, 0)
        self.assertEqual(path.read_text(), "KEEP ME")
        self.assertTrue(result["existing_agent_file_preserved"])
        original = (self.project / "bloodproof.json").read_bytes()
        self.assertEqual(self.cli("init", "--profile", "command", "--", "echo", "bad")[0], 2)
        self.assertEqual((self.project / "bloodproof.json").read_bytes(), original)

    def test_command_success_and_failure(self):
        self.config(self.command("print('hello')"))
        code, report = self.cli("check")
        self.assertEqual((code, report["verdict"]), (0, "pass"))
        self.assertEqual(report["checks"][0]["native"]["verdict"], "pass")
        self.config(self.command("raise SystemExit(7)"))
        code, report = self.cli("check")
        self.assertEqual((code, report["verdict"]), (1, "fail"))

    def test_trace_pass_fail_and_incomplete(self):
        for value, complete, expected in ((1, True, 0), (-1, True, 1), (1, False, 3)):
            self.config(self.trace_check(self.trace_script(value, complete)))
            code, result = self.cli("check")
            self.assertEqual(code, expected)
            self.assertEqual(result["checks"][0]["native"]["verdict"], result["verdict"])

    def test_missing_trace_and_rule_injection(self):
        self.config(self.trace_check("pass"))
        self.assertEqual(self.cli("check")[0], 2)
        self.config(self.trace_check("import os,json; from pathlib import Path; Path(os.environ['BLOODPROOF_TRACE']).write_text(json.dumps({'complete':True,'events':[],'rules':[]}))"))
        self.assertEqual(self.cli("check")[0], 2)

    def test_timeout_not_pass(self):
        self.config(self.command("import time; time.sleep(4)", timeout_seconds=1))
        self.assertEqual(self.cli("check")[0], 3)

    def test_no_report_overwrite_config(self):
        self.config(self.command("pass"))
        path = self.project / "bloodproof.json"
        original = path.read_bytes()
        self.assertEqual(self.cli("check", "--output", str(path))[0], 2)
        self.assertEqual(path.read_bytes(), original)

    def test_bad_rules_preflight_before_command(self):
        c = self.trace_check("from pathlib import Path; Path('executed').touch()")
        c["rules"][0]["kind"] = "not-a-rule"
        self.config(c)
        self.assertEqual(self.cli("check")[0], 2)
        self.assertFalse((self.project / "executed").exists())

    @unittest.skipUnless(HAS_PYTEST, "pytest not installed")
    def test_pytest_baseline_detects_removed_or_skipped_test(self):
        (self.project / "tests").mkdir()
        t = self.project / "tests/test_app.py"
        t.write_text("def test_one(): assert True\ndef test_two(): assert True\n")
        code, result = self.cli("init", "--profile", "pytest", "--", sys.executable, "-m", "pytest", "tests", "-q")
        self.assertEqual(code, 0)
        self.assertEqual(self.cli("baseline")[0], 0)
        lock = self.project / "bloodproof.lock.json"
        old = lock.read_bytes()
        self.assertEqual(self.cli("baseline")[0], 2)
        self.assertEqual(old, lock.read_bytes())
        code, result = self.cli("check")
        self.assertEqual(code, 0)
        t.write_text("def test_one(): assert True\n")
        code, result = self.cli("check")
        self.assertEqual(code, 1)
        self.assertEqual(result["checks"][0]["metrics"]["missing_baseline_tests"], 1)
        t.write_text("import pytest\ndef test_one(): assert True\n@pytest.mark.skip\ndef test_two(): assert True\n")
        self.assertEqual(self.cli("check")[0], 1)
        t.write_text("def test_one(): assert False\ndef test_two(): assert True\n")
        self.assertEqual(self.cli("check")[0], 1)
        # A changed configuration cannot silently reuse the approved baseline.
        cfg = self.project / "bloodproof.json"
        value = json.loads(cfg.read_text())
        value["checks"][0]["timeout_seconds"] = 200
        cfg.write_text(json.dumps(value))
        self.assertEqual(self.cli("check")[0], 2)

    @unittest.skipUnless(HAS_PYTEST, "pytest not installed")
    def test_pytest_all_skipped_and_zero_tests(self):
        (self.project / "test.py").write_text("import pytest\n@pytest.mark.skip\ndef test_one(): pass\n")
        self.config({"id": "tests", "kind": "pytest", "argv": [sys.executable, "-m", "pytest", "test.py", "-q"]})
        self.assertEqual(self.cli("check")[0], 3)
        (self.project / "test.py").write_text("# no tests\n")
        self.assertEqual(self.cli("check")[0], 3)


if __name__ == "__main__":
    unittest.main()
