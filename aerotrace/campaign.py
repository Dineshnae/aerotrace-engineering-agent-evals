"""Scheduled multi-trial API studies with resumable records; no attempt is dropped."""
from __future__ import annotations
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import json
from pathlib import Path
from .anthropic_runner import (
    API_VERSION, ANTHROPIC_TOOL_SCHEMAS, MODEL_RATES, _atomic_json,
    _budget_units, _ledger_lock,
)
from .cases import build_cases, digest
from .grading import grade
from .runner import RUNNER_VERSION, SYSTEM_INSTRUCTIONS
from .tools import TOOL_SCHEMAS, strict_json_loads


def run_campaign(*, output_dir, ledger_path, budget_usd, models, case_ids=None,
                 repeats=3, seed=20261030, max_turns=8, max_output_tokens=None,
                 provider="anthropic", workers=1,
                 evaluate_fn=None):
    """Run one scheduled campaign; serialize concurrent resumes of its manifest."""
    output_dir = Path(output_dir).resolve()
    with _ledger_lock(output_dir / "campaign.json"):
        return _run_campaign(output_dir=output_dir, ledger_path=ledger_path,
                             budget_usd=budget_usd, models=models, case_ids=case_ids,
                             repeats=repeats, seed=seed, max_turns=max_turns,
                             max_output_tokens=max_output_tokens, provider=provider, workers=workers,
                             evaluate_fn=evaluate_fn)


def _run_campaign(*, output_dir, ledger_path, budget_usd, models, case_ids,
                  repeats, seed, max_turns, max_output_tokens, provider, workers, evaluate_fn):
    if provider not in ("anthropic", "openai"):
        raise ValueError("Choose provider anthropic or openai")
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 4:
        raise ValueError("workers must be an integer from 1 to 4")
    if max_output_tokens is None:
        max_output_tokens = 4000 if provider == "openai" else 2000
    if provider == "openai":
        from .openai_runner import OPENAI_API_VERSION as provider_api_version, OPENAI_MODEL_RATES as rates
        provider_tools = TOOL_SCHEMAS
    else:
        provider_api_version, rates, provider_tools = API_VERSION, MODEL_RATES, ANTHROPIC_TOOL_SCHEMAS
    if not isinstance(repeats, int) or isinstance(repeats, bool) or not 1 <= repeats <= 10:
        raise ValueError("repeats must be 1 to 10")
    if (not isinstance(models, (list, tuple)) or not models or len(models) > 4
            or any(not isinstance(model, str) or not model for model in models)
            or len(models) != len(set(models))):
        raise ValueError("Choose one to four distinct models")
    models = list(models)
    budget_nanousd = _budget_units(budget_usd)
    if isinstance(max_turns, bool) or not isinstance(max_turns, int) or not 1 <= max_turns <= 30:
        raise ValueError("max_turns must be an integer from 1 to 30")
    if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or not 128 <= max_output_tokens <= 16000:
        raise ValueError("max_output_tokens must be an integer from 128 to 16000")
    if evaluate_fn is None and any(model not in rates for model in models):
        raise ValueError("Unsupported model; pricing must be verified before adding a model")
    ledger_path = Path(ledger_path).resolve()
    cases = build_cases(seed)
    if case_ids is not None:
        if (not isinstance(case_ids, (list, tuple)) or not case_ids
                or any(not isinstance(case_id, str) for case_id in case_ids)
                or len(set(case_ids)) != len(case_ids) or not set(case_ids) <= {c["id"] for c in cases}):
            raise ValueError("Unknown or duplicate case IDs")
        cases = [c for c in cases if c["id"] in case_ids]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "campaign.json"
    config = {"provider": provider, "workers": workers, "models": models, "case_ids": [c["id"] for c in cases], "repeats": repeats, "seed": seed,
              "max_turns": max_turns, "max_output_tokens": max_output_tokens,
              "transport_kind": "live" if evaluate_fn is None else "injected_transport",
              "ledger_path": str(ledger_path), "budget_nanousd": budget_nanousd,
              "runner_version": RUNNER_VERSION, "provider_api_version": provider_api_version,
              "prompt_tools_hash": digest({"system": SYSTEM_INSTRUCTIONS, "tools": provider_tools}),
              "dataset_hash": digest([{k: c[k] for k in ("id", "documents", "expected")} for c in cases])}
    if provider == "openai":
        config.update(reasoning_effort="medium", service_tier="default", store=False)
    if manifest_path.exists():
        manifest = strict_json_loads(manifest_path.read_text(encoding="utf-8"), max_chars=50_000_000)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("config"), dict) or not isinstance(manifest.get("trials"), list):
            raise ValueError("Invalid campaign manifest; refusing to reset it")
        # Earlier v1.1 Claude manifests predate an explicit provider field.
        existing_config = dict(manifest["config"])
        existing_config.setdefault("provider", "anthropic")
        existing_config.setdefault("workers", 1)
        if existing_config != config:
            raise ValueError("Existing campaign has different configuration; do not overwrite it")
    else:
        manifest = {"version": "1.1.0", "created_at": datetime.now(timezone.utc).isoformat(),
                    "config": config, "scheduled_trials": len(cases)*len(models)*repeats,
                    "trials": [], "status": "planned",
                    "protocol": "Case-major, model-interleaved admission order for each repeat; bounded concurrent execution when workers > 1. All attempted trials retained in admission order. Resume skips attempted IDs, including failures."}
        _atomic_json(manifest_path, manifest)
    if evaluate_fn is None:
        if provider == "openai":
            from .openai_runner import evaluate_openai_case
            evaluate_fn = evaluate_openai_case
        else:
            from .anthropic_runner import evaluate_claude_case
            evaluate_fn = evaluate_claude_case
    attempted = {t["trial_id"] for t in manifest["trials"]}
    schedule = [(case, model, repeat, f"{model}__{case['id']}__r{repeat}")
                for repeat in range(1, repeats+1) for case in cases for model in models
                if f"{model}__{case['id']}__r{repeat}" not in attempted]
    stop_status = None
    stop_priority = {"stopped_on_runner_error": 1, "stopped_on_setup_error": 2, "budget_stopped": 3}

    def stop(status):
        nonlocal stop_status
        if stop_status is None or stop_priority[status] > stop_priority[stop_status]:
            stop_status = status

    def record_result(future, trial, case):
        # This function runs only in the scheduler thread. Worker threads receive
        # candidate inputs and return artifacts; they never mutate the manifest.
        try:
            run = future.result()
            if not isinstance(run, dict):
                raise ValueError("runner must return an artifact")
        except Exception as exc:
            trial.update(execution_status="setup_error", error_type=type(exc).__name__)
            stop("stopped_on_setup_error")
            return
        trial.update({k: run.get(k) for k in ("execution_status", "termination_reason", "run_dir", "returned_models", "usage", "duration_seconds")})
        trial["kind"] = run.get("kind", "model_run" if config["transport_kind"] == "live" else "injected_transport")
        if isinstance(run.get("submission"), dict):
            trial["submission"] = run["submission"]
            trial["grade"] = grade(case, run["submission"])
            _atomic_json(Path(run["run_dir"]) / "grade.json", trial["grade"])
        reason = str(run.get("termination_reason", ""))
        if "budget" in reason or run.get("execution_status") in ("budget_exhausted", "budget_stopped"):
            stop("budget_stopped")
        elif run.get("execution_status") in ("configuration_error", "ledger_error", "usage_unavailable", "transport_error", "invalid_api_response"):
            stop("stopped_on_runner_error")

    next_index = 0
    pending = {}
    def record_finished(completed):
        for future in completed:
            trial, case = pending.pop(future)
            record_result(future, trial, case)
            manifest["status"] = stop_status or "running"
            _atomic_json(manifest_path, manifest)

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="aerotrace-trial") as pool:
        while next_index < len(schedule) or pending:
            ready = {future for future in pending if future.done()}
            if ready:
                record_finished(ready)
                continue  # Drain newly completed work before replenishing slots.
            while stop_status is None and len(pending) < workers and next_index < len(schedule):
                if any(future.done() for future in pending):
                    break  # A failure may have completed while persisting a prior admission.
                case, model, repeat, trial_id = schedule[next_index]
                next_index += 1
                trial = {"trial_id": trial_id, "case_id": case["id"], "family": case["family"],
                         "requested_model": model, "repeat": repeat, "execution_status": "interrupted_or_running",
                         "grade": None}
                manifest["trials"].append(trial)
                manifest["status"] = "running"
                _atomic_json(manifest_path, manifest)  # Must precede submission and any API request.
                future = pool.submit(evaluate_fn, case, model, output_dir / "runs", budget_usd=budget_usd,
                                     ledger_path=ledger_path, max_turns=max_turns, max_output_tokens=max_output_tokens)
                pending[future] = (trial, case)
            if not pending:
                break
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            # Observe every completed result before admitting another trial: an
            # error in this batch stops new work even if a success completed too.
            record_finished(completed)
            # Already admitted trials finish and are recorded after a stop.
    manifest["status"] = stop_status or "all_planned_trials_attempted"
    _atomic_json(manifest_path, manifest)
    return manifest


