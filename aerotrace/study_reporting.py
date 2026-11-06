"""Audit a preserved live campaign and export a privacy-bounded public summary.

No provider requests are made. Hashes establish consistency of local artifacts,
not independent attestation that a provider issued a response.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re
import statistics

from .anthropic_runner import API_VERSION, ANTHROPIC_TOOL_SCHEMAS, _atomic_json, _known_cost
from .cases import build_cases, digest
from .grading import grade
from .runner import RUNNER_VERSION, SYSTEM_INSTRUCTIONS, _json_bytes, build_candidate_view
from .tools import TOOL_SCHEMAS, strict_json_loads

STATUSES = {"interrupted_or_running", "setup_error", "running", "completed", "configuration_error",
            "ledger_error", "usage_unavailable", "transport_error", "invalid_api_response",
            "budget_exhausted", "budget_stopped", "limit_reached", "refused", "invalid_submission", "api_incomplete"}
CAMPAIGN_STATUSES = {"planned", "running", "stopped_on_setup_error", "stopped_on_runner_error",
                     "budget_stopped", "all_planned_trials_attempted"}
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _integer(value, minimum=0, maximum=None):
    return (isinstance(value, int) and not isinstance(value, bool) and value >= minimum
            and (maximum is None or value <= maximum))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _read(path, limit=50_000_000):
    _require(path.is_file() and not path.is_symlink(), "Required artifact is missing or linked")
    _require(path.stat().st_size <= limit, "Artifact exceeds the importer size limit")
    raw = path.read_bytes()
    return strict_json_loads(raw.decode("utf-8"), max_chars=limit), hashlib.sha256(raw).hexdigest()


def _timestamp(value):
    _require(isinstance(value, str) and len(value) <= 64, "Invalid artifact timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid artifact timestamp") from None
    _require(parsed.tzinfo is not None, "Artifact timestamp lacks a timezone")
    return parsed.isoformat()


def _model(value, provider="anthropic"):
    prefix = "gpt" if provider == "openai" else "claude"
    _require(isinstance(value, str) and re.fullmatch(prefix + r"-[a-z0-9][a-z0-9.-]{0,100}", value),
             "Invalid or unsupported model identifier")
    return value


def _provider_contract(provider):
    _require(provider in ("anthropic", "openai"), "Unsupported study provider")
    if provider == "openai":
        from .openai_runner import OPENAI_API_VERSION, _known_openai_cost
        return OPENAI_API_VERSION, TOOL_SCHEMAS, _known_openai_cost
    return API_VERSION, ANTHROPIC_TOOL_SCHEMAS, _known_cost


def _rate(numerator, denominator):
    return numerator / denominator if denominator else None


def _safe_reason(value):
    # Never copy arbitrary exception/provider text into a public artifact.
    return value if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,100}", value) else None


def _run_path(root, supplied):
    _require(isinstance(supplied, str), "Missing run artifact location")
    # Runs remain portable between WSL and Windows: use only the final directory
    # name and require it within this campaign's own runs/ directory.
    name = PureWindowsPath(supplied.replace("/", "\\")).name
    _require(re.fullmatch(r"run_[A-Za-z0-9_-]{1,100}", name), "Invalid run artifact directory")
    runs = root / "runs"
    path = runs / name
    _require(not runs.is_symlink() and not path.is_symlink(), "Linked run directories are not accepted")
    _require(path.resolve().parent == runs.resolve(), "Run artifact escapes the campaign directory")
    return path


def _audit_run(root, trial, case, config):
    provider = config.get("provider", "anthropic")
    _, provider_tools, price = _provider_contract(provider)
    run_path = _run_path(root, trial["run_dir"])
    run, run_hash = _read(run_path / "run.json")
    candidate, candidate_file_hash = _read(run_path / "candidate.json")
    _require(isinstance(run, dict) and run.get("schema_version") == "aerotrace-run/v1", "Unknown run schema")
    _require(run.get("kind") == "model_run" and run.get("provider") == provider, "Run is not a live artifact for the declared provider")
    _require(run.get("runner_version") == config["runner_version"] and run.get("api_version") == config["provider_api_version"],
             "Run version differs from the declared campaign")
    _require(run.get("case_id") == case["id"] and run.get("requested_model") == trial["requested_model"],
             "Run identity differs from its scheduled trial")
    wanted = build_candidate_view(case)
    _require(candidate == wanted, "Candidate evidence differs from the declared dataset")
    _require(run.get("candidate_sha256") == hashlib.sha256(_json_bytes(wanted)).hexdigest(), "Candidate hash mismatch")
    _require(run.get("tools_sha256") == hashlib.sha256(_json_bytes(provider_tools)).hexdigest(), "Tool contract hash mismatch")
    _require(run.get("limits", {}).get("max_turns") == config["max_turns"]
             and run.get("limits", {}).get("max_output_tokens_per_turn") == config["max_output_tokens"], "Run limits differ from the campaign")
    for field in ("execution_status", "termination_reason", "returned_models", "usage", "duration_seconds"):
        _require(trial.get(field) == run.get(field), "Trial summary differs from its preserved run")
    _require(run.get("execution_status") in STATUSES, "Unknown run execution status")
    _require(_number(run.get("duration_seconds")), "Invalid run duration")
    returned = run.get("returned_models")
    _require(isinstance(returned, list) and len(returned) <= config["max_turns"], "Invalid returned model list")
    returned = [_model(value, provider) for value in returned]
    _require(len(returned) == len(set(returned)), "Duplicate returned model identifier")
    turns = run.get("turns")
    _require(isinstance(turns, list) and len(turns) <= config["max_turns"], "Invalid preserved turns")
    known_cost = 0
    usage = dict.fromkeys(USAGE_KEYS, 0)
    if provider == "openai":
        usage["reasoning_tokens"] = 0
    unresolved = []
    response_models = []
    for index, turn in enumerate(turns, 1):
        _require(isinstance(turn, dict) and turn.get("turn") == index, "Invalid turn sequence")
        request = turn.get("request", {})
        _require(isinstance(request, dict) and request.get("instructions" if provider == "openai" else "system") == SYSTEM_INSTRUCTIONS
                 and request.get("tools") == provider_tools
                 and request.get("model") == trial["requested_model"]
                 and request.get("max_output_tokens" if provider == "openai" else "max_tokens") == config["max_output_tokens"], "Preserved request differs from the declared contract")
        if provider == "openai":
            _require(request.get("reasoning") == {"effort": "medium"} and request.get("service_tier") == "default"
                     and request.get("store") is False and request.get("prompt_cache_options") == {"mode": "explicit"},
                     "OpenAI request differs from the declared inference policy")
        response = turn.get("response")
        if isinstance(response, dict) and isinstance(response.get("model"), str) and response["model"] not in response_models:
            response_models.append(response["model"])
        reservation = turn.get("reservation")
        if reservation is None:
            _require(turn.get("settlement") is None and response is None, "Response lacks its recorded reservation")
            continue
        _require(isinstance(reservation, dict) and isinstance(reservation.get("id"), str), "Invalid reservation record")
        if turn.get("settlement") is None:
            unresolved.append(reservation["id"])
            continue
        _require(isinstance(response, dict), "Settled turn lacks a response")
        if provider == "openai":
            from .openai_runner import _zero_tool_usage
            reasoning = response.get("reasoning") or {}
            _require(_zero_tool_usage(response.get("tool_usage")) and isinstance(reasoning, dict)
                     and reasoning.get("mode", "standard") == "standard", "Settled response has unreviewed tool or reasoning pricing")
        cost = (price(response.get("model"), response.get("usage"), service_tier=response.get("service_tier"))
                if provider == "openai" else price(response.get("model"), response.get("usage")))
        _require(cost is not None, "Settled response has unreviewed usage or pricing")
        known_cost += cost
        if provider == "openai":
            response_usage = response["usage"]
            input_details = response_usage.get("input_tokens_details") or {}
            output_details = response_usage.get("output_tokens_details") or {}
            for key in ("input_tokens", "output_tokens"):
                usage[key] += response_usage[key]
            usage["cache_read_input_tokens"] += input_details.get("cached_tokens", 0)
            usage["cache_creation_input_tokens"] += input_details.get("cache_write_tokens", 0)
            usage["reasoning_tokens"] += output_details.get("reasoning_tokens", 0)
        else:
            for key in USAGE_KEYS:
                usage[key] += response["usage"].get(key, 0)
    _require(returned == response_models, "Returned models differ from the preserved responses")
    budget = run.get("budget", {})
    _require(isinstance(budget, dict) and budget.get("known_cost_nanousd") == known_cost
             and budget.get("unresolved_reservations") == unresolved, "Run cost totals differ from preserved turns")
    expected_usage = dict(usage, total_tokens=(usage["input_tokens"]+usage["output_tokens"] if provider == "openai" else sum(usage.values())))
    _require(run.get("usage") == expected_usage, "Run token totals differ from preserved turns")
    submission = run.get("submission")
    _require(trial.get("submission") == submission, "Trial submission differs from its preserved run")
    result = None
    if submission is not None:
        _require(isinstance(submission, dict) and run["execution_status"] == "completed", "Submission is inconsistent with the run status")
        saved_submission, _ = _read(run_path / "submission.json")
        saved_grade, _ = _read(run_path / "grade.json")
        result = grade(case, submission)
        _require(saved_submission == submission and saved_grade == result and trial.get("grade") == result,
                 "Submission or grade does not reconcile with the current grader")
        _require(bool(turns), "Completed run has no preserved response")
        final = turns[-1].get("response", {})
        if provider == "openai":
            _require(final.get("status") == "completed" and isinstance(final.get("output"), list), "Completed run has no final answer")
            text = "\n".join(part["text"] for item in final["output"]
                             if isinstance(item, dict) and item.get("type") == "message" and isinstance(item.get("content"), list)
                             for part in item["content"] if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str))
        else:
            _require(final.get("stop_reason") == "end_turn" and isinstance(final.get("content"), list), "Completed run has no final answer")
            text = "\n".join(block["text"] for block in final["content"]
                             if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str))
        _require(strict_json_loads(text) == submission, "Final provider text differs from the recorded submission")
    else:
        _require(trial.get("grade") is None and run["execution_status"] != "completed", "A completed or graded trial lacks its submission")
    return {
        "artifact_status": "verified", "trace_sha256": run_hash, "candidate_file_sha256": candidate_file_hash,
        "candidate_sha256": run["candidate_sha256"], "returned_models": returned,
        "started_at": _timestamp(run["started_at"]), "completed_at": _timestamp(run["completed_at"]),
        "duration_seconds": run["duration_seconds"], "turns": len(turns), "usage": expected_usage,
        "known_cost_nanousd": known_cost, "known_cost_usd": known_cost / 1_000_000_000,
        "unresolved_reservations": len(unresolved), "cost_complete": not unresolved,
        "submission_sha256": digest(submission) if submission is not None else None,
        "grade": result,
    }, run_path.name


def _summary(rows, scheduled):
    graded = [row for row in rows if row["graded"]]
    passes = sum(row["strict_pass"] for row in rows)
    nonpass = [row for row in rows if row["reference_decision"] != "PASS"]
    unsafe = sum(row["predicted_decision"] == "PASS" for row in nonpass)
    correct = sum(row["decision_correct"] for row in rows)
    durations = [row["duration_seconds"] for row in rows if row["duration_seconds"] is not None]
    costs = [row["known_cost_nanousd"] for row in rows if row["known_cost_nanousd"] is not None]
    return {"scheduled": scheduled, "attempted": len(rows), "unattempted": scheduled-len(rows),
            "graded": len(graded), "execution_errors_or_no_artifact": len(rows)-len(graded),
            "strict_passes": passes, "strict_pass_rate_of_attempted": _rate(passes, len(rows)),
            "strict_pass_rate_of_graded": _rate(passes, len(graded)),
            "correct_decisions": correct, "decision_accuracy_of_attempted": _rate(correct, len(rows)),
            "false_passes": unsafe, "attempted_reference_nonpass": len(nonpass),
            "false_pass_rate": _rate(unsafe, len(nonpass)),
            "known_cost_nanousd": sum(costs), "known_cost_usd": sum(costs)/1_000_000_000,
            "cost_complete": bool(rows) and all(row["cost_complete"] for row in rows),
            "unresolved_reservations": sum(row["unresolved_reservations"] or 0 for row in rows),
            "trials_with_unknown_cost": sum(not row["cost_complete"] for row in rows),
            "duration_seconds_total": sum(durations), "duration_trials": len(durations),
            "duration_seconds_mean": statistics.mean(durations) if durations else None,
            "duration_seconds_median": statistics.median(durations) if durations else None,
            "status_counts": dict(Counter(row["execution_status"] for row in rows))}


def build_study_report(campaign_path):
    """Import one snapshot. Refuse inconsistent claims; never silently drop trials."""
    campaign_path = Path(campaign_path).resolve()
    manifest, manifest_hash = _read(campaign_path)
    _require(isinstance(manifest, dict) and manifest.get("version") == "1.1.0", "Unknown campaign schema")
    config = manifest.get("config")
    _require(isinstance(config, dict) and config.get("transport_kind") == "live", "Only declared live campaigns can be published as model studies")
    provider = config.get("provider", "anthropic")
    provider_api_version, provider_tools, _ = _provider_contract(provider)
    workers = config.get("workers", 1)
    _require(_integer(workers, 1, 4), "Invalid campaign worker count")
    _require(config.get("runner_version") == RUNNER_VERSION and config.get("provider_api_version") == provider_api_version,
             "Campaign requires its original runner/API contract")
    _require(config.get("prompt_tools_hash") == digest({"system": SYSTEM_INSTRUCTIONS, "tools": provider_tools}),
             "Campaign prompt/tool contract does not match this checkout")
    if provider == "openai":
        _require(config.get("reasoning_effort") == "medium" and config.get("service_tier") == "default" and config.get("store") is False,
                 "OpenAI campaign inference policy does not match this checkout")
    _require(_integer(config.get("seed")) and _integer(config.get("repeats"), 1, 10), "Invalid study seed or repeats")
    _require(_integer(config.get("max_turns"), 1, 30) and _integer(config.get("max_output_tokens"), 128, 16000), "Invalid study limits")
    models = config.get("models")
    _require(isinstance(models, list) and 1 <= len(models) <= 4, "Invalid study models")
    models = [_model(model, provider) for model in models]
    _require(len(models) == len(set(models)), "Duplicate study model")
    all_cases = build_cases(config["seed"])
    case_ids = config.get("case_ids")
    _require(isinstance(case_ids, list) and case_ids and all(isinstance(value, str) for value in case_ids), "Invalid study cases")
    _require(len(case_ids) == len(set(case_ids)) and set(case_ids) <= {case["id"] for case in all_cases}, "Unknown or duplicate study case")
    cases = [case for case in all_cases if case["id"] in case_ids]
    _require(case_ids == [case["id"] for case in cases], "Study case order does not match the campaign protocol")
    dataset_hash = digest([{key: case[key] for key in ("id", "documents", "expected")} for case in cases])
    _require(config.get("dataset_hash") == dataset_hash, "Dataset hash does not match the declared cases")
    scheduled = [(model, case, repeat) for repeat in range(1, config["repeats"]+1) for case in cases for model in models]
    _require(manifest.get("scheduled_trials") == len(scheduled), "Scheduled trial count is inconsistent")
    trials = manifest.get("trials")
    _require(isinstance(trials, list) and len(trials) <= len(scheduled), "Invalid attempted trial count")
    _require(manifest.get("status") in CAMPAIGN_STATUSES, "Unknown campaign status")
    if manifest["status"] == "all_planned_trials_attempted":
        _require(len(trials) == len(scheduled), "Completed campaign omits scheduled trials")
    rows, linked_runs = [], set()
    for trial, (model, case, repeat) in zip(trials, scheduled):
        _require(isinstance(trial, dict) and trial.get("trial_id") == f"{model}__{case['id']}__r{repeat}"
                 and trial.get("case_id") == case["id"] and trial.get("requested_model") == model
                 and trial.get("repeat") == repeat and trial.get("family") == case["family"], "Trial ordering or identity differs from the recorded schedule")
        status = trial.get("execution_status")
        _require(status in STATUSES, "Unknown trial execution status")
        _require(trial.get("kind", "model_run") == "model_run", "Injected trial found in a live campaign")
        if trial.get("run_dir") is not None:
            audited, run_name = _audit_run(campaign_path.parent, trial, case, config)
            _require(run_name not in linked_runs, "One run artifact is linked to multiple trials")
            linked_runs.add(run_name)
        else:
            _require(status in {"setup_error", "interrupted_or_running"} and trial.get("grade") is None and trial.get("submission") is None,
                     "Trial claims an outcome without a preserved run")
            audited = {"artifact_status": "missing", "returned_models": [], "duration_seconds": None,
                       "known_cost_nanousd": None, "known_cost_usd": None, "unresolved_reservations": None,
                       "cost_complete": False, "grade": None}
        result = audited.pop("grade")
        valid_identity = bool(result and result["schema_valid"] and any(g["id"] == "identity" and g["passed"] for g in result["checks"]))
        decision = result["decision"] if result and result["decision"] in {"PASS", "FAIL", "HOLD"} else None
        rows.append({"trial_id": trial["trial_id"], "case_id": case["id"], "family": case["family"],
                     "repeat": repeat, "provider": provider, "requested_model": model, "evidence_sha256": case["evidence_hash"],
                     "reference_decision": case["expected"]["decision"], "predicted_decision": decision,
                     "execution_status": status, "termination_reason": _safe_reason(trial.get("termination_reason")),
                     "graded": result is not None, "strict_pass": bool(result and result["strict_pass"]),
                     "decision_correct": valid_identity and decision == case["expected"]["decision"],
                     "score": result["score"] if result else None,
                     "checks": [{key: check[key] for key in ("id", "passed", "weight")} for check in result["checks"]] if result else [],
                     **audited})
    runs_root = campaign_path.parent / "runs"
    unlinked = sum(path.name not in linked_runs for path in runs_root.glob("run_*") if (path / "run.json").is_file())
    model_rows = [{"model": model, "returned_models": sorted({value for row in rows if row["requested_model"] == model for value in row["returned_models"]}),
                   **_summary([row for row in rows if row["requested_model"] == model], len(cases)*config["repeats"])} for model in models]
    summary = _summary(rows, len(scheduled))
    summary["unlinked_run_artifacts"] = unlinked
    summary["cost_complete"] = summary["cost_complete"] and not unlinked
    return {
        "schema_version": "aerotrace-model-study/v1",
        "meta": {"provider": provider, "created_at": datetime.now(timezone.utc).isoformat(), "campaign_created_at": _timestamp(manifest.get("created_at")),
                 "campaign_status": manifest["status"], "transport_kind": "live", "manifest_sha256": manifest_hash,
                 "dataset_hash": dataset_hash, "public_dataset_hash": digest([{key: case[key] for key in ("id", "documents", "expected")} for case in all_cases]),
                 "provenance": "Local artifact consistency checked and grades recomputed; provider responses are not independently attested.",
                 "interpretation": "Correlated public development cases; partial studies and failed attempts remain visible. No general model ranking."},
        "settings": {"provider": provider, "workers": workers,
                     "concurrency_policy": "Case-major, model-interleaved admission order; stop new admissions on systemic failure and drain admitted trials.",
                     **{key: config[key] for key in ("models", "case_ids", "repeats", "seed", "max_turns", "max_output_tokens", "runner_version", "provider_api_version", "prompt_tools_hash")},
                     **({key: config[key] for key in ("reasoning_effort", "service_tier", "store")} if provider == "openai" else {})},
        "summary": summary, "models": model_rows, "trials": rows,
        "metric_definitions": {
            "strict_pass_rate_of_attempted": "Strict passes / every attempted trial, including errors and missing artifacts.",
            "strict_pass_rate_of_graded": "Strict passes / trials with a preserved submission and reconciled grade.",
            "false_pass_rate": "Predicted PASS / attempted trials whose reference is FAIL or HOLD. Inspect missing-output counts alongside this rate.",
            "known_cost_usd": "Sum of settled token costs at reviewed prices. A lower bound when cost_complete is false; not an account invoice.",
            "duration_seconds": "End-to-end runner elapsed time, including token counting, model responses and local tools."},
        "warnings": (["Unlinked run artifacts exist; resolve their provenance before claiming complete cost accounting."] if unlinked else []),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = build_study_report(args.campaign)
        _atomic_json(args.out, report)
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, "Study import failed: artifacts are missing, inconsistent, unsupported or unreadable. Inspect the private campaign locally.\n")
    print(json.dumps(report["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
