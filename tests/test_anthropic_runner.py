"""Offline Claude protocol, accounting, concurrency and artifact regression tests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
import json
import multiprocessing
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import urllib.error

from aerotrace.anthropic_runner import (
    API_VERSION, BudgetExceeded, BudgetLedger, COUNT_TOKENS_URL, MESSAGES_URL,
    _atomic_json, _known_cost, _ledger_lock, _live_post, evaluate_claude_case,
)
from aerotrace.cases import build_cases
from aerotrace.runner import build_candidate_view

MODEL = "claude-sonnet-5-5"


def response(content=None, **changes):
    result = {"id": "msg_mock", "model": MODEL, "role": "assistant", "type": "message",
              "content": content if content is not None else [{"type": "text", "text": '{"decision":"HOLD"}'}],
              "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 20}}
    result.update(changes)
    return result


def reserve_in_process(arguments):
    path, index = arguments
    ledger = BudgetLedger(path, 0.1)
    try:
        return ledger.reserve(model=MODEL, input_tokens=100, max_output_tokens=2000,
                              run_id="process-" + str(index), turn=1)["id"]
    except BudgetExceeded:
        return None


class ClaudeRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = build_cases()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ledger = self.root / "ledger.json"
        self.case = deepcopy(self.cases[0])
        # An accidental live call must fail even if a local environment has a key.
        self.network = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network forbidden in test"))
        self.network.start()
        self.addCleanup(self.network.stop)

    def run_case(self, responses=None, **kwargs):
        options = {"budget_usd": 1, "ledger_path": self.ledger,
                   "request_fn": Mock(side_effect=responses or [response()]),
                   "count_fn": Mock(return_value={"input_tokens": 100})}
        options.update(kwargs)
        return evaluate_claude_case(self.case, MODEL, self.root, **options)

    def test_final_submission_and_durable_accounting(self):
        request = Mock(return_value=response())
        def counted(payload):
            self.assertNotIn("max_tokens", payload)
            self.assertEqual(payload["model"], MODEL)
            self.assertEqual(request.call_count, 0)
            return {"input_tokens": 100}
        result = self.run_case(request_fn=request, count_fn=counted)
        self.assertEqual(result["execution_status"], "completed")
        self.assertEqual(result["submission"], {"decision": "HOLD"})
        self.assertEqual(result["usage"]["total_tokens"], 120)
        self.assertEqual(result["returned_models"], [MODEL])
        self.assertEqual(result["budget"]["known_cost_nanousd"], 400000)
        run_dir = Path(result["run_dir"])
        self.assertEqual(json.loads((run_dir / "run.json").read_text()), result)
        self.assertEqual(json.loads((run_dir / "candidate.json").read_text()), build_candidate_view(self.case))
        state = BudgetLedger(self.ledger, 1).snapshot()
        self.assertEqual(state["entries"][0]["status"], "settled")
        self.assertEqual(state["committed_nanousd"], 400000)

    def test_reservation_exists_before_paid_call(self):
        def request(payload):
            state = json.loads(self.ledger.read_text())
            entry = state["entries"][0]
            self.assertEqual(entry["status"], "reserved")
            self.assertEqual(entry["padded_input_tokens"], 1149)
            self.assertEqual(entry["reserved_nanousd"], 22298000)
            return response()
        self.assertEqual(self.run_case(request_fn=request)["execution_status"], "completed")

    def test_tools_roundtrip_preserves_raw_content_and_results(self):
        doc = self.case["documents"][0]
        blocks = [{"type": "thinking", "thinking": "mock opaque content", "signature": "sig"},
                  {"type": "tool_use", "id": "list1", "name": "list_documents", "input": {}},
                  {"type": "tool_use", "id": "read1", "name": "read_document", "input": {"document_id": doc["id"]}},
                  {"type": "tool_use", "id": "calc1", "name": "calculate", "input": {"expression": "2 * (3 + 4)"}}]
        requests = []
        def request(payload):
            requests.append(deepcopy(payload))
            return response(blocks, stop_reason="tool_use") if len(requests) == 1 else response()
        result = self.run_case(request_fn=request)
        self.assertEqual(result["execution_status"], "completed")
        self.assertEqual(result["turns"][0]["response"]["content"], blocks)
        self.assertEqual(requests[1]["messages"][1], {"role": "assistant", "content": blocks})
        outputs = requests[1]["messages"][2]["content"]
        self.assertEqual([item["tool_use_id"] for item in outputs], ["list1", "read1", "calc1"])
        self.assertEqual(json.loads(outputs[1]["content"])["document"], doc)
        self.assertEqual(json.loads(outputs[2]["content"])["value"], 14)
        self.assertTrue(all(not item["is_error"] for item in outputs))
        for payload in requests:
            self.assertFalse({"temperature", "top_p", "top_k", "cache_control", "speed"} & set(payload))
            self.assertEqual({tool["name"] for tool in payload["tools"]}, {"list_documents", "read_document", "calculate"})

    def test_tool_errors_are_returned_without_execution(self):
        calls = [
            {"type": "tool_use", "id": "a", "name": "bash", "input": {"command": "whoami"}},
            {"type": "tool_use", "id": "b", "name": "read_document", "input": {"document_id": "../expected"}},
            {"type": "tool_use", "id": "c", "name": "calculate", "input": {"expression": "__import__('os').getcwd()"}},
            {"type": "tool_use", "id": "d", "name": "calculate", "input": "bad"},
        ]
        result = self.run_case([response(calls, stop_reason="tool_use"), response()])
        self.assertEqual(result["execution_status"], "completed")
        self.assertTrue(all(not item["result"]["ok"] for item in result["turns"][0]["tool_calls"]))

    def test_all_real_cases_export_through_claude_without_private_fields(self):
        for original in self.cases:
            self.case = deepcopy(original)
            self.case["expected"]["private_test_marker"] = "NEVER_EXPOSE_REFERENCE"
            self.case["inputs"] = {"private_test_marker": "NEVER_EXPOSE_REFERENCE"}
            self.case["documents"][0]["private_test_marker"] = "NEVER_EXPOSE_REFERENCE"
            result = self.run_case()
            with self.subTest(case=original["id"]):
                self.assertEqual(result["execution_status"], "completed")
                self.assertNotIn("NEVER_EXPOSE_REFERENCE", json.dumps(result))
                exported = json.loads((Path(result["run_dir"]) / "candidate.json").read_text())
                self.assertEqual(exported["documents"], original["documents"])
                self.assertTrue(all(type(doc["revision"]) is int for doc in exported["documents"]))
        self.assertEqual(len(self.cases), 28)

    def test_strict_final_json_validation(self):
        for text in ('{"a":1,"a":2}', '{"value":NaN}', '[1,2]', '```json\n{}\n```', '', '{"x":1e999}'):
            with self.subTest(text=text):
                result = self.run_case([response([{"type": "text", "text": text}])])
                self.assertEqual(result["execution_status"], "invalid_submission")
                self.assertIsNone(result["submission"])

    def test_refusal_old_and_current_api_shapes(self):
        for payload in (response(stop_reason="refusal"),
                        response(stop_details={"type": "refusal", "category": "general_harms"}),
                        response([{"type": "refusal", "text": "declined"}])):
            with self.subTest(payload=payload):
                self.assertEqual(self.run_case([payload])["execution_status"], "refused")

    def test_max_turn_and_max_output_terminate(self):
        calls = [{"type": "tool_use", "id": "a", "name": "list_documents", "input": {}}]
        result = self.run_case([response(calls, stop_reason="tool_use")], max_turns=1)
        self.assertEqual(result["termination_reason"], "max_turns_exhausted")
        self.assertEqual(len(result["turns"]), 1)
        result = self.run_case([response(stop_reason="max_tokens")])
        self.assertEqual(result["termination_reason"], "max_output_tokens_exhausted")

    def test_tool_ids_limits_and_stop_reason_are_validated(self):
        call = {"type": "tool_use", "id": "a", "name": "list_documents", "input": {}}
        scenarios = [([call, call], "tool_use", "missing_or_duplicate_call_id"),
                     ([{**call, "id": None}], "tool_use", "missing_or_duplicate_call_id"),
                     ([{**call, "id": str(i)} for i in range(9)], "tool_use", "tool_call_limit"),
                     ([call], "end_turn", "unsupported_or_inconsistent_stop_reason"),
                     ([], "tool_use", "unsupported_or_inconsistent_stop_reason"),
                     ([], "pause_turn", "unsupported_or_inconsistent_stop_reason")]
        for content, stop_reason, expected in scenarios:
            with self.subTest(expected=expected):
                self.assertEqual(self.run_case([response(content, stop_reason=stop_reason)])["termination_reason"], expected)

    def test_missing_key_never_calls_network_or_creates_ledger(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            result = evaluate_claude_case(self.case, MODEL, self.root, budget_usd=1, ledger_path=self.ledger)
        self.assertEqual(result["execution_status"], "configuration_error")
        self.assertFalse(self.ledger.exists())

    def test_count_failure_does_not_reserve_or_generate(self):
        for count in (Mock(side_effect=TimeoutError("sensitive text")), Mock(return_value={"input_tokens": True}),
                      Mock(return_value={"input_tokens": -1}), Mock(return_value={})):
            request = Mock()
            result = self.run_case(count_fn=count, request_fn=request)
            self.assertEqual(result["termination_reason"], "token_count_failed_without_retry")
            request.assert_not_called()
        self.assertEqual(BudgetLedger(self.ledger, 1).snapshot()["entries"], [])

    def test_budget_refuses_paid_request(self):
        request = Mock()
        result = self.run_case(budget_usd=0.01, request_fn=request)
        self.assertEqual(result["execution_status"], "budget_exhausted")
        request.assert_not_called()
        self.assertEqual(BudgetLedger(self.ledger, 0.01).snapshot()["entries"], [])

    def test_timeout_reservation_survives_restart_and_blocks_next_call(self):
        request = Mock(side_effect=TimeoutError("secret-provider-body"))
        result = self.run_case(budget_usd=0.03, request_fn=request)
        self.assertEqual(result["execution_status"], "transport_error")
        self.assertEqual(request.call_count, 1)
        self.assertEqual(len(result["budget"]["unresolved_reservations"]), 1)
        state = BudgetLedger(self.ledger, 0.03).snapshot()
        self.assertEqual(state["entries"][0]["status"], "reserved")
        self.assertEqual(state["committed_nanousd"], 22298000)
        next_request = Mock()
        result = self.run_case(budget_usd=0.03, request_fn=next_request)
        self.assertEqual(result["execution_status"], "budget_exhausted")
        next_request.assert_not_called()

    def test_http_failure_is_not_retried_and_keeps_reservation(self):
        request = Mock(side_effect=urllib.error.HTTPError(MESSAGES_URL, 429, "sensitive", {}, None))
        result = self.run_case(request_fn=request)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(result["turns"][0]["error"]["http_status"], 429)
        self.assertEqual(BudgetLedger(self.ledger, 1).snapshot()["entries"][0]["status"], "reserved")

    def test_unknown_usage_or_returned_model_retains_reservation(self):
        for changes in ({"usage": None}, {"usage": {"input_tokens": 1}}, {"model": "unexpected-model"},
                        {"usage": {"input_tokens": True, "output_tokens": 0}}):
            with self.subTest(changes=changes):
                result = self.run_case([response(**changes)])
                self.assertEqual(result["execution_status"], "usage_unavailable")
                self.assertEqual(len(result["budget"]["unresolved_reservations"]), 1)

    def test_mismatched_known_model_settles_but_stops(self):
        result = self.run_case([response(model="claude-opus-5-5")])
        self.assertEqual(result["execution_status"], "invalid_api_response")
        self.assertEqual(result["budget"]["known_cost_nanousd"], 800000)
        self.assertEqual(result["budget"]["unresolved_reservations"], [])

    def test_actual_cost_above_reservation_is_recorded_and_stops(self):
        result = self.run_case([response(usage={"input_tokens": 1000000, "output_tokens": 20})])
        self.assertEqual(result["execution_status"], "budget_stopped")
        state = BudgetLedger(self.ledger, 1).snapshot()
        self.assertEqual(state["committed_nanousd"], 2000200000)
        self.assertGreater(state["committed_nanousd"], state["budget_nanousd"])

    def test_secrets_are_removed_from_all_artifacts_and_return_value(self):
        secret = "test-key-do-not-persist"
        payload = response([{"type": "text", "text": json.dumps({"rationale": secret, "api_key": "another-secret"})}],
                           authorization="another-secret", anthropic_api_key="another-secret")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": secret}):
            result = self.run_case([payload])
        text = json.dumps(result) + "".join(path.read_text() for path in self.root.rglob("*.json"))
        self.assertNotIn(secret, text)
        self.assertNotIn("another-secret", text)
        self.assertEqual(result["submission"]["api_key"], "[REDACTED]")

    def test_invalid_options_fail_before_transport(self):
        for changes in ({"budget_usd": 36}, {"budget_usd": float("nan")}, {"budget_usd": True},
                        {"max_turns": 0}, {"max_turns": True}, {"max_output_tokens": 10},
                        {"count_fn": None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_case(**changes)
        with self.assertRaises(ValueError):
            evaluate_claude_case(self.case, "model-without-pricing", self.root,
                                 budget_usd=1, ledger_path=self.ledger)

    def test_corrupt_ledger_fails_closed(self):
        self.ledger.write_text('{"schema_version":"wrong"}')
        request = Mock()
        result = self.run_case(request_fn=request)
        self.assertEqual(result["execution_status"], "ledger_error")
        request.assert_not_called()
        self.assertEqual(self.ledger.read_text(), '{"schema_version":"wrong"}')


class BudgetLedgerTests(unittest.TestCase):
    def test_transient_windows_rename_denial_recovers_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            path.write_text('{"old": true}', encoding="utf-8")
            real_replace = os.replace
            blocked = PermissionError("temporary sharing conflict")
            blocked.winerror = 5
            attempts = []
            def replace(source, destination):
                attempts.append(1)
                if len(attempts) < 3:
                    self.assertEqual(json.loads(path.read_text()), {"old": True})
                    raise blocked
                real_replace(source, destination)
            with patch("aerotrace.anthropic_runner.os.replace", side_effect=replace), patch("aerotrace.anthropic_runner.time.sleep"):
                _atomic_json(path, {"new": True})
            self.assertEqual(len(attempts), 3)
            self.assertEqual(json.loads(path.read_text()), {"new": True})

    def test_persistent_rename_denial_preserves_existing_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            previous = '{"committed": 123}'
            path.write_text(previous, encoding="utf-8")
            blocked = PermissionError("persistent sharing conflict")
            blocked.winerror = 32
            with patch("aerotrace.anthropic_runner.os.replace", side_effect=blocked) as replace, patch("aerotrace.anthropic_runner.time.sleep"):
                with self.assertRaises(PermissionError):
                    _atomic_json(path, {"committed": 456})
            self.assertEqual(replace.call_count, 40)
            self.assertEqual(path.read_text(), previous)
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_non_windows_permission_denial_is_not_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            with patch("aerotrace.anthropic_runner.os.replace", side_effect=PermissionError("denied")) as replace:
                with self.assertRaises(PermissionError):
                    _atomic_json(path, {})
            self.assertEqual(replace.call_count, 1)

    def test_threads_serialize_when_os_lock_is_process_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            shared = {"count": 0}
            def increment(_):
                with _ledger_lock(path):
                    value = shared["count"]
                    time.sleep(0.002)
                    shared["count"] = value + 1
            # Model an OS lock that admits callers in the same process. The
            # Python mutex must still protect the complete read/modify/write.
            with patch("aerotrace.anthropic_runner._process_lock", side_effect=lambda _: nullcontext()):
                with ThreadPoolExecutor(max_workers=12) as pool:
                    list(pool.map(increment, range(40)))
            self.assertEqual(shared["count"], 40)

    def test_threads_share_cap_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            with ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(reserve_in_process, [(str(path), i) for i in range(20)]))
            self.assertEqual(sum(value is not None for value in results), 4)
            state = BudgetLedger(path, 0.1).snapshot()
            self.assertEqual(len(state["entries"]), 4)
            self.assertLessEqual(state["committed_nanousd"], state["budget_nanousd"])

    def test_processes_share_cap_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            with multiprocessing.get_context("spawn").Pool(4) as pool:
                results = pool.map(reserve_in_process, [(str(path), i) for i in range(12)])
            self.assertEqual(sum(value is not None for value in results), 4)
            self.assertEqual(len(BudgetLedger(path, 0.1).snapshot()["entries"]), 4)

    def test_existing_cap_cannot_be_increased(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.json"
            BudgetLedger(path, 0.02)
            ledger = BudgetLedger(path, 35)
            self.assertEqual(ledger.snapshot()["budget_nanousd"], 20000000)
            with self.assertRaises(BudgetExceeded):
                ledger.reserve(model=MODEL, input_tokens=100, max_output_tokens=2000, run_id="a", turn=1)

    def test_usage_cache_prices_and_invalid_usage(self):
        usage = {"input_tokens": 100, "output_tokens": 20, "cache_creation_input_tokens": 30,
                 "cache_read_input_tokens": 40,
                 "cache_creation": {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 20}}
        self.assertEqual(_known_cost(MODEL, usage), 509000)
        self.assertIsNone(_known_cost(MODEL, {**usage, "cache_creation_input_tokens": 31}))
        self.assertIsNone(_known_cost(MODEL, {**usage, "speed": "fast"}))
        self.assertIsNone(_known_cost(MODEL, {**usage, "service_tier": "priority"}))
        self.assertIsNone(_known_cost(MODEL, {**usage, "inference_geo": "us"}))
        self.assertIsNone(_known_cost(MODEL, {**usage, "server_tool_use": {"web_search_requests": 1}}))
        self.assertIsNone(_known_cost([], usage))


class LiveTransportContractTests(unittest.TestCase):
    def test_fixed_url_headers_bounded_read_and_no_redirect_handler(self):
        fake = Mock()
        fake.__enter__ = Mock(return_value=fake)
        fake.__exit__ = Mock(return_value=False)
        fake.read.return_value = b'{"input_tokens":100}'
        opener = Mock()
        opener.open.return_value = fake
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "mock-key"}), patch("urllib.request.build_opener", return_value=opener) as builder:
            result = _live_post(COUNT_TOKENS_URL, {"model": MODEL, "messages": []})
        self.assertEqual(result, {"input_tokens": 100})
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, COUNT_TOKENS_URL)
        self.assertEqual(request.get_header("Authorization"), "Bearer mock-key")
        self.assertEqual(request.get_header("Anthropic-version"), API_VERSION)
        self.assertEqual(opener.open.call_count, 1)
        self.assertIsNone(builder.call_args.args[0].redirect_request(None, None, 302, None, None, "https://other.example"))
        with self.assertRaises(ValueError):
            _live_post("https://other.example/messages", {})


if __name__ == "__main__":
    unittest.main()
