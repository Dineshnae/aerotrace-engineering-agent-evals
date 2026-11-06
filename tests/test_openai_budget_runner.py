"""Offline accounting and Responses protocol tests; network is forbidden."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

from aerotrace.anthropic_runner import BudgetLedger, MODEL_RATES
from aerotrace.cases import build_cases
from aerotrace.openai_runner import (OPENAI_MODEL_RATES, RESPONSES_URL, INPUT_TOKENS_URL,
                                    _known_openai_cost, _live_openai_post, evaluate_openai_case)

MODEL = "gpt-6.1-sol"


def response(text='{"decision":"HOLD"}', **changes):
    result = {"id": "resp_mock", "model": MODEL, "status": "completed", "service_tier": "default",
              "output": [{"type": "message", "id": "msg_mock", "role": "assistant", "status": "completed",
                          "content": [{"type": "output_text", "text": text, "annotations": []}]}],
              "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                        "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                        "output_tokens_details": {"reasoning_tokens": 10}}}
    result.update(changes)
    return result


class OpenAIBudgetRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = build_cases()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ledger = self.root / "budget.json"
        network = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network forbidden"))
        network.start()
        self.addCleanup(network.stop)

    def run_case(self, **changes):
        options = {"budget_usd": 1, "ledger_path": self.ledger, "request_fn": Mock(return_value=response()),
                   "count_fn": Mock(return_value={"object": "response.input_tokens", "input_tokens": 100})}
        options.update(changes)
        return evaluate_openai_case(self.cases[0], MODEL, self.root, **options)

    def test_final_artifact_and_accounting(self):
        run = self.run_case()
        self.assertEqual(run["execution_status"], "completed")
        self.assertEqual(run["provider"], "openai")
        self.assertEqual(run["api_version"], "responses-v1")
        self.assertEqual(run["kind"], "injected_transport")
        self.assertEqual(run["budget"]["known_cost_nanousd"], 400000)
        self.assertEqual(run["usage"]["total_tokens"], 120)
        self.assertEqual(run["usage"]["reasoning_tokens"], 10)
        self.assertEqual(run["budget"]["unresolved_reservations"], [])
        self.assertEqual(json.loads((Path(run["run_dir"]) / "run.json").read_text()), run)
        self.assertTrue((Path(run["run_dir"]) / "submission.json").exists())
        state = BudgetLedger(self.ledger, 1, rates=OPENAI_MODEL_RATES).snapshot()
        self.assertEqual(state["committed_nanousd"], 400000)

    def test_reservation_precedes_paid_call_and_count_payload_is_whitelisted(self):
        count = Mock(return_value={"input_tokens": 100})
        def paid(payload):
            state = json.loads(self.ledger.read_text())
            self.assertEqual(state["entries"][0]["status"], "reserved")
            self.assertEqual(state["entries"][0]["reserved_nanousd"], 42298000)
            self.assertEqual(payload["reasoning"], {"effort": "medium"})
            self.assertEqual(payload["service_tier"], "default")
            self.assertEqual(payload["prompt_cache_options"], {"mode": "explicit"})
            self.assertFalse(payload["store"])
            self.assertIn("reasoning.encrypted_content", payload["include"])
            self.assertNotIn("temperature", payload)
            return response()
        self.run_case(request_fn=paid, count_fn=count)
        self.assertEqual(set(count.call_args.args[0]), {"model", "instructions", "input", "tools", "tool_choice", "reasoning"})

    def test_both_models_and_all_real_cases_keep_reference_out_of_candidate(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                run = evaluate_openai_case(case, "gpt-6-luna", self.root, budget_usd=1, ledger_path=self.ledger,
                    request_fn=Mock(return_value=response(json.dumps(case["expected"]), model="gpt-6-luna")),
                    count_fn=Mock(return_value={"input_tokens": 100}))
                self.assertEqual(run["execution_status"], "completed")
                candidate = json.loads((Path(run["run_dir"]) / "candidate.json").read_text())
                self.assertEqual(set(candidate), {"id", "title", "instructions", "documents"})
                self.assertNotIn(case["title"], run["turns"][0]["request"]["input"][0]["content"])

    def test_shared_ledger_has_no_global_rate_mutation(self):
        before = deepcopy(MODEL_RATES)
        claude = BudgetLedger(self.ledger, 1)
        claude.reserve(model="claude-sonnet-5-5", input_tokens=100, max_output_tokens=2000, run_id="claude", turn=1)
        self.run_case()
        state = claude.snapshot()
        self.assertEqual(len(state["entries"]), 2)
        self.assertEqual(MODEL_RATES, before)
        self.assertGreater(state["committed_nanousd"], 20000000)

    def test_budget_refuses_request_before_paid_call(self):
        paid = Mock()
        run = self.run_case(budget_usd=0.001, request_fn=paid)
        self.assertEqual(run["execution_status"], "budget_exhausted")
        paid.assert_not_called()

    def test_count_failure_and_high_context_do_not_reserve(self):
        for count in (Mock(side_effect=TimeoutError()), Mock(return_value={"input_tokens": True}),
                      Mock(return_value={"input_tokens": 200001})):
            paid = Mock()
            self.run_case(request_fn=paid, count_fn=count)
            paid.assert_not_called()
            self.assertEqual(BudgetLedger(self.ledger, 1).snapshot()["entries"], [])

    def test_timeout_is_not_retried_and_reservation_survives(self):
        paid = Mock(side_effect=TimeoutError("secret exception must not leak"))
        run = self.run_case(request_fn=paid)
        self.assertEqual(paid.call_count, 1)
        self.assertEqual(run["execution_status"], "transport_error")
        self.assertEqual(len(run["budget"]["unresolved_reservations"]), 1)
        self.assertNotIn("secret exception", json.dumps(run))
        self.assertEqual(BudgetLedger(self.ledger, 1).snapshot()["entries"][0]["status"], "reserved")

    def test_http_error_records_status_without_body_or_retry(self):
        paid = Mock(side_effect=urllib.error.HTTPError(RESPONSES_URL, 429, "private detail", None, None))
        run = self.run_case(request_fn=paid)
        self.assertEqual(run["turns"][0]["error"]["http_status"], 429)
        self.assertEqual(paid.call_count, 1)
        self.assertNotIn("private detail", json.dumps(run))

    def test_unknown_usage_model_tier_and_mode_retain_reservation(self):
        for changes in ({"usage": None}, {"model": "unknown"}, {"model": []}, {"service_tier": "priority"},
                        {"service_tier": None}, {"reasoning": {"mode": "pro"}}, {"reasoning": []},
                        {"tool_usage": {"web_search": {"num_requests": 1}}}):
            with self.subTest(changes=changes):
                run = self.run_case(request_fn=Mock(return_value=response(**changes)))
                self.assertEqual(run["execution_status"], "usage_unavailable")
                self.assertEqual(len(run["budget"]["unresolved_reservations"]), 1)

    def test_incomplete_refusal_unknown_status_and_malformed_json(self):
        fixtures = [(response(status="incomplete"), "api_incomplete"),
                    (response(status="queued"), "invalid_api_response"),
                    (response(status=None), "invalid_api_response"),
                    (response(output=[{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]), "refused"),
                    (response("```json\n{}\n```"), "invalid_submission"),
                    (response('{"a":1,"a":2}'), "invalid_submission"),
                    (response(output=[{"type": "unexpected_tool"}]), "invalid_api_response")]
        for fixture, expected in fixtures:
            with self.subTest(expected=expected):
                run = self.run_case(request_fn=Mock(return_value=fixture))
                self.assertEqual(run["execution_status"], expected)
                self.assertEqual(run["budget"]["unresolved_reservations"], [])

    def test_reasoning_and_tool_outputs_replay_and_arguments_are_bounded(self):
        reasoning = {"type": "reasoning", "id": "rs_mock", "summary": [], "encrypted_content": "opaque-content"}
        call = {"type": "function_call", "call_id": "call1", "name": "read_document", "arguments": '{"document_id":"GEO-B"}'}
        paid = Mock(side_effect=[response(output=[reasoning, call]), response()])
        run = self.run_case(request_fn=paid)
        self.assertEqual(run["execution_status"], "completed")
        history = paid.call_args_list[1].args[0]["input"]
        self.assertEqual(history[1:3], [reasoning, call])
        self.assertEqual(history[3]["type"], "function_call_output")
        self.assertEqual(history[3]["call_id"], "call1")
        self.assertTrue(json.loads(history[3]["output"])["ok"])
        self.assertEqual(run["turns"][0]["tool_calls"][0]["name"], "read_document")

    def test_bad_arguments_return_error_and_duplicate_ids_stop(self):
        call = {"type": "function_call", "call_id": "call1", "name": "calculate", "arguments": '{"expression":"1","expression":"2"}'}
        run = self.run_case(request_fn=Mock(side_effect=[response(output=[call]), response()]))
        self.assertFalse(run["turns"][0]["tool_calls"][0]["result"]["ok"])
        run = self.run_case(request_fn=Mock(return_value=response(output=[call, call])))
        self.assertEqual(run["termination_reason"], "missing_or_duplicate_call_id")

    def test_turn_limit_and_returned_known_model_mismatch(self):
        call = {"type": "function_call", "call_id": "call1", "name": "list_documents", "arguments": '{}'}
        run = self.run_case(request_fn=Mock(return_value=response(output=[call])), max_turns=1)
        self.assertEqual(run["termination_reason"], "max_turns_exhausted")
        run = self.run_case(request_fn=Mock(return_value=response(model="gpt-6-luna")))
        self.assertEqual(run["termination_reason"], "returned_model_does_not_match_requested_model")
        self.assertEqual(run["budget"]["unresolved_reservations"], [])

    def test_actual_excess_cost_is_recorded_then_stops(self):
        usage = response()["usage"]
        usage.update(input_tokens=100000, total_tokens=100020)
        run = self.run_case(request_fn=Mock(return_value=response(usage=usage)))
        self.assertEqual(run["execution_status"], "budget_stopped")
        self.assertEqual(run["budget"]["known_cost_nanousd"], 200200000)
        self.assertEqual(run["budget"]["unresolved_reservations"], [])

    def test_missing_key_and_invalid_options_never_call_network(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            run = evaluate_openai_case(self.cases[0], MODEL, self.root, budget_usd=1, ledger_path=self.ledger)
        self.assertEqual(run["execution_status"], "configuration_error")
        self.assertFalse(self.ledger.exists())
        for kwargs in ({"budget_usd": 36}, {"max_turns": True}, {"max_output_tokens": 10}, {"count_fn": None}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.run_case(**kwargs)

    def test_secrets_redacted_everywhere(self):
        secret = "sk-test-current-secret"
        with patch.dict(os.environ, {"OPENAI_API_KEY": secret}):
            run = self.run_case(request_fn=Mock(return_value=response(json.dumps({"rationale": secret, "api_key": "another-key"}))))
        serialized = json.dumps(run)
        self.assertNotIn(secret, serialized)
        self.assertNotIn("another-key", serialized)
        for path in Path(run["run_dir"]).glob("*.json"):
            self.assertNotIn(secret, path.read_text())


class OpenAIUsageAndTransportTests(unittest.TestCase):
    def test_cached_and_reasoning_tokens_are_not_double_counted(self):
        usage = {"input_tokens": 12000, "output_tokens": 100, "total_tokens": 12100,
                 "input_tokens_details": {"cached_tokens": 4000, "cache_write_tokens": 7000,
                    "cache_write_tokens_details": {"ttl_30m_tokens": 3000, "ttl_12h_tokens": 4000}},
                 "output_tokens_details": {"reasoning_tokens": 80}}
        self.assertEqual(_known_openai_cost(MODEL, usage), 30900000)
        self.assertEqual(_known_openai_cost("gpt-6-luna", usage), 1565000)
        for changed in ({"total_tokens": 12000}, {"input_tokens": True}, {"input_tokens": 200001},
                        {"input_tokens_details": {"cached_tokens": 12001}},
                        {"output_tokens_details": {"reasoning_tokens": 101}},
                        {"input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 100}}):
            with self.subTest(changed=changed):
                self.assertIsNone(_known_openai_cost(MODEL, {**usage, **changed}))

    def test_transport_has_fixed_url_no_redirect_and_bounded_body(self):
        fake = Mock()
        fake.read.return_value = b'{"input_tokens":10}'
        manager = Mock()
        manager.__enter__ = Mock(return_value=fake)
        manager.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = manager
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-fixture"}), patch("urllib.request.build_opener", return_value=opener) as builder:
            self.assertEqual(_live_openai_post(INPUT_TOKENS_URL, {"model": MODEL}), {"input_tokens": 10})
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url, INPUT_TOKENS_URL)
            self.assertEqual(request.headers["Authorization"], "Bearer sk-fixture")
            self.assertEqual(builder.call_args.args[0].__class__.__name__, "_NoRedirects")
            with self.assertRaises(ValueError):
                _live_openai_post("https://example.com", {})
