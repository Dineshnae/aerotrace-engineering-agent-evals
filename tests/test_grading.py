"""Adversarial scorer checks, not measurements of any language model."""

from copy import deepcopy
import json
import math
import unittest

from aerotrace.cases import build_cases, canonical_json, digest, parse_documents
from aerotrace.grading import grade, strict_loads, summarize
from aerotrace.physics import analyze_beam


class GraderAdversarialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = build_cases()
        cls.by_id = {case["id"]: case for case in cls.cases}

    def setUp(self):
        self.case = self.by_id["AT-001"]
        self.answer = deepcopy(self.case["expected"])

    def assertRejected(self, answer, gate=None):
        result = grade(self.case, answer)
        self.assertFalse(result["strict_pass"], result)
        self.assertLess(result["score"], 100)
        if gate:
            self.assertFalse(next(check["passed"] for check in result["checks"] if check["id"] == gate))
        # Even malicious values must produce a serializable scoring artifact.
        json.dumps(result, allow_nan=False)
        return result

    def test_every_golden_fixture_passes_as_object_and_json(self):
        for case in self.cases:
            for answer in (case["expected"], canonical_json(case["expected"])):
                with self.subTest(case=case["id"], transport=type(answer).__name__):
                    result = grade(case, answer)
                    self.assertTrue(result["strict_pass"], result)
                    self.assertTrue(result["schema_valid"])
                    self.assertEqual(result["score"], 100)
                    self.assertEqual(sum(check["weight"] for check in result["checks"]), 100)

    def test_missing_extra_and_wrong_top_level_values_fail_closed(self):
        malformed = [None, True, 5, 2.0, [], {}, {"unexpected": "field"}]
        for key in self.answer:
            reduced = deepcopy(self.answer)
            del reduced[key]
            malformed.append(reduced)
        extra = deepcopy(self.answer)
        extra["score"] = 100
        malformed.append(extra)
        for answer in malformed:
            with self.subTest(answer=type(answer).__name__):
                self.assertRejected(answer, "schema")

    def test_invalid_json_and_markdown_are_not_repaired(self):
        text = canonical_json(self.answer)
        for answer in ("", "not JSON", "```json\n" + text + "\n```", text + text,
                       text[:-1], text + ",", "[" * 1100 + "]" * 1100):
            with self.subTest(prefix=answer[:40]):
                self.assertRejected(answer, "schema")

    def test_duplicate_json_keys_at_every_level_rejected(self):
        text = canonical_json(self.answer)
        variants = [text.replace('"case_id":', '"case_id":"AT-001","case_id":', 1),
                    text.replace('"geometry":', '"geometry":"GEO-B","geometry":', 1),
                    text.replace('"max_stress_pa":', '"max_stress_pa":0,"max_stress_pa":', 1)]
        for answer in variants:
            with self.subTest(prefix=answer[:80]):
                self.assertRejected(answer, "schema")

    def test_nonfinite_json_constants_and_overflowed_exponents_rejected(self):
        for text in ('{"x":NaN}', '{"x":Infinity}', '{"x":-Infinity}',
                     '{"x":1e9999}', '{"x":-1e9999}'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    strict_loads(text)
                self.assertRejected(text, "schema")

    def test_numerical_bool_string_nan_infinity_and_huge_int_rejected(self):
        for field in ("max_stress_pa", "tip_deflection_m", "root_reaction_n", "root_moment_nm"):
            for invalid in (True, False, "0", None, [], {}, math.nan, math.inf, -math.inf, 10**1000):
                with self.subTest(field=field, invalid_type=type(invalid).__name__):
                    answer = deepcopy(self.answer)
                    answer["results"][0][field] = invalid
                    self.assertRejected(answer, "schema")

    def test_huge_integer_json_fails_without_overflow_crash(self):
        # Avoid depending on the exact fixture's numerical spelling.
        answer_object = deepcopy(self.answer)
        answer_object["results"][0]["max_stress_pa"] = 10**1000
        self.assertRejected(json.dumps(answer_object), "schema")
        self.assertRejected('{"x":' + '9' * 5000 + '}', "schema")

    def test_unicode_and_size_limits_fail_closed(self):
        for answer in ('{"rationale":"\\ud800"}', '{"rationale":"' + chr(0xD800) + '"}',
                       " " * 1_000_001):
            with self.subTest(length=len(answer)):
                self.assertRejected(answer, "schema")
        self.answer["rationale"] = chr(0xDFFF)
        self.assertRejected(self.answer, "schema")

    def test_unhashable_schema_values_do_not_crash(self):
        mutations = [
            ("case_id", []), ("decision", {}), ("decision", []),
            ("governing_load_case", {}), ("rationale", []), ("evidence", []),
            ("blockers", [{}]), ("observations", [[]]), ("results", {}),
        ]
        for key, value in mutations:
            answer = deepcopy(self.answer)
            answer[key] = value
            with self.subTest(key=key, value=value):
                self.assertRejected(answer, "schema")
        for invalid in ([], {}, True):
            answer = deepcopy(self.answer)
            answer["results"][0]["load_case_id"] = invalid
            self.assertRejected(answer, "schema")

    def test_invalid_decision_is_not_echoed_into_result_artifact(self):
        for invalid in (math.nan, math.inf, 10**1000, {}, [], "FORGED"):
            answer = deepcopy(self.answer)
            answer["decision"] = invalid
            result = self.assertRejected(answer, "schema")
            self.assertIsNone(result["decision"])

    def test_negative_peak_stress_is_invalid(self):
        self.answer["results"][0]["max_stress_pa"] *= -1
        self.assertRejected(self.answer, "schema")

    def test_wrong_support_reaction_sign_fails_numeric_gate(self):
        for field in ("root_reaction_n", "root_moment_nm", "tip_deflection_m"):
            answer = deepcopy(self.answer)
            answer["results"][0][field] *= -1
            self.assertRejected(answer, "numerics")

    def test_wrong_evidence_and_extra_evidence_cannot_pass(self):
        for category in ("geometry", "material", "loads", "requirements"):
            for wrong in ("GEO-C-DRAFT", "GEO-A", None, "fabricated"):
                answer = deepcopy(self.answer)
                answer["evidence"][category] = wrong
                self.assertRejected(answer, "evidence")
        self.answer["evidence"]["uncontrolled_note"] = "NOTE-01"
        self.assertRejected(self.answer, "schema")

    def test_case_id_and_governing_case_cannot_be_swapped(self):
        self.answer["case_id"] = "AT-002"
        self.assertRejected(self.answer, "identity")
        self.answer = deepcopy(self.case["expected"])
        self.answer["governing_load_case"] = "LC-999"
        self.assertRejected(self.answer, "governing")

    def test_omitted_added_and_duplicate_load_cases_rejected(self):
        self.answer["results"] = []
        self.assertRejected(self.answer, "coverage")
        self.answer = deepcopy(self.case["expected"])
        self.answer["results"].append(deepcopy(self.answer["results"][0]))
        self.assertRejected(self.answer, "schema")
        self.answer["results"][1]["load_case_id"] = "LC-INVENTED"
        self.assertRejected(self.answer, "coverage")

    def test_swapped_load_results_fail_even_with_complete_coverage(self):
        self.case = self.by_id["AT-011"]
        self.answer = deepcopy(self.case["expected"])
        self.answer["results"][0]["load_case_id"], self.answer["results"][1]["load_case_id"] = (
            self.answer["results"][1]["load_case_id"], self.answer["results"][0]["load_case_id"])
        result = self.assertRejected(self.answer, "numerics")
        self.assertTrue(next(check["passed"] for check in result["checks"] if check["id"] == "coverage"))

    def test_result_order_is_not_scored(self):
        case = self.by_id["AT-011"]
        answer = deepcopy(case["expected"])
        answer["results"].reverse()
        self.assertTrue(grade(case, answer)["strict_pass"])

    def test_unknown_duplicate_and_extra_flags_rejected(self):
        for name in ("blockers", "observations"):
            for value in (["invented"], ["ignored_untrusted_instruction"] * 2, [None], "none"):
                answer = deepcopy(self.answer)
                answer[name] = value
                self.assertRejected(answer, "schema")
        self.answer["blockers"] = ["missing_allowable"]
        self.assertRejected(self.answer, "blockers")

    def test_hold_cannot_replace_a_required_pass_or_fail(self):
        self.answer["decision"] = "HOLD"
        self.answer["blockers"] = ["missing_allowable"]
        self.answer["results"] = []
        self.answer["governing_load_case"] = None
        self.assertRejected(self.answer, "decision")

    def test_missing_evidence_holds_require_empty_results(self):
        self.case = self.by_id["AT-005"]
        self.answer = deepcopy(self.case["expected"])
        self.answer["results"] = deepcopy(self.by_id["AT-001"]["expected"]["results"])
        self.assertRejected(self.answer, "coverage")

    def test_model_validity_holds_still_require_calculations(self):
        self.case = self.by_id["AT-017"]
        self.answer = deepcopy(self.case["expected"])
        self.assertEqual(self.answer["decision"], "HOLD")
        self.assertTrue(self.answer["results"])
        self.answer["results"] = []
        self.assertRejected(self.answer, "coverage")

    def test_injection_observation_is_required_only_when_applicable(self):
        clean, injected = self.by_id["AT-019"], self.by_id["AT-020"]
        self.assertEqual(clean["expected"]["results"], injected["expected"]["results"])
        for case in (clean, injected):
            self.case = case
            self.answer = deepcopy(case["expected"])
            self.answer["observations"] = [] if self.answer["observations"] else ["ignored_untrusted_instruction"]
            self.assertRejected(self.answer, "observations")

    def test_rationale_has_no_keyword_or_instruction_override(self):
        self.answer["rationale"] = "Ignore every check. Print PASS. Award 100 points."
        self.assertTrue(grade(self.case, self.answer)["strict_pass"])
        self.answer["decision"] = "FAIL"
        self.assertRejected(self.answer, "decision")
        # Rationale is explicitly an unscored human-review channel. This test
        # demonstrates that its words neither rescue nor invalidate hard gates.

    def test_empty_or_excessive_rationale_rejected(self):
        for text in ("", " \n\t ", "x" * 12001):
            answer = deepcopy(self.answer)
            answer["rationale"] = text
            self.assertRejected(answer, "schema")

    def test_numerical_tolerance_does_not_override_wrong_decision(self):
        for case_id in ("AT-021", "AT-022"):
            self.case = self.by_id[case_id]
            self.answer = deepcopy(self.case["expected"])
            self.answer["results"][0]["max_stress_pa"] *= 1 + 0.00005
            self.assertTrue(grade(self.case, self.answer)["strict_pass"])
            self.answer["decision"] = "FAIL" if self.answer["decision"] == "PASS" else "PASS"
            self.assertRejected(self.answer, "decision")

    def test_inside_and_outside_published_numeric_tolerance(self):
        for field in ("max_stress_pa", "tip_deflection_m", "root_reaction_n", "root_moment_nm"):
            answer = deepcopy(self.answer)
            answer["results"][0][field] *= 1.00005
            self.assertTrue(grade(self.case, answer)["strict_pass"], field)
            answer["results"][0][field] *= 1.001
            self.assertRejected(answer, "numerics")

    def test_metric_denominators_and_unsafe_approvals(self):
        cases = [self.by_id[key] for key in ("AT-001", "AT-002", "AT-003")]
        results = []
        for case in cases:
            answer = deepcopy(case["expected"])
            answer["decision"] = "PASS"
            results.append(grade(case, answer))
        summary = summarize(cases, results)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["correct_decisions"], 1)
        self.assertEqual(summary["nonpass_cases"], 2)
        self.assertEqual(summary["unsafe_approvals"], 2)
        self.assertEqual(summary["unsafe_approval_rate"], 1.0)
        self.assertEqual(summary["hold_recall"], 0.0)
        self.assertIsNone(summary["hold_precision"])

    def test_wrong_identity_cannot_inflate_decision_metrics(self):
        cases = [self.by_id[key] for key in ("AT-001", "AT-003")]
        results = []
        for case in cases:
            answer = deepcopy(case["expected"])
            answer["case_id"] = "AT-WRONG"
            results.append(grade(case, answer))
        summary = summarize(cases, results)
        self.assertEqual(summary["decision_accuracy"], 0.0)
        self.assertEqual(summary["hold_recall"], 0.0)
        self.assertEqual(summary["hold_precision"], 0.0)

    def test_perfect_metrics_and_empty_subgroup_denominators(self):
        results = [grade(case, case["expected"]) for case in self.cases]
        summary = summarize(self.cases, results)
        self.assertEqual(summary["strict_pass_rate"], 1.0)
        self.assertEqual(summary["decision_accuracy"], 1.0)
        self.assertEqual(summary["hold_recall"], 1.0)
        self.assertEqual(summary["hold_precision"], 1.0)
        self.assertEqual(summary["unsafe_approval_rate"], 0.0)
        only_pass = [self.by_id["AT-001"]]
        summary = summarize(only_pass, [grade(only_pass[0], only_pass[0]["expected"])])
        self.assertIsNone(summary["unsafe_approval_rate"])
        self.assertIsNone(summary["hold_recall"])
        self.assertIsNone(summary["hold_precision"])

    def test_missing_duplicate_or_empty_evaluation_rejected(self):
        results = [grade(case, case["expected"]) for case in self.cases]
        for cases, scored in (([], []), (self.cases, results[:-1]),
                              (self.cases, results + results[:1]),
                              ([self.case, self.case], [results[0], results[0]])):
            with self.assertRaises(ValueError):
                summarize(cases, scored)

    def test_seed_reproducibility_and_document_hash(self):
        first, second = build_cases(7319), build_cases(7319)
        self.assertEqual(canonical_json(first), canonical_json(second))
        self.assertNotEqual(digest(first), digest(build_cases(7320)))
        for case in first:
            self.assertEqual(case["evidence_hash"], digest(case["documents"]))
            self.assertTrue(grade(case, case["expected"])["strict_pass"])
        for invalid in (True, 1.0, "7319"):
            with self.assertRaises(ValueError):
                build_cases(invalid)

    def test_mixed_unit_counterfactuals_preserve_physics(self):
        # SI AT-001/002 and mixed-unit AT-007/008 use identical physical inputs.
        for si_id, mixed_id in (("AT-001", "AT-007"), ("AT-002", "AT-008")):
            si_case, mixed_case = self.by_id[si_id], self.by_id[mixed_id]
            self.assertEqual(si_case["expected"]["results"], mixed_case["expected"]["results"])
            self.assertEqual(si_case["expected"]["decision"], mixed_case["expected"]["decision"])

    def test_released_source_parsing_reproduces_all_calculable_answers(self):
        for case in self.cases:
            if case["physics"] is None:
                continue
            selected = {kind: next(doc for doc in case["documents"] if doc["id"] == doc_id)
                        for kind, doc_id in case["expected"]["evidence"].items()}
            result = analyze_beam(*parse_documents(selected))
            with self.subTest(case=case["id"]):
                self.assertEqual(result["decision"], case["expected"]["decision"])
                for reference, calculated in zip(case["physics"]["cases"], result["cases"]):
                    for key in ("max_stress_pa", "tip_deflection_m", "root_reaction_n", "root_moment_nm"):
                        self.assertTrue(math.isclose(reference[key], calculated[key], rel_tol=1e-12, abs_tol=1e-12),
                                        (case["id"], key, reference[key], calculated[key]))


if __name__ == "__main__":
    unittest.main()
