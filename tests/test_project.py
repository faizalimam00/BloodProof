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

    def test_replay_detects_change_that_passes_rules(self):
        producer = self.project / "observe.py"
        producer.write_text(self.trace_script(10))
        c = self.trace_check("pass", fixtures=[])
        c["argv"] = [sys.executable, "observe.py"]
        self.config(c)
        code, report = self.cli("record")
        self.assertEqual(code, 0)
        self.assertTrue(report["capsule_written"])
        capsule = self.project / "bloodproof.replay.json"
        original = capsule.read_bytes()
        self.assertEqual(self.cli("record")[0], 2)
        self.assertEqual(capsule.read_bytes(), original)
        self.assertEqual(self.cli("replay")[0], 0)
        producer.write_text(self.trace_script(11))
        self.assertEqual(self.cli("check")[0], 0)
        code, report = self.cli("replay")
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][0]["verdict"], "pass")
        self.assertEqual(report["comparisons"][0]["native"]["verdict"], "fail")
        self.assertEqual(report["comparisons"][0]["native"]["changes"][0]["value"], 10)

    def test_replay_fixture_and_capsule_change_rejected(self):
        fixture = self.project / "input.json"
        fixture.write_text("1")
        c = self.trace_check(self.trace_script(8), fixtures=["input.json"])
        self.config(c)
        self.assertEqual(self.cli("record")[0], 0)
        fixture.write_text("2")
        self.assertEqual(self.cli("replay")[0], 2)
        fixture.write_text("1")
        capsule = self.project / "bloodproof.replay.json"
        data = json.loads(capsule.read_text())
        data["cases"]["business"]["trace"]["events"][0]["value"] = 99
        capsule.write_text(json.dumps(data))
        self.assertEqual(self.cli("replay")[0], 2)

    def test_replay_refuses_unstable_capture(self):
        c = self.trace_check(
            "import os,json; from pathlib import Path; p=Path('counter'); n=int(p.read_text())+1 if p.exists() else 1; "
            "p.write_text(str(n)); Path(os.environ['BLOODPROOF_TRACE']).write_text(json.dumps({'complete':True,'events':[{'name':'balance','entity':'a','value':n}]}))",
            fixtures=[])
        self.config(c)
        code, report = self.cli("record")
        self.assertEqual(code, 1)
        self.assertFalse((self.project / "bloodproof.replay.json").exists())

    def test_replay_order_sensitive_and_approved_exclusion(self):
        producer = self.project / "observe.py"
        events = [{"name":"balance","entity":"a","value":1}, {"name":"balance","entity":"a","value":2}]
        def write_events(items):
            payload = json.dumps({"complete": True, "events": items})
            producer.write_text("import os; from pathlib import Path; Path(os.environ['BLOODPROOF_TRACE']).write_text(" + repr(payload) + ")")
        write_events(events)
        c = self.trace_check("pass", fixtures=[], order_sensitive=True, allow_events=["metric"])
        c["argv"] = [sys.executable, "observe.py"]
        self.config(c)
        self.assertEqual(self.cli("record")[0], 0)
        write_events(events + [{"name":"metric","entity":"a","value":99}])
        self.assertEqual(self.cli("replay")[0], 0)
        write_events(list(reversed(events)))
        code, report = self.cli("replay")
        self.assertEqual(code, 1)
        self.assertEqual(report["comparisons"][0]["native"]["first_order_mismatch"], 0)
        self.assertEqual(report["comparisons"][0]["native"]["changes"], [])

    def test_record_requires_fixture_declaration_and_complete_trace(self):
        self.config(self.trace_check(self.trace_script(1)))
        self.assertEqual(self.cli("record")[0], 2)
        self.config(self.trace_check(self.trace_script(1, False), fixtures=[]))
        self.assertEqual(self.cli("record")[0], 3)
        self.assertFalse((self.project / "bloodproof.replay.json").exists())

    def test_record_rejects_changed_fixture_during_execution(self):
        (self.project / "input.json").write_text("1")
        code = "from pathlib import Path; Path('input.json').write_text('2'); " + self.trace_script(1)
        self.config(self.trace_check(code, fixtures=["input.json"]))
        self.assertEqual(self.cli("record")[0], 2)
        self.assertFalse((self.project / "bloodproof.replay.json").exists())

    @unittest.skipUnless(HAS_PYTEST, "pytest not installed")
    def test_baseline_rejects_changed_assertion_with_same_identity(self):
        (self.project / "tests").mkdir()
        test = self.project / "tests/test_app.py"
        test.write_text("def test_one(): assert 1 + 1 == 2\n")
        self.config({"id": "tests", "kind": "pytest", "argv": [sys.executable, "-m", "pytest", "tests", "-q"]})
        self.assertEqual(self.cli("baseline")[0], 0)
        test.write_text("def test_one(): assert True\n")
        code, report = self.cli("check")
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][0]["metrics"]["missing_baseline_tests"], 0)
        self.assertEqual(report["checks"][0]["metrics"]["modified_baseline_sources"], 1)
        self.assertEqual(report["checks"][0]["metrics"]["exit_code"], 0)
        self.assertEqual(self.cli("baseline", "--replace")[0], 0)
        self.assertEqual(self.cli("check")[0], 0)

    @unittest.skipUnless(HAS_PYTEST, "pytest not installed")
    def test_pytest_all_skipped_and_zero_tests(self):
        (self.project / "test.py").write_text("import pytest\n@pytest.mark.skip\ndef test_one(): pass\n")
        self.config({"id": "tests", "kind": "pytest", "argv": [sys.executable, "-m", "pytest", "test.py", "-q"]})
        self.assertEqual(self.cli("check")[0], 3)
        (self.project / "test.py").write_text("# no tests\n")
        self.assertEqual(self.cli("check")[0], 3)


if __name__ == "__main__":
    unittest.main()
