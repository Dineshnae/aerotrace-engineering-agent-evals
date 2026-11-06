"""Offline fixtures for public-study provenance and denominator checks.

Fixtures are explicitly relabelled copies of mock transport artifacts, held only
in temporary test directories. They are never measurements or release data.
"""
from contextlib import redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aerotrace.anthropic_runner import evaluate_claude_case
from aerotrace.campaign import run_campaign
from aerotrace.cases import build_cases, digest
from aerotrace.study_reporting import build_study_report, main

MODEL = "claude-sonnet-5-5"


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


class StudyReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.study = self.root / "study"
        self.manifest_path = self.study / "campaign.json"
        self.behavior = {}
        self.network = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network forbidden"))
        self.network.start()
        self.addCleanup(self.network.stop)

    def fixture(self, *, repeats=1, mark_live=True, provider="anthropic", workers=1):
        if provider == "openai":
            from aerotrace.openai_runner import evaluate_openai_case
            evaluator, model_id = evaluate_openai_case, "gpt-6.1-sol"
        else:
            evaluator, model_id = evaluate_claude_case, MODEL
        def evaluate(case, model, output_dir, **kwargs):
            submission = deepcopy(case["expected"])
            behavior = self.behavior.get(case["id"])
            if behavior == "false_pass":
                submission["decision"] = "PASS"
            if behavior == "private_rationale":
                submission["rationale"] = "Private marker /home/person/.secrets sk-test-private-contact@example.test"
            def request(payload):
                if behavior == "timeout":
                    raise TimeoutError("secret marker must stay private")
                if provider == "openai":
                    return {"id": "resp_private_test_id", "model": model, "status": "completed", "service_tier": "default",
                            "tool_usage": {"web_search": {"requests": 0}}, "reasoning": None,
                            "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "not json" if behavior == "invalid" else json.dumps(submission)}]}],
                            "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                                      "input_tokens_details": {"cached_tokens": 10, "cache_write_tokens": 0},
                                      "output_tokens_details": {"reasoning_tokens": 7}}}
                return {"id": "msg_private_test_id", "model": model, "role": "assistant", "type": "message",
                        "stop_reason": "end_turn", "content": [{"type": "text", "text": "not json" if behavior == "invalid" else json.dumps(submission)}],
                        "usage": {"input_tokens": 100, "output_tokens": 20}}
            return evaluator(case, model, output_dir, **kwargs,
                             request_fn=request, count_fn=lambda _: {"input_tokens": 100})
        manifest = run_campaign(output_dir=self.study, ledger_path=self.root / "budget.json", budget_usd=1,
                                models=[model_id], case_ids=["AT-001", "AT-003"], repeats=repeats, evaluate_fn=evaluate, provider=provider, workers=workers)
        if mark_live:
            # Only tests may manufacture this shape. The importer cannot attest
            # authenticity of unsigned local JSON; it validates consistency.
            manifest["config"]["transport_kind"] = "live"
            for trial in manifest["trials"]:
                trial["kind"] = "model_run"
                path = Path(trial["run_dir"]) / "run.json"
                run = json.loads(path.read_text(encoding="utf-8"))
                run["kind"] = "model_run"
                write(path, run)
        write(self.manifest_path, manifest)
        return manifest

    def test_success_reconciles_grades_costs_and_full_suite_hash(self):
        self.fixture()
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["summary"]["attempted"], 2)
        self.assertEqual(report["summary"]["strict_passes"], 2)
        self.assertEqual(report["summary"]["known_cost_nanousd"], 800000)
        self.assertTrue(report["summary"]["cost_complete"])
        self.assertEqual(report["summary"]["attempted_reference_nonpass"], 1)
        self.assertNotEqual(report["meta"]["dataset_hash"], report["meta"]["public_dataset_hash"])
        self.assertEqual(report["meta"]["public_dataset_hash"], digest([{k: c[k] for k in ("id", "documents", "expected")} for c in build_cases()]))

    def test_invalid_output_stays_in_attempted_denominator(self):
        self.behavior["AT-003"] = "invalid"
        self.fixture()
        summary = build_study_report(self.manifest_path)["summary"]
        self.assertEqual(summary["graded"], 1)
        self.assertEqual(summary["strict_pass_rate_of_attempted"], 0.5)
        self.assertEqual(summary["strict_pass_rate_of_graded"], 1)
        self.assertEqual(summary["execution_errors_or_no_artifact"], 1)
        self.assertEqual(summary["attempted_reference_nonpass"], 1)

    def test_false_pass_includes_hold_reference(self):
        self.behavior["AT-003"] = "false_pass"
        self.fixture()
        summary = build_study_report(self.manifest_path)["summary"]
        self.assertEqual(summary["false_passes"], 1)
        self.assertEqual(summary["false_pass_rate"], 1)
        self.assertEqual(summary["strict_pass_rate_of_attempted"], 0.5)

    def test_injected_transport_is_rejected(self):
        self.fixture(mark_live=False)
        with self.assertRaisesRegex(ValueError, "declared live"):
            build_study_report(self.manifest_path)

    def test_dataset_or_prompt_hash_changes_are_rejected(self):
        manifest = self.fixture()
        for field in ("dataset_hash", "prompt_tools_hash"):
            changed = deepcopy(manifest)
            changed["config"][field] = "0"*64
            write(self.manifest_path, changed)
            with self.subTest(field=field), self.assertRaises(ValueError):
                build_study_report(self.manifest_path)

    def test_changed_evidence_and_grade_tampering_are_rejected(self):
        manifest = self.fixture()
        run_dir = Path(manifest["trials"][0]["run_dir"])
        candidate_path = run_dir / "candidate.json"
        original = json.loads(candidate_path.read_text(encoding="utf-8"))
        changed = deepcopy(original)
        changed["documents"][0]["content"] = "different evidence"
        write(candidate_path, changed)
        with self.assertRaisesRegex(ValueError, "Candidate evidence"):
            build_study_report(self.manifest_path)
        write(candidate_path, original)
        manifest["trials"][0]["grade"]["score"] = 0
        write(self.manifest_path, manifest)
        with self.assertRaisesRegex(ValueError, "grade"):
            build_study_report(self.manifest_path)

    def test_missing_completed_trial_and_duplicate_run_are_rejected(self):
        manifest = self.fixture(repeats=2)
        changed = deepcopy(manifest)
        changed["trials"].pop()
        write(self.manifest_path, changed)
        with self.assertRaisesRegex(ValueError, "omits"):
            build_study_report(self.manifest_path)
        changed = deepcopy(manifest)
        # The same case in repeat two must not reuse repeat one's response.
        changed["trials"][2].update({k: v for k, v in changed["trials"][0].items() if k not in ("trial_id", "repeat")})
        write(self.manifest_path, changed)
        with self.assertRaisesRegex(ValueError, "multiple trials"):
            build_study_report(self.manifest_path)

    def test_setup_failure_without_run_remains_visible(self):
        manifest = self.fixture()
        # Replace the second attempt with a pre-call setup failure. Its former
        # trace remains on disk, so the importer must flag it as unlinked.
        trial = manifest["trials"][1]
        manifest["trials"][1] = {k: trial[k] for k in ("trial_id", "case_id", "family", "requested_model", "repeat")}
        manifest["trials"][1].update(execution_status="setup_error", grade=None, error_type="OSError")
        manifest["status"] = "stopped_on_setup_error"
        write(self.manifest_path, manifest)
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["summary"]["attempted"], 2)
        self.assertEqual(report["summary"]["strict_pass_rate_of_attempted"], 0.5)
        self.assertEqual(report["summary"]["unlinked_run_artifacts"], 1)
        self.assertFalse(report["summary"]["cost_complete"])
        self.assertEqual(report["trials"][1]["artifact_status"], "missing")

    def test_timeout_reservation_remains_unknown_cost(self):
        self.behavior["AT-003"] = "timeout"
        self.fixture()
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["summary"]["unresolved_reservations"], 1)
        self.assertFalse(report["summary"]["cost_complete"])
        self.assertEqual(report["summary"]["known_cost_nanousd"], 400000)
        self.assertEqual(report["trials"][1]["execution_status"], "transport_error")

    def test_wsl_and_windows_recorded_paths_are_portable(self):
        manifest = self.fixture()
        for trial in manifest["trials"]:
            trial["run_dir"] = "/mnt/c/old-workspace/runs/" + Path(trial["run_dir"]).name
        write(self.manifest_path, manifest)
        self.assertEqual(build_study_report(self.manifest_path)["summary"]["strict_passes"], 2)

    def test_public_output_excludes_raw_text_paths_and_provider_ids(self):
        self.behavior["AT-001"] = "private_rationale"
        self.fixture()
        report = json.dumps(build_study_report(self.manifest_path))
        for forbidden in (str(self.root), "Private marker", "sk-test-private", "private-contact@", "msg_private_test_id", "ledger_path", "run_dir", "rationale"):
            self.assertNotIn(forbidden, report)

    def test_modified_cost_and_final_response_are_rejected(self):
        manifest = self.fixture()
        path = Path(manifest["trials"][0]["run_dir"]) / "run.json"
        run = json.loads(path.read_text(encoding="utf-8"))
        changed = deepcopy(run)
        changed["budget"]["known_cost_nanousd"] = 0
        write(path, changed)
        with self.assertRaisesRegex(ValueError, "cost totals"):
            build_study_report(self.manifest_path)
        changed = deepcopy(run)
        changed["turns"][-1]["response"]["content"] = [{"type": "text", "text": "{}"}]
        write(path, changed)
        with self.assertRaisesRegex(ValueError, "provider text"):
            build_study_report(self.manifest_path)

    def test_cli_does_not_overwrite_report_on_failed_audit(self):
        self.fixture(mark_live=False)
        out = self.root / "public.json"
        out.write_text("existing verified output", encoding="utf-8")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
            main(["--campaign", str(self.manifest_path), "--out", str(out)])
        self.assertEqual(result.exception.code, 1)
        self.assertEqual(out.read_text(encoding="utf-8"), "existing verified output")

    def test_openai_responses_usage_and_output_reconcile(self):
        self.fixture(provider="openai")
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["meta"]["provider"], "openai")
        self.assertEqual(report["settings"]["reasoning_effort"], "medium")
        self.assertEqual(report["summary"]["strict_passes"], 2)
        self.assertTrue(report["summary"]["cost_complete"])
        self.assertGreater(report["summary"]["known_cost_nanousd"], 0)
        self.assertEqual(report["trials"][0]["usage"]["total_tokens"], 120)
        self.assertEqual(report["trials"][0]["usage"]["cache_read_input_tokens"], 10)
        self.assertEqual(report["trials"][0]["usage"]["reasoning_tokens"], 7)
        self.assertNotIn("resp_private_test_id", json.dumps(report))

    def test_openai_inference_policy_tampering_is_rejected(self):
        manifest = self.fixture(provider="openai")
        path = Path(manifest["trials"][0]["run_dir"]) / "run.json"
        run = json.loads(path.read_text(encoding="utf-8"))
        run["turns"][0]["request"]["reasoning"] = {"effort": "high"}
        write(path, run)
        with self.assertRaisesRegex(ValueError, "inference policy"):
            build_study_report(self.manifest_path)

    def test_openai_timeout_stays_in_denominator_with_unknown_cost(self):
        self.behavior["AT-003"] = "timeout"
        self.fixture(provider="openai")
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["summary"]["strict_pass_rate_of_attempted"], 0.5)
        self.assertEqual(report["summary"]["unresolved_reservations"], 1)
        self.assertFalse(report["summary"]["cost_complete"])

    def test_legacy_claude_import_defaults_provider(self):
        manifest = self.fixture()
        del manifest["config"]["provider"]
        del manifest["config"]["workers"]
        write(self.manifest_path, manifest)
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["meta"]["provider"], "anthropic")
        self.assertEqual(report["settings"]["workers"], 1)

    def test_concurrent_study_exports_worker_policy_and_schedule(self):
        self.fixture(provider="openai", workers=2)
        report = build_study_report(self.manifest_path)
        self.assertEqual(report["settings"]["workers"], 2)
        self.assertIn("drain", report["settings"]["concurrency_policy"])
        self.assertEqual([row["case_id"] for row in report["trials"]], ["AT-001", "AT-003"])
        self.assertEqual(report["summary"]["strict_passes"], 2)


if __name__ == "__main__":
    unittest.main()
