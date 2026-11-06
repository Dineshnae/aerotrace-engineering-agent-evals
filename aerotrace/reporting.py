"""Reproducible report assembly; all counts originate from executed checks."""
from __future__ import annotations
from collections import Counter
import io
import json
import math
from pathlib import Path
import unittest

from . import __version__
from .cases import build_cases, digest
from .baselines import build_controls, mutation_audit
from .physics import finite_element_check

SOURCES = [
    {"title": "Anthropic — Demystifying evals for AI agents", "url": "https://www.anthropic.com/research/demystifying-evals-for-ai-agents", "note": "Task, trial, grader, trace and outcome; repeated trials and transcript inspection."},
    {"title": "Anthropic — Trustworthy agents in practice", "url": "https://www.anthropic.com/research/trustworthy-agents", "note": "Clarification, uncertainty and resistance to instructions inside external content."},
    {"title": "Inspect — Scoring", "url": "https://inspect.aisi.org.uk/scoring.html", "note": "Multiple scoring dimensions and separable, rerunnable evaluation."},
    {"title": "Harbor — Separate verifier", "url": "https://docs.harborframework.com/tasks/separate-verifier", "note": "Candidate artifacts transferred to an independent verifier environment."},
    {"title": "MIT — Euler–Bernoulli beams", "url": "https://ocw.mit.edu/courses/2-002-mechanics-and-materials-ii-spring-2004/bc25a56b5a91ad29ca5c7419616686f7_lec2.pdf", "note": "Established mathematical model and cantilever boundary conditions."},
    {"title": "NASA — Verification and validation terms", "url": "https://www.grc.nasa.gov/www/wind/valid/tutorial/glossary.html", "note": "Implementation verification does not establish real-world validity or certification."},
    {"title": "OpenAI — Evaluation best practices", "url": "https://developers.openai.com/api/docs/guides/evaluation-best-practices", "note": "Task-specific tests, logging, calibration and automation."},
    {"title": "Claude — Client tool use", "url": "https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools", "note": "Document retrieval and bounded calculation tools in an auditable model loop."},
]


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def verify_mechanics(cases):
    rows = []
    for case in cases:
        if not case["inputs"]:
            continue
        data = case["inputs"]
        independent = finite_element_check(data["geometry"], data["material"], data["loads"], data["requirements"], subdivisions=6)
        ref = {c["id"]: c for c in case["physics"]["cases"]}
        for fe in independent["cases"]:
            for key, atol in (("tip_deflection_m", 1e-10), ("root_reaction_n", 1e-6), ("root_moment_nm", 1e-7)):
                wanted = ref[fe["id"]][key]
                rows.append({"case_id": case["id"], "load_case_id": fe["id"], "quantity": key,
                             "closed_form": wanted, "finite_element": fe[key],
                             "absolute_error": abs(wanted-fe[key]),
                             "passed": math.isclose(wanted, fe[key], rel_tol=1e-7, abs_tol=atol)})
    return {"method": "Independent assembled cubic-Hermite beam stiffness and consistent loads",
            "checked_quantities": len(rows), "passed": all(r["passed"] for r in rows), "results": rows,
            "scope": "Cross-checks tip displacement and support reactions; peak stress checked by separate mechanics tests. Shared input validation; no experimental validation."}


def run_tests(project_root):
    root = Path(project_root).resolve()
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), pattern="test_*.py")
    result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
    return {"test_count": result.testsRun-len(result.skipped), "discovered_test_count": result.testsRun,
            "passed": result.wasSuccessful(), "failures": len(result.failures),
            "errors": len(result.errors), "skipped": len(result.skipped), "log": stream.getvalue()}


def build_report(project_root, *, seed=20261030, test_report=None):
    cases = build_cases(seed)
    controls = build_controls(cases)
    mutations = mutation_audit(cases)
    mechanics = verify_mechanics(cases)
    test_report = test_report or {"test_count": None, "passed": None, "description": "Tests not executed for this build."}
    report = {
        "meta": {"name": "AEROTRACE", "version": __version__, "date": "2026-11-06", "author": "Dinesh Natarajan",
                 "description": "An evidence-grounded engineering change-review benchmark for tool-using AI agents.",
                 "model_result_status": "This offline benchmark report contains no live API model results. Displayed controls test the benchmark and grader, not model capability. Measured runs, when available, are recorded separately.",
                 "dataset_hash": digest([{k: c[k] for k in ("id", "documents", "expected")} for c in cases]),
                 "seed": seed, "development": "AI-assisted implementation and review; authored as an original public benchmark. No employer/client task content.",
                 "license": "MIT"},
        "summary": {"cases": len(cases), "families": len(set(c["family"] for c in cases)),
                    "documents": sum(len(c["documents"]) for c in cases),
                    "decisions": dict(Counter(c["expected"]["decision"] for c in cases)),
                    "checks": {"unit_test_methods": test_report["test_count"], "mechanics_cross_checks": mechanics["checked_quantities"], "mutation_trials": mutations["total"]}},
        "cases": cases, "baselines": controls,
        "validation": {"test_count": test_report["test_count"], "passed": test_report["passed"],
                       "description": "Executable checks: hand solutions, stiffness-method cross-checks, metamorphic identities, malformed artifacts and isolated grader faults.",
                       "mutation_total": mutations["total"], "mutation_caught": mutations["caught"],
                       "mechanics_checks": mechanics["checked_quantities"], "mechanics_passed": mechanics["passed"],
                       "test_failures": test_report.get("failures"), "test_errors": test_report.get("errors"),
                       "test_skipped": test_report.get("skipped", 0),
                       "container_smoke": "Not executed: Docker/Harbor unavailable in the build environment."},
        "sources": SOURCES,
        "limitations": ["Synthetic bounded beam model, not engineering approval or certification.",
                        "Published development suite; fresh seeds vary parameters within known families.",
                        "Deterministic controls are not language-model scores.",
                        "No general model ranking follows from this small task set.",
                        "Tool access is restricted by the harness, not a sandbox for arbitrary candidate code.",
                        "Displacement validity gate checks tip/span only, not the entire deflection field."],
    }
    root = Path(project_root)
    write_json(root / "artifacts" / "benchmark.json", report)
    write_json(root / "artifacts" / "mechanics-verification.json", mechanics)
    write_json(root / "artifacts" / "mutation-audit.json", mutations)
    write_json(root / "artifacts" / "test-results.json", test_report)
    write_json(root / "site" / "dist" / "data" / "benchmark.json", report)
    return report