def summarize_campaign(manifest):
    rows = []
    for model in manifest["config"]["models"]:
        trials = [t for t in manifest["trials"] if t["requested_model"] == model]
        graded = [t for t in trials if t.get("grade") is not None]
        passes = sum(t["grade"]["strict_pass"] for t in graded)
        rows.append({"model": model, "scheduled": len(manifest["config"]["case_ids"])*manifest["config"]["repeats"],
                     "attempted": len(trials), "graded": len(graded), "strict_passes": passes,
                     "strict_pass_rate_of_graded": passes/len(graded) if graded else None,
                     "strict_pass_rate_of_attempted": passes/len(trials) if trials else None,
                     "execution_errors_or_no_artifact": len(trials)-len(graded)})
    return {"campaign_status": manifest["status"], "provider": manifest["config"].get("provider", "anthropic"),
            "transport_kind": manifest["config"].get("transport_kind", "unspecified"), "models": rows,
            "interpretation": "Small correlated development suite; not a general model ranking. Inspect failures and unfinished trial counts."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--budget-usd", type=float, required=True)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--provider", choices=["anthropic", "openai"], default="anthropic")
    parser.add_argument("--workers", type=int, default=1, help="Concurrent trials, 1 to 4 (default: 1)")
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261030)
    parser.add_argument("--max-turns", type=int, default=8)
    parser.add_argument("--max-output-tokens", type=int, default=None,
                        help="Per-response limit (default: Claude 2000, OpenAI 4000)")
    args = parser.parse_args(argv)
    result = run_campaign(output_dir=args.out, ledger_path=args.ledger, budget_usd=args.budget_usd,
                          models=args.models, case_ids=args.cases, repeats=args.repeats, seed=args.seed,
                          max_turns=args.max_turns, max_output_tokens=args.max_output_tokens, provider=args.provider,
                          workers=args.workers)
    print(json.dumps(summarize_campaign(result), indent=2))
    return 0 if result["status"] == "all_planned_trials_attempted" else 1


if __name__ == "__main__":
    raise SystemExit(main())
