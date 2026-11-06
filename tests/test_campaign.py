import copy
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from aerotrace.campaign import run_campaign, summarize_campaign
from aerotrace.anthropic_runner import BudgetLedger, evaluate_claude_case
from aerotrace.cli import main as cli_main


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.calls = []

    def fake(self, case, model, output_dir, **kwargs):
        self.calls.append((case["id"], model))
        run_dir = Path(output_dir) / str(len(self.calls))
        run_dir.mkdir(parents=True)
        return {"execution_status": "completed", "termination_reason": "submission_received_ungraded",
                "submission": copy.deepcopy(case["expected"]), "run_dir": str(run_dir), "usage": {}, "returned_models": [model]}

    def run_study(self, **kwargs):
        return run_campaign(output_dir=self.root / "study", ledger_path=self.root / "ledger.json",
                            budget_usd=1, models=["test-model-a", "test-model-b"],
                            case_ids=["AT-001", "AT-003"], repeats=2, evaluate_fn=self.fake, **kwargs)

    def test_all_trials_and_model_interleaving_preserved(self):
        result = self.run_study()
        self.assertEqual(result["scheduled_trials"], 8)
        self.assertEqual(len(result["trials"]), 8)
        self.assertEqual(self.calls[:4], [("AT-001", "test-model-a"), ("AT-001", "test-model-b"), ("AT-003", "test-model-a"), ("AT-003", "test-model-b")])
        self.assertTrue(all(t["grade"]["strict_pass"] for t in result["trials"]))

    def test_resume_never_retries_existing_attempts(self):
        self.run_study()
        self.run_study()
        self.assertEqual(len(self.calls), 8)

    def test_changed_config_cannot_silently_overwrite(self):
        self.run_study()
        with self.assertRaises(ValueError):
            self.run_study(seed=22)

    def test_invalid_output_preserved_without_selective_retry(self):
        def invalid(case, model, output_dir, **kwargs):
            return {"execution_status": "invalid_submission", "termination_reason": "invalid_json", "run_dir": str(output_dir)}
        result = run_campaign(output_dir=self.root / "study", ledger_path=self.root / "l.json", budget_usd=1,
                              models=["m"], case_ids=["AT-001"], repeats=2, evaluate_fn=invalid)
        summary = summarize_campaign(result)["models"][0]
        self.assertEqual(summary["attempted"], 2)
        self.assertEqual(summary["graded"], 0)
        self.assertIsNone(summary["strict_pass_rate_of_graded"])

    def test_budget_stop_preserves_unattempted_denominator(self):
        def stopped(*args, **kwargs):
            return {"execution_status": "budget_exhausted", "termination_reason": "budget_limit"}
        result = run_campaign(output_dir=self.root / "study", ledger_path=self.root / "l.json", budget_usd=1,
                              models=["m"], case_ids=["AT-001", "AT-002"], repeats=3, evaluate_fn=stopped)
        self.assertEqual(result["status"], "budget_stopped")
        self.assertEqual(result["scheduled_trials"], 6)
        self.assertEqual(len(result["trials"]), 1)

    def test_attempt_written_before_transport(self):
        def inspect(case, model, output_dir, **kwargs):
            state = json.loads((self.root / "study" / "campaign.json").read_text())
            self.assertEqual(state["trials"][0]["execution_status"], "interrupted_or_running")
            raise OSError("test interruption")
        result = run_campaign(output_dir=self.root / "study", ledger_path=self.root / "l.json", budget_usd=1,
                              models=["m"], case_ids=["AT-001"], repeats=1, evaluate_fn=inspect)
        self.assertEqual(result["status"], "stopped_on_setup_error")
        self.assertNotIn("test interruption", json.dumps(result))

    def test_resume_cannot_replace_shared_ledger_or_raise_budget(self):
        self.run_study()
        for ledger, budget in ((self.root / "replacement.json", 1), (self.root / "ledger.json", 2)):
            with self.subTest(ledger=ledger, budget=budget), self.assertRaises(ValueError):
                run_campaign(output_dir=self.root / "study", ledger_path=ledger, budget_usd=budget,
                             models=["test-model-a", "test-model-b"], case_ids=["AT-001", "AT-003"],
                             repeats=2, evaluate_fn=self.fake)
        self.assertEqual(len(self.calls), 8)

    def test_simultaneous_resumes_do_not_duplicate_paid_trials(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.run_study(), range(2)))
        self.assertEqual(len(self.calls), 8)
        self.assertTrue(all(len(result["trials"]) == 8 for result in results))

    def test_systemic_runner_errors_stop_without_consuming_remaining_trials(self):
        for status in ("configuration_error", "ledger_error", "usage_unavailable", "transport_error", "invalid_api_response"):
            def failed(*args, **kwargs):
                return {"execution_status": status, "termination_reason": "operator_action_needed"}
            with self.subTest(status=status):
                result = run_campaign(output_dir=self.root / status, ledger_path=self.root / "l.json", budget_usd=1,
                                      models=["m"], case_ids=["AT-001", "AT-002"], repeats=3, evaluate_fn=failed)
                self.assertEqual(result["status"], "stopped_on_runner_error")
                self.assertEqual(len(result["trials"]), 1)
                self.assertEqual(result["scheduled_trials"], 6)

    def test_invalid_setup_fails_before_evaluator(self):
        defaults = {"output_dir": self.root / "study", "ledger_path": self.root / "l.json", "budget_usd": 1,
                    "models": ["m"], "evaluate_fn": self.fake}
        for changes in ({"budget_usd": 36}, {"budget_usd": float("nan")}, {"models": "m"},
                        {"case_ids": []}, {"max_turns": True}, {"max_output_tokens": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                run_campaign(**{**defaults, **changes})
        self.assertEqual(self.calls, [])

    def test_summary_includes_errors_in_attempted_rate(self):
        result = self.run_study()
        result["trials"][0]["grade"] = None
        summary = summarize_campaign(result)["models"][0]
        self.assertEqual(summary["strict_pass_rate_of_graded"], 1)
        self.assertEqual(summary["strict_pass_rate_of_attempted"], 0.75)
        self.assertEqual(summary["execution_errors_or_no_artifact"], 1)

    def test_injected_campaign_cannot_resume_as_live_model_measurement(self):
        options = {"output_dir": self.root / "study", "ledger_path": self.root / "l.json", "budget_usd": 1,
                   "models": ["claude-sonnet-5-5"], "case_ids": ["AT-001"], "repeats": 1}
        result = run_campaign(**options, evaluate_fn=self.fake)
        self.assertEqual(result["config"]["transport_kind"], "injected_transport")
        self.assertEqual(result["trials"][0]["kind"], "injected_transport")
        self.assertEqual(summarize_campaign(result)["transport_kind"], "injected_transport")
        with self.assertRaises(ValueError):
            run_campaign(**options)

    def test_legacy_claude_manifest_without_provider_resumes(self):
        result = self.run_study()
        del result["config"]["provider"]
        del result["config"]["workers"]
        (self.root / "study" / "campaign.json").write_text(json.dumps(result), encoding="utf-8")
        resumed = self.run_study()
        self.assertEqual(len(self.calls), 8)
        self.assertEqual(summarize_campaign(resumed)["provider"], "anthropic")

    def test_provider_is_immutable_and_openai_limits_are_explicit(self):
        self.run_study()
        with self.assertRaisesRegex(ValueError, "different configuration"):
            self.run_study(provider="openai")
        result = run_campaign(output_dir=self.root / "openai", ledger_path=self.root / "l.json", budget_usd=1,
                              models=["gpt-6.1-sol"], case_ids=["AT-001"], repeats=1,
                              provider="openai", evaluate_fn=self.fake)
        self.assertEqual(result["config"]["provider"], "openai")
        self.assertEqual(result["config"]["provider_api_version"], "responses-v1")
        self.assertEqual(result["config"]["max_output_tokens"], 4000)
        self.assertEqual(result["config"]["reasoning_effort"], "medium")
        self.assertFalse(result["config"]["store"])
        self.assertNotEqual(result["config"]["prompt_tools_hash"], self.run_study()["config"]["prompt_tools_hash"])

    def test_cli_requires_budget_and_ledger_for_both_providers(self):
        for provider in ("openai", "anthropic"):
            with self.subTest(provider=provider), redirect_stderr(io.StringIO()):
                self.assertEqual(cli_main(["run", "--provider", provider, "--model", "test-model", "--case", "AT-001"]), 2)

    def test_cli_dispatches_openai_to_budgeted_runner(self):
        artifact = {"execution_status": "configuration_error", "termination_reason": "test_no_call", "run_dir": str(self.root), "submission": None}
        with patch("aerotrace.openai_runner.evaluate_openai_case", return_value=artifact) as run, redirect_stdout(io.StringIO()):
            result = cli_main(["run", "--provider", "openai", "--model", "gpt-6.1-sol", "--case", "AT-001",
                               "--budget-usd", "1", "--ledger", str(self.root / "budget.json")])
        self.assertEqual(result, 1)
        self.assertEqual(run.call_args.kwargs["max_output_tokens"], 4000)
        self.assertEqual(run.call_args.kwargs["budget_usd"], 1)
        self.assertEqual(run.call_args.kwargs["ledger_path"], self.root / "budget.json")

    def test_concurrency_is_bounded_and_attempts_precede_calls_in_schedule_order(self):
        gate = threading.Barrier(3)
        lock = threading.Lock()
        active = maximum = 0
        seen = []
        def evaluate(case, model, output_dir, **kwargs):
            nonlocal active, maximum
            # The persisted admission must already exist before a worker starts.
            saved = json.loads((self.root / "parallel" / "campaign.json").read_text(encoding="utf-8"))
            self.assertTrue(any(t["case_id"] == case["id"] and t["requested_model"] == model for t in saved["trials"]))
            with lock:
                active += 1
                maximum = max(maximum, active)
                call_number = len(seen)
                seen.append((case["id"], model))
            if call_number < 3:
                gate.wait(timeout=5)
            time.sleep(0.02 if model == "a" else 0.005)
            with lock:
                active -= 1
            return {"execution_status": "invalid_submission", "termination_reason": "invalid_json"}
        result = run_campaign(output_dir=self.root / "parallel", ledger_path=self.root / "ledger.json", budget_usd=1,
                              models=["a", "b"], case_ids=["AT-001", "AT-003"], repeats=2, workers=3, evaluate_fn=evaluate)
        self.assertEqual(maximum, 3)
        self.assertEqual(result["status"], "all_planned_trials_attempted")
        self.assertEqual([(t["case_id"], t["requested_model"], t["repeat"]) for t in result["trials"]],
                         [(case, model, repeat) for repeat in (1, 2) for case in ("AT-001", "AT-003") for model in ("a", "b")])

    def test_failure_stops_admission_and_drains_all_started_trials(self):
        started = threading.Barrier(3)
        calls = []
        def evaluate(case, model, output_dir, **kwargs):
            calls.append(case["id"])
            started.wait(timeout=5)
            if case["id"] == "AT-001":
                return {"execution_status": "transport_error", "termination_reason": "failed_without_retry"}
            time.sleep(0.06)
            return {"execution_status": "invalid_submission", "termination_reason": "invalid_json"}
        result = run_campaign(output_dir=self.root / "drain", ledger_path=self.root / "ledger.json", budget_usd=1,
                              models=["a"], case_ids=["AT-001", "AT-002", "AT-003", "AT-004", "AT-005"],
                              repeats=1, workers=3, evaluate_fn=evaluate)
        self.assertEqual(result["status"], "stopped_on_runner_error")
        self.assertEqual(len(calls), 3)
        self.assertEqual([t["execution_status"] for t in result["trials"]], ["transport_error", "invalid_submission", "invalid_submission"])

    def test_setup_exception_drains_and_resume_skips_every_attempt(self):
        gate = threading.Barrier(2)
        calls = []
        def first(case, model, output_dir, **kwargs):
            calls.append(case["id"])
            gate.wait(timeout=5)
            if case["id"] == "AT-001":
                raise OSError("sensitive test error must not appear")
            time.sleep(0.04)
            return {"execution_status": "invalid_submission", "termination_reason": "invalid_json"}
        options = {"output_dir": self.root / "resume", "ledger_path": self.root / "ledger.json", "budget_usd": 1,
                   "models": ["a"], "case_ids": ["AT-001", "AT-002", "AT-003", "AT-004"], "repeats": 1, "workers": 2}
        stopped = run_campaign(**options, evaluate_fn=first)
        self.assertEqual(stopped["status"], "stopped_on_setup_error")
        self.assertEqual(len(stopped["trials"]), 2)
        def remaining(case, model, output_dir, **kwargs):
            calls.append(case["id"])
            return {"execution_status": "invalid_submission", "termination_reason": "invalid_json"}
        resumed = run_campaign(**options, evaluate_fn=remaining)
        self.assertEqual(sorted(calls), ["AT-001", "AT-002", "AT-003", "AT-004"])
        self.assertEqual(len(resumed["trials"]), 4)
        self.assertNotIn("sensitive test error", json.dumps(resumed))
        with self.assertRaisesRegex(ValueError, "different configuration"):
            run_campaign(**{**options, "workers": 1}, evaluate_fn=remaining)

    def test_concurrent_trials_share_real_budget_admission(self):
        barrier = threading.Barrier(3)
        exhausted = threading.Event()
        lock = threading.Lock()
        refused_count = 0
        paid = []
        model = "claude-sonnet-5-5"
        def evaluate(case, model, output_dir, **kwargs):
            nonlocal refused_count
            def count(payload):
                barrier.wait(timeout=5)
                return {"input_tokens": 100}
            def request(payload):
                paid.append(case["id"])
                self.assertTrue(exhausted.wait(timeout=5))
                return {"model": model, "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(case["expected"])}],
                        "usage": {"input_tokens": 100, "output_tokens": 20}}
            result = evaluate_claude_case(case, model, output_dir, **kwargs, request_fn=request, count_fn=count)
            if result["execution_status"] == "budget_exhausted":
                with lock:
                    refused_count += 1
                    if refused_count == 2:
                        exhausted.set()
            return result
        ledger = self.root / "shared-budget.json"
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network forbidden")):
            result = run_campaign(output_dir=self.root / "budgeted", ledger_path=ledger, budget_usd=0.03,
                                  models=[model], case_ids=["AT-001", "AT-002", "AT-003", "AT-004"],
                                  repeats=1, workers=3, evaluate_fn=evaluate)
        snapshot = BudgetLedger(ledger, 0.03).snapshot()
        self.assertEqual(result["status"], "budget_stopped")
        self.assertEqual(len(result["trials"]), 3)
        self.assertEqual(len(paid), 1)
        self.assertEqual(sum(t.get("grade") is not None for t in result["trials"]), 1)
        self.assertLessEqual(snapshot["committed_nanousd"], snapshot["budget_nanousd"])

    def test_invalid_worker_count_fails_before_evaluation(self):
        for workers in (0, 5, True, 1.5):
            with self.subTest(workers=workers), self.assertRaises(ValueError):
                self.run_study(workers=workers)
        self.assertEqual(self.calls, [])

    def test_newly_finished_failure_is_drained_before_replenishing_slots(self):
        # Complete a second future during persistence of the first result. This
        # reproduces the race where FIRST_COMPLETED's original set is stale.
        from aerotrace.anthropic_runner import _atomic_json as real_write
        submitted = []
        class ControlledPool:
            def __init__(self, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def submit(self, *args, **kwargs):
                future = Future()
                submitted.append(future)
                if len(submitted) == 2:
                    submitted[0].set_result({"execution_status": "invalid_submission", "termination_reason": "invalid_json"})
                elif len(submitted) > 2:
                    future.set_result({"execution_status": "invalid_submission", "termination_reason": "invalid_json"})
                return future
        def persist(path, value):
            real_write(path, value)
            if (Path(path).name == "campaign.json" and len(submitted) == 2
                    and value["trials"][0]["execution_status"] == "invalid_submission"
                    and not submitted[1].done()):
                submitted[1].set_result({"execution_status": "transport_error", "termination_reason": "failed_without_retry"})
        with patch("aerotrace.campaign.ThreadPoolExecutor", ControlledPool), patch("aerotrace.campaign._atomic_json", side_effect=persist):
            result = run_campaign(output_dir=self.root / "race", ledger_path=self.root / "ledger.json", budget_usd=1,
                                  models=["a"], case_ids=["AT-001", "AT-002", "AT-003", "AT-004"],
                                  repeats=1, workers=2, evaluate_fn=self.fake)
        self.assertEqual(len(submitted), 2)
        self.assertEqual(result["status"], "stopped_on_runner_error")


if __name__ == "__main__": unittest.main()
