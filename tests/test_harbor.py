"""Harbor export contract and local verifier subprocess tests; no Docker needed."""

from copy import deepcopy
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest

from aerotrace.cases import build_cases
from aerotrace.harbor import export_harbor


class HarborExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = build_cases()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.case = self.cases[0]
        self.task = export_harbor(self.case, self.root / "tasks")

    def run_verifier(self, payload=None, *, raw=None, task=None, cwd=None, environment=None):
        task = task or self.task
        submission = self.root / "submission.json"
        if payload is not None:
            submission.write_text(json.dumps(payload), encoding="utf-8")
        elif raw is not None:
            submission.write_bytes(raw)
        out = self.root / "verifier-output"
        completed = subprocess.run(
            [sys.executable, "-I", str(task / "tests/grade_submission.py"),
             "--submission", str(submission), "--reference", str(task / "tests/reference.json"),
             "--out-dir", str(out)],
            check=False, capture_output=True, text=True, timeout=15,
            cwd=cwd or self.root, env=environment)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((out / "reward.txt").is_file())
        reward = (out / "reward.txt").read_text(encoding="utf-8").strip()
        self.assertIn(reward, ("0", "1"))
        result = json.loads((out / "grade.json").read_text(encoding="utf-8"))
        return reward, result

    def test_layout_and_current_toml_contract(self):
        self.assertEqual(self.task.name, "aerotrace-at-001")
        config = tomllib.loads((self.task / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["schema_version"], "1.4")
        self.assertEqual(config["artifacts"], [{"source": "/app/submission.json", "destination": "submission.json"}])
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        self.assertNotIn("artifacts", config["verifier"])
        self.assertEqual(config["environment"]["workdir"], "/app")
        for path in ("instruction.md", "environment/Dockerfile", "tests/Dockerfile",
                     "solution/solve.sh", "tests/test.sh", "tests/grading.py"):
            self.assertTrue((self.task / path).is_file(), path)

    def test_candidate_environment_has_only_instructions_and_evidence(self):
        env_files = {str(path.relative_to(self.task / "environment")).replace("\\", "/")
                     for path in (self.task / "environment").rglob("*") if path.is_file()}
        self.assertEqual(env_files, {"Dockerfile", ".dockerignore", "evidence/review-pack.json"})
        candidate = json.loads((self.task / "environment/evidence/review-pack.json").read_text(encoding="utf-8"))
        self.assertEqual(set(candidate), {"case_id", "documents"})
        self.assertEqual(candidate["documents"], self.case["documents"])
        self.assertNotIn("expected", candidate)
        self.assertNotIn("physics", candidate)
        self.assertNotIn("inputs", candidate)
        dockerfile = (self.task / "environment/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY evidence/ /app/evidence/", dockerfile)
        self.assertNotIn("COPY .", dockerfile)
        self.assertNotIn("solution", dockerfile)
        self.assertNotIn("tests", dockerfile)
        self.assertNotIn("grading", dockerfile)

    def test_verifier_uses_actual_scorer_and_trusted_reference(self):
        source = Path(__file__).resolve().parents[1] / "aerotrace/grading.py"
        self.assertEqual((self.task / "tests/grading.py").read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))
        reference = json.loads((self.task / "tests/reference.json").read_text(encoding="utf-8"))
        self.assertEqual(reference, {"id": self.case["id"], "expected": self.case["expected"]})
        dockerfile = (self.task / "tests/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY test.sh grade_submission.py grading.py reference.json /tests/", dockerfile)
        self.assertIn("python -I", (self.task / "tests/test.sh").read_text(encoding="utf-8"))

    def test_every_exported_reference_scores_one_in_subprocess(self):
        for case in self.cases:
            task = self.task if case["id"] == self.case["id"] else export_harbor(case, self.root / "tasks")
            with self.subTest(case=case["id"]):
                reward, result = self.run_verifier(case["expected"], task=task)
                self.assertEqual(reward, "1", result)
                self.assertTrue(result["strict_pass"])

    def test_wrong_answer_is_zero(self):
        answer = deepcopy(self.case["expected"])
        answer["results"][0]["max_stress_pa"] = 0.0
        reward, result = self.run_verifier(answer)
        self.assertEqual(reward, "0")
        self.assertFalse(result["strict_pass"])

    def test_missing_file_is_zero(self):
        reward, result = self.run_verifier()
        self.assertEqual(reward, "0")
        self.assertEqual(result["error_type"], "FileNotFoundError")

    def test_malformed_duplicate_nonfinite_and_bad_utf8_are_zero(self):
        for raw in (b"not JSON", b'{"decision":"PASS","decision":"FAIL"}',
                    b'{"x":1e999}', b"\xff\xfe", b"[]"):
            with self.subTest(raw=raw):
                reward, result = self.run_verifier(raw=raw)
                self.assertEqual(reward, "0")
                self.assertFalse(result["strict_pass"])

    def test_oversized_file_is_zero(self):
        reward, result = self.run_verifier(raw=b" " * 1_000_001)
        self.assertEqual(reward, "0")
        self.assertIn("1 MB", result["error"])

    def test_directory_is_not_a_submission(self):
        (self.root / "submission.json").mkdir()
        reward, result = self.run_verifier()
        self.assertEqual(reward, "0")
        self.assertIn("regular file", result["error"])

    def test_candidate_modules_cannot_shadow_trusted_imports(self):
        malicious = self.root / "agent-cwd"
        malicious.mkdir()
        marker = self.root / "executed.txt"
        code = "from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('executed')\nraise RuntimeError('shadowed')\n"
        for name in ("json.py", "grading.py", "sitecustomize.py"):
            (malicious / name).write_text(code, encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(malicious))
        reward, result = self.run_verifier(self.case["expected"], cwd=malicious, environment=env)
        self.assertEqual(reward, "1", result)
        self.assertFalse(marker.exists())

    def test_existing_task_is_never_overwritten(self):
        sentinel = self.task / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            export_harbor(self.case, self.root / "tasks")
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_malicious_case_ids_rejected_before_output_creation(self):
        for bad_id in ("../escape", "AT-001/../../escape", "C:\\escape", "AT-001\\escape", "AT-001\n", "AT-01", "at-001", None):
            case = deepcopy(self.case)
            case["id"] = bad_id
            output = self.root / "must-not-exist"
            with self.subTest(case_id=bad_id):
                with self.assertRaises(ValueError):
                    export_harbor(case, output)
                self.assertFalse(output.exists())

    def test_invalid_reference_does_not_create_export(self):
        case = deepcopy(self.case)
        case["expected"]["case_id"] = "AT-999"
        output = self.root / "invalid-ref"
        with self.assertRaises(ValueError):
            export_harbor(case, output)
        self.assertFalse(output.exists())

    def test_oracle_only_replays_reference_from_solution_directory(self):
        script = (self.task / "solution/solve.sh").read_text(encoding="utf-8")
        self.assertIn("cp /solution/reference_submission.json /app/submission.json", script)
        expected = json.loads((self.task / "solution/reference_submission.json").read_text(encoding="utf-8"))
        self.assertEqual(expected, self.case["expected"])
        self.assertFalse((self.task / "environment/solution").exists())

    def test_shell_scripts_have_lf_line_endings_and_fail_closed_reward(self):
        for name in ("solution/solve.sh", "tests/test.sh"):
            script = (self.task / name).read_bytes()
            self.assertTrue(script.startswith(b"#!/bin/sh\n"))
            self.assertNotIn(b"\r\n", script)
        verifier = (self.task / "tests/test.sh").read_text(encoding="utf-8")
        self.assertLess(verifier.index("printf '0"), verifier.index("python -I"))


if __name__ == "__main__":
    unittest.main()
