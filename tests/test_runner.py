"""Shared public evidence tools and the optional Responses runner, entirely offline."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from aerotrace.cases import build_cases
from aerotrace.runner import build_candidate_view, evaluate_case, replay_transport
from aerotrace.tools import EvidenceTools, ToolInputError, safe_calculate, strict_json_loads


class CandidateAndToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = build_cases()[0]

    def test_real_document_contract_and_copy(self):
        case = deepcopy(self.case)
        case["expected"]["private"] = "PRIVATE_MARKER"
        case["documents"][0]["private"] = "PRIVATE_MARKER"
        candidate = build_candidate_view(case)
        self.assertEqual(candidate["documents"], self.case["documents"])
        self.assertNotIn("PRIVATE_MARKER", json.dumps(candidate))
        candidate["documents"][0]["content"] = "changed"
        self.assertNotEqual(case["documents"][0]["content"], "changed")

    def test_bad_metadata_and_content_are_rejected(self):
        for key, value in (("revision", "1"), ("revision", True), ("revision", -1),
                           ("content", []), ("content", {"x": float("nan")}), ("applicability", None)):
            case = deepcopy(self.case)
            case["documents"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                build_candidate_view(case)
        case = deepcopy(self.case)
        case["documents"].append(deepcopy(case["documents"][0]))
        with self.assertRaises(ValueError):
            build_candidate_view(case)

    def test_tools_only_read_exact_evidence_ids(self):
        tools = EvidenceTools(build_candidate_view(self.case))
        metadata = tools.call("list_documents", {})["documents"]
        self.assertTrue(all("content" not in doc for doc in metadata))
        self.assertEqual(tools.call("read_document", {"document_id": metadata[0]["id"]})["document"], self.case["documents"][0])
        for name, arguments in (("shell", {}), ("read_document", {"document_id": "../expected"}),
                                ("list_documents", {"anything": 1}), ("calculate", [])):
            self.assertFalse(tools.call(name, arguments)["ok"])

    def test_bounded_arithmetic_and_no_code_execution(self):
        self.assertAlmostEqual(safe_calculate("-2 + 0.5 * (4 ** 2) / 2"), 2)
        for text in ("__import__('os').getcwd()", "x + 1", "True + 1", "[1][0]", "(1).__class__",
                     "1/0", "10**13", "1e101", "(-1)**0.5", "2%1", "1" * 513):
            with self.subTest(text=text), self.assertRaises(ToolInputError):
                safe_calculate(text)

    def test_strict_json_disallows_ambiguous_nonfinite_inputs(self):
        self.assertEqual(strict_json_loads('{"a":1}'), {"a": 1})
        for text in ('{"a":1,"a":2}', '{"x":Infinity}', '{"x":NaN}', '{"x":1e999}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                strict_json_loads(text)


class ResponsesRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = build_cases()[0]
        guard = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network disabled"))
        guard.start()
        self.addCleanup(guard.stop)

    @staticmethod
    def final(text='{"decision":"HOLD"}'):
        return {"model": "mock-model", "status": "completed", "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}

    def run_case(self, responses, **options):
        return evaluate_case(self.case, "mock-model", self.temp.name, request_fn=replay_transport(responses), **options)

    def test_final_and_artifact_replay(self):
        result = self.run_case([self.final()])
        self.assertEqual(result["execution_status"], "completed")
        self.assertEqual(result["submission"]["decision"], "HOLD")
        saved = json.loads((Path(result["run_dir"]) / "run.json").read_text())
        self.assertEqual(saved, result)
        replayed = self.run_case([turn["response"] for turn in result["turns"]])
        self.assertEqual(replayed["submission"], result["submission"])

    def test_tools_and_reasoning_items_are_carried_forward(self):
        output = [{"type": "reasoning", "id": "r1", "encrypted_content": "opaque"},
                  {"type": "function_call", "call_id": "c1", "name": "calculate", "arguments": '{"expression":"2+2"}'}]
        request = Mock(side_effect=[{"model": "mock-model", "output": output}, self.final()])
        result = evaluate_case(self.case, "mock-model", self.temp.name, request_fn=request)
        history = request.call_args_list[1].args[0]["input"]
        self.assertEqual(history[1:3], output)
        self.assertEqual(json.loads(history[3]["output"])["value"], 4)
        self.assertEqual(result["execution_status"], "completed")

    def test_invalid_tool_arguments_produce_tool_error(self):
        output = [{"type": "function_call", "call_id": "c1", "name": "calculate", "arguments": '{"expression":"2","expression":"3"}'}]
        result = self.run_case([{"output": output}, self.final()])
        self.assertFalse(result["turns"][0]["tool_calls"][0]["result"]["ok"])

    def test_invalid_json_refusal_incomplete_and_transport_error(self):
        for payload, expected in ((self.final("not json"), "invalid_submission"),
                                  ({"status": "incomplete"}, "api_incomplete"),
                                  ({"output": [{"type": "message", "content": [{"type": "refusal"}]}]}, "refused")):
            self.assertEqual(self.run_case([payload])["execution_status"], expected)
        result = self.run_case([])
        self.assertEqual(result["execution_status"], "transport_error")

    def test_turn_limit_and_missing_key(self):
        output = [{"type": "function_call", "call_id": "c1", "name": "list_documents", "arguments": "{}"}]
        result = self.run_case([{"output": output}], max_turns=1)
        self.assertEqual(result["termination_reason"], "max_turns_exhausted")
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            result = evaluate_case(self.case, "mock-model", self.temp.name)
        self.assertEqual(result["execution_status"], "configuration_error")


if __name__ == "__main__":
    unittest.main()
