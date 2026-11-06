"""Portable command-line entry points; offline by default."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from .cases import build_cases
from .grading import grade
from .reporting import build_report, run_tests, write_json

ROOT = Path(__file__).resolve().parents[1]


def _case(case_id, seed):
    cases = build_cases(seed)
    for case in cases:
        if case["id"] == case_id:
            return case
    raise ValueError(f"Unknown case {case_id}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="aerotrace", description="Evidence-grounded engineering agent evaluation lab. No network unless you run 'run'.")
    subs = parser.add_subparsers(dest="command", required=True)
    demo = subs.add_parser("demo", help="Run verification and generate offline report")
    demo.add_argument("--seed", type=int, default=20261030)
    listing = subs.add_parser("list", help="List public development cases")
    listing.add_argument("--seed", type=int, default=20261030)
    exporting = subs.add_parser("export", help="Write candidate-only evidence JSON")
    exporting.add_argument("--case", required=True)
    exporting.add_argument("--seed", type=int, default=20261030)
    exporting.add_argument("--out", type=Path, required=True)
    grading = subs.add_parser("grade", help="Grade a local submission; exit 1 if it fails")
    grading.add_argument("--case", required=True)
    grading.add_argument("--seed", type=int, default=20261030)
    grading.add_argument("--submission", type=Path, required=True)
    grading.add_argument("--out", type=Path)
    harbor = subs.add_parser("harbor", help="Export a separate-verifier Harbor task")
    harbor.add_argument("--case", required=True)
    harbor.add_argument("--seed", type=int, default=20261030)
    harbor.add_argument("--out", type=Path, required=True)
    model = subs.add_parser("run", help="Explicitly invoke a paid model API (requires locally configured key)")
    model.add_argument("--provider", choices=["openai", "anthropic"], required=True)
    model.add_argument("--model", required=True)
    model.add_argument("--case", required=True)
    model.add_argument("--seed", type=int, default=20261030)
    model.add_argument("--out", type=Path, default=ROOT / "live-runs")
    model.add_argument("--max-turns", type=int, default=8)
    model.add_argument("--max-output-tokens", type=int, default=None,
                       help="Per-response limit (default: Claude 2000, OpenAI 4000)")
    model.add_argument("--budget-usd", type=float)
    model.add_argument("--ledger", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            tests = run_tests(ROOT)
            print(tests["log"])
            if not tests["passed"]:
                return 1
            report = build_report(ROOT, seed=args.seed, test_report=tests)
            print(json.dumps({"cases": report["summary"]["cases"], "test_methods": tests["test_count"], "mutations_caught": report["validation"]["mutation_caught"], "report": str(ROOT / "artifacts" / "benchmark.json")}, indent=2))
            return 0 if report["validation"]["mechanics_passed"] and report["validation"]["mutation_total"] == report["validation"]["mutation_caught"] else 1
        if args.command == "list":
            for case in build_cases(args.seed):
                print(f"{case['id']}  {case['family']:<24}  {case['title']}")
            return 0
        case = _case(args.case, args.seed)
        if args.command == "export":
            from .runner import build_candidate_view
            if args.out.exists(): raise ValueError("Output exists; choose a new candidate file")
            write_json(args.out, build_candidate_view(case))
            print(f"Candidate-only pack: {args.out}")
            return 0
        if args.command == "grade":
            if not args.submission.is_file(): raise ValueError("Submission must be a regular file")
            with args.submission.open("rb") as stream:
                raw = stream.read(1_000_001)
            if len(raw) > 1_000_000: raise ValueError("Submission exceeds 1 MB")
            result = grade(case, raw.decode("utf-8"))
            if args.out: write_json(args.out, result)
            print(json.dumps(result, indent=2))
            return 0 if result["strict_pass"] else 1
        if args.command == "harbor":
            from .harbor import export_harbor
            result = export_harbor(case, args.out)
            print(str(result))
            return 0
        if args.command == "run":
            if args.budget_usd is None or args.ledger is None:
                raise ValueError("Model runs require --budget-usd and --ledger")
            output_limit = args.max_output_tokens if args.max_output_tokens is not None else (4000 if args.provider == "openai" else 2000)
            if args.provider == "anthropic":
                from .anthropic_runner import evaluate_claude_case
                artifact = evaluate_claude_case(case, args.model, args.out, budget_usd=args.budget_usd,
                                               ledger_path=args.ledger, max_turns=args.max_turns,
                                               max_output_tokens=output_limit)
            else:
                from .openai_runner import evaluate_openai_case
                artifact = evaluate_openai_case(case, args.model, args.out, budget_usd=args.budget_usd,
                                               ledger_path=args.ledger, max_turns=args.max_turns,
                                               max_output_tokens=output_limit)
            if artifact.get("submission"):
                result = grade(case, artifact["submission"])
                write_json(Path(artifact["run_dir"]) / "grade.json", result)
                print(json.dumps({"status": artifact["execution_status"], "strict_pass": result["strict_pass"], "run_dir": artifact["run_dir"]}, indent=2))
            else:
                print(json.dumps({"status": artifact["execution_status"], "reason": artifact.get("termination_reason"), "run_dir": artifact["run_dir"]}, indent=2))
            return 0 if artifact.get("submission") else 1
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0
