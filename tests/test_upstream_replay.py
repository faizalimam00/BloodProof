"""Tests for the public upstream evidence replay command."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmarks" / "upstream" / "replay.py"
SPEC = importlib.util.spec_from_file_location("upstream_replay", SCRIPT)
replay = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(replay)
BINARY = ROOT / "bloodproof"


@unittest.skipUnless(BINARY.is_file(), "native BloodProof binary not built")
class UpstreamReplayTests(unittest.TestCase):
    def test_recorded_replay(self):
        result = json.loads(replay.run(["python3", SCRIPT, "--recorded-only", "--binary", BINARY]))
        self.assertEqual(result["mode"], "recorded-only")
        self.assertEqual(sum(case["before"]["checks"] for case in result["cases"]), 66)
        self.assertEqual(sum(case["before"]["failures"] for case in result["cases"]), 36)
        self.assertEqual(sum(case["after"]["failures"] for case in result["cases"]), 0)

    def test_changed_observation_rejected(self):
        directory = SCRIPT.parent / "trawl"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "changed.json"
            data = replay.read_json(directory / "before.json")
            data["events"][0]["value"] = 1 - data["events"][0]["value"]
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(RuntimeError, "observed rule/event data changed"):
                replay.verify_phase(BINARY, directory, "before", path, 42, 24)

    def test_changed_native_result_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "trawl"
            directory.mkdir()
            original = SCRIPT.parent / "trawl"
            shutil.copyfile(original / "after.json", directory / "after.json")
            data = replay.read_json(original / "after.result.json")
            data["checked"] = 0
            (directory / "after.result.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(RuntimeError, "native result differs"):
                replay.verify_phase(BINARY, directory, "after", directory / "after.json", 42, 0)
