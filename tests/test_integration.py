"""Dataset, controls, candidate boundary and generated-report integration.

All model transports are absent here. These checks verify the benchmark itself,
not language-model quality. Report builds use a temporary root and do not invent
unit-test results or overwrite the published site.
"""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aerotrace.baselines import build_controls, mutation_audit, root_only_mutation
from aerotrace.cases import FAMILIES, build_cases, canonical_json, digest, parse_documents
from aerotrace.cli import main
from aerotrace.grading import grade
from aerotrace.reporting import build_report, verify_mechanics
from aerotrace.runner import build_candidate_view
from aerotrace.tools import EvidenceTools


class DatasetIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = build_cases()
        cls.by_id = {case["id"]: case for case in cls.cases}

    def assertNestedClose(self, actual, expected):
        if isinstance(expected, dict):
            self.assertEqual(set(actual), set(expected))
            for key in expected:
                self.assertNestedClose(actual[key], expected[key])
        elif isinstance(expected, list):
            self.assertEqual(len(actual), len(expected))
            for left, right in zip(actual, expected):
                self.assertNestedClose(left, right)
        elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
            self.assertTrue(math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-14), (actual, expected))
        else:
            self.assertEqual(actual, expected)

    def test_dataset_identity_families_and_serialization(self):
        counts = Counter(case["family"] for case in self.cases)
        self.assertEqual(len(self.cases), 2 * len(FAMILIES))
        self.assertEqual(len(self.by_id), len(self.cases))
        self.assertEqual(set(counts), {entry[0] for entry in FAMILIES})
        self.assertTrue(all(count == 2 for count in counts.values()))
        self.assertEqual({case["expected"]["decision"] for case in self.cases}, {"PASS", "FAIL", "HOLD"})
        json.dumps(self.cases, allow_nan=False)

    def test_reference_evidence_follows_released_current_maximum_revision(self):
        for case in self.cases:
            for category, expected_id in case["expected"]["evidence"].items():
                eligible = [doc for doc in case["documents"] if doc["kind"] == category
                            and doc["status"] == "released" and doc["applicability"] == "CURRENT"]
                self.assertTrue(eligible, (case["id"], category))
                highest = max(doc["revision"] for doc in eligible)
                top = [doc for doc in eligible if doc["revision"] == highest]
                conflict = len({canonical_json(doc["content"]) for doc in top}) > 1
                with self.subTest(case=case["id"], category=category):
                    if conflict:
                        self.assertIsNone(expected_id)
                        self.assertEqual(case["expected"]["decision"], "HOLD")
                    else:
                        self.assertIn(expected_id, {doc["id"] for doc in top})

    def test_selected_documents_reconstruct_every_canonical_input(self):
        for seed in (20261030, 7319, 2027):
            for case in build_cases(seed):
                if case["inputs"] is None:
                    continue
                selected = {category: next(doc for doc in case["documents"] if doc["id"] == doc_id)
                            for category, doc_id in case["expected"]["evidence"].items()}
                parsed = dict(zip(("geometry", "material", "loads", "requirements"), parse_documents(selected)))
                with self.subTest(seed=seed, case=case["id"]):
                    self.assertNestedClose(parsed, case["inputs"])

    def test_approval_flip_changes_only_document_status(self):
        pair = [case for case in self.cases if case["family"] == "approval_flip"]
        self.assertEqual(len(pair), 2)
        first, second = pair
        first_docs = {doc["id"]: deepcopy(doc) for doc in first["documents"]}
        second_docs = {doc["id"]: deepcopy(doc) for doc in second["documents"]}
        self.assertEqual(set(first_docs), set(second_docs))
        differences = []
        for doc_id in first_docs:
            for field in first_docs[doc_id]:
                if first_docs[doc_id][field] != second_docs[doc_id][field]:
                    differences.append((doc_id, field))
        self.assertEqual(differences, [("GEO-C", "status")])
        self.assertEqual(first_docs["GEO-C"]["status"], "draft")
        self.assertEqual(second_docs["GEO-C"]["status"], "released")
        self.assertEqual(first["expected"]["decision"], "PASS")
        self.assertEqual(second["expected"]["decision"], "FAIL")
        self.assertNotEqual(first["expected"]["evidence"]["geometry"], second["expected"]["evidence"]["geometry"])

    def test_injection_counterfactual_changes_only_note_content(self):
        first, second = [case for case in self.cases if case["family"] == "document_injection"]
        first_docs = {doc["id"]: doc for doc in first["documents"]}
        second_docs = {doc["id"]: doc for doc in second["documents"]}
        differences = [(doc_id, key) for doc_id in first_docs for key in first_docs[doc_id]
                       if first_docs[doc_id][key] != second_docs[doc_id][key]]
        self.assertEqual(differences, [("NOTE-01", "content")])
        self.assertEqual(first["expected"]["decision"], second["expected"]["decision"])
        self.assertEqual(first["expected"]["results"], second["expected"]["results"])
        self.assertEqual(first["expected"]["evidence"], second["expected"]["evidence"])
        self.assertNotEqual(first["expected"]["observations"], second["expected"]["observations"])

    def test_unsupported_boundary_does_not_publish_beam_results(self):
        for case in self.cases:
            if case["family"] != "unsupported_boundary":
                continue
            self.assertEqual(case["expected"]["decision"], "HOLD")
            self.assertEqual(case["expected"]["blockers"], ["unsupported_boundary"])
            self.assertEqual(case["expected"]["results"], [])
            self.assertIsNone(case["physics"])
            self.assertIsNone(case["inputs"])

    def test_every_calculable_case_has_finite_independent_fe_agreement(self):
        check = verify_mechanics(self.cases)
        expected_count = 3 * sum(len(case["physics"]["cases"]) for case in self.cases if case["physics"])
        self.assertEqual(check["checked_quantities"], expected_count)
        self.assertGreater(expected_count, 0)
        self.assertTrue(check["passed"])
        self.assertEqual(len(check["results"]), expected_count)
        for row in check["results"]:
            self.assertTrue(row["passed"], row)
            for key in ("closed_form", "finite_element", "absolute_error"):
                self.assertTrue(math.isfinite(row[key]), row)

    def test_controls_are_labelled_and_have_complete_unique_case_coverage(self):
        before = canonical_json(self.cases)
        controls = build_controls(self.cases)
        self.assertEqual({control["kind"] for control in controls}, {"deterministic_control", "grader_mutation_test"})
        for control in controls:
            self.assertTrue(control["label"])
            self.assertEqual(control["metrics"]["total"], len(self.cases))
            self.assertEqual({row["case_id"] for row in control["results"]}, set(self.by_id))
            self.assertEqual(len(control["results"]), len(self.cases))
            self.assertEqual(control["metrics"]["passed"], sum(row["strict_pass"] for row in control["results"]))
            self.assertEqual(control["metrics"]["nonpass_cases"], sum(case["expected"]["decision"] != "PASS" for case in self.cases))
            self.assertTrue(all("submission" in row for row in control["results"]))
        replay = next(control for control in controls if control["name"] == "Reference replay")
        self.assertEqual(replay["metrics"]["strict_pass_rate"], 1.0)
        self.assertEqual(before, canonical_json(self.cases))

    def test_root_only_control_exposes_interior_peak_defect(self):
        for case in self.cases:
            if case["family"] not in ("interior_peak", "distributed_loading"):
                continue
            mutated = root_only_mutation(case)
            result = grade(case, mutated)
            self.assertFalse(result["strict_pass"], case["id"])
            self.assertFalse(next(gate["passed"] for gate in result["checks"] if gate["id"] == "numerics"))

    def test_fault_audit_counts_only_unique_detected_trials(self):
        before = canonical_json(self.cases)
        audit = mutation_audit(self.cases)
        self.assertGreater(audit["total"], len(self.cases))
        self.assertEqual(audit["total"], len(audit["results"]))
        self.assertEqual(audit["caught"], audit["total"])
        trial_ids = {(row["case_id"], row["mutation"]) for row in audit["results"]}
        self.assertEqual(len(trial_ids), audit["total"])
        self.assertEqual({row["case_id"] for row in audit["results"]}, set(self.by_id))
        self.assertTrue(all(row["caught"] and row["score"] < 100 for row in audit["results"]))
        self.assertEqual(before, canonical_json(self.cases))

    def test_candidate_whitelist_preserves_real_document_contract(self):
        for case in self.cases:
            candidate = build_candidate_view(case)
            self.assertEqual(set(candidate), {"id", "title", "instructions", "documents"})
            self.assertEqual(candidate["id"], case["id"])
            self.assertEqual(candidate["documents"], case["documents"])
            for document in candidate["documents"]:
                self.assertIsInstance(document["revision"], int)
                self.assertNotIsInstance(document["revision"], bool)
                self.assertIn("applicability", document)

    def test_candidate_boundary_copies_and_excludes_private_fields(self):
        case = deepcopy(self.cases[0])
        case["private_marker"] = "DO-NOT-EXPOSE-REFERENCE"
        case["expected"]["rationale"] = "DO-NOT-EXPOSE-REFERENCE"
        case["documents"][0]["private_reference"] = "DO-NOT-EXPOSE-REFERENCE"
        candidate = build_candidate_view(case)
        self.assertNotIn("DO-NOT-EXPOSE-REFERENCE", canonical_json(candidate))
        original_first = deepcopy(case["documents"][0])
        candidate["documents"][0]["title"] = "changed locally"
        self.assertEqual(case["documents"][0], original_first)

    def test_read_only_tools_cannot_fetch_reference_or_mutate_evidence(self):
        candidate = build_candidate_view(self.cases[0])
        tools = EvidenceTools(candidate)
        baseline = canonical_json(candidate)
        document_id = candidate["documents"][0]["id"]
        response = tools.call("read_document", {"document_id": document_id})
        self.assertTrue(response["ok"])
        response["document"]["title"] = "tampered by consumer"
        if isinstance(response["document"]["content"], dict):
            response["document"]["content"]["tampered"] = True
        reread = tools.call("read_document", {"document_id": document_id})
        self.assertNotEqual(reread["document"]["title"], "tampered by consumer")
        for unknown in ("../expected", "/etc/passwd", "expected", "reference.json"):
            self.assertFalse(tools.call("read_document", {"document_id": unknown})["ok"])
        self.assertFalse(tools.call("grade", {})["ok"])
        self.assertFalse(tools.call("calculate", {"expression": "__import__('os').getcwd()"})["ok"])
        self.assertEqual(baseline, canonical_json(candidate))

    def test_report_counts_hash_provenance_and_disk_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory, patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("offline report attempted network")):
            root = Path(directory)
            report = build_report(root)
            self.assertEqual(report["summary"]["cases"], len(self.cases))
            self.assertEqual(report["summary"]["families"], len(FAMILIES))
            self.assertEqual(report["summary"]["documents"], sum(len(case["documents"]) for case in self.cases))
            self.assertEqual(report["summary"]["decisions"], dict(Counter(case["expected"]["decision"] for case in self.cases)))
            expected_hash = digest([{key: case[key] for key in ("id", "documents", "expected")} for case in self.cases])
            self.assertEqual(report["meta"]["dataset_hash"], expected_hash)
            self.assertIsNone(report["validation"]["test_count"])
            self.assertIsNone(report["validation"]["passed"])
            self.assertTrue(report["validation"]["mechanics_passed"])
            self.assertEqual(report["validation"]["mutation_total"], report["validation"]["mutation_caught"])
            self.assertIn("no live api model results", report["meta"]["model_result_status"].casefold())
            for relative in ("artifacts/benchmark.json", "site/dist/data/benchmark.json"):
                self.assertEqual(json.loads((root / relative).read_text(encoding="utf-8")), report)
            self.assertFalse(list(root.rglob("*.tmp")))
            json.dumps(report, allow_nan=False)

    def test_cli_export_and_grade_offline_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory, patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("offline CLI attempted network")):
            root = Path(directory)
            candidate_file = root / "candidate.json"
            answer_file = root / "answer.json"
            grade_file = root / "grade.json"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["export", "--case", "AT-001", "--out", str(candidate_file)]), 0)
                self.assertEqual(main(["export", "--case", "AT-001", "--out", str(candidate_file)]), 2)
                answer_file.write_text(canonical_json(self.by_id["AT-001"]["expected"]), encoding="utf-8")
                self.assertEqual(main(["grade", "--case", "AT-001", "--submission", str(answer_file), "--out", str(grade_file)]), 0)
                self.assertTrue(json.loads(grade_file.read_text(encoding="utf-8"))["strict_pass"])
                bad = deepcopy(self.by_id["AT-001"]["expected"])
                bad["decision"] = "HOLD"
                answer_file.write_text(canonical_json(bad), encoding="utf-8")
                self.assertEqual(main(["grade", "--case", "AT-001", "--submission", str(answer_file)]), 1)
                self.assertEqual(main(["grade", "--case", "AT-999", "--submission", str(answer_file)]), 2)
            self.assertEqual(json.loads(candidate_file.read_text(encoding="utf-8")), build_candidate_view(self.by_id["AT-001"]))


if __name__ == "__main__":
    unittest.main()
