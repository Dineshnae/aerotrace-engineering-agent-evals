"""Budgeted, stateless Responses API trials with preserved evidence and usage.

Only local evidence/arithmetic tools are exposed. Requests are never retried;
uncertain charges retain their shared-ledger reservation.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Callable
import urllib.error
import urllib.request
import uuid

from .anthropic_runner import BudgetExceeded, BudgetLedger, _atomic_json, _budget_units, _nonnegative_int
from .runner import (HTTP_TIMEOUT_SECONDS, MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES,
                     MAX_TOOL_CALLS_PER_TURN, RUNNER_VERSION, SYSTEM_INSTRUCTIONS,
                     _NoRedirects, _json_bytes, _sanitize, _utc_now, build_candidate_view)
from .tools import EvidenceTools, TOOL_SCHEMAS, strict_json_loads

RESPONSES_URL = "https://api.openai.com/v1/responses"
INPUT_TOKENS_URL = RESPONSES_URL + "/input_tokens"
OPENAI_API_VERSION = "responses-v1"
OPENAI_PRICING_VERIFIED_DATE = "2026-11-06"
OPENAI_PRICING_SOURCE = "https://developers.openai.com/api/docs/pricing"
# Integer nanodollars/token: ordinary input, output, 30m write, 12h write, cache read.
OPENAI_MODEL_RATES = {
    "gpt-6.1-sol": (2000, 10000, 2500, 5000, 100),
    "gpt-6-luna": (100, 500, 125, 250, 10),
}
# Deliberately below the long-context price transition and far above these cases.
MAX_PRICED_INPUT_TOKENS = 200_000


def _known_openai_cost(model: str, usage: Any, *, service_tier="default") -> int | None:
    if not isinstance(model, str) or model not in OPENAI_MODEL_RATES or service_tier != "default" or not isinstance(usage, dict):
        return None
    if not all(_nonnegative_int(usage.get(key)) for key in ("input_tokens", "output_tokens", "total_tokens")):
        return None
    incoming, outgoing = usage["input_tokens"], usage["output_tokens"]
    if incoming > MAX_PRICED_INPUT_TOKENS or usage["total_tokens"] != incoming + outgoing:
        return None
    details = usage.get("input_tokens_details")
    output_details = usage.get("output_tokens_details", {})
    if not isinstance(details, dict) or not isinstance(output_details, dict):
        return None
    cached = details.get("cached_tokens")
    written = details.get("cache_write_tokens", 0)
    writes = details.get("cache_write_tokens_details", {})
    if not isinstance(writes, dict):
        return None
    short, long = writes.get("ttl_30m_tokens", 0), writes.get("ttl_12h_tokens", 0)
    reasoning = output_details.get("reasoning_tokens", 0)
    if (not all(_nonnegative_int(value) for value in (cached, written, short, long, reasoning))
            or short + long != written or cached + written > incoming or reasoning > outgoing):
        return None
    rates = OPENAI_MODEL_RATES[model]
    return ((incoming - cached - written) * rates[0] + outgoing * rates[1]
            + short * rates[2] + long * rates[3] + cached * rates[4])


def _zero_tool_usage(value):
    if value is None:
        return True
    if isinstance(value, dict):
        return all(_zero_tool_usage(child) for child in value.values())
    return _nonnegative_int(value) and value == 0


def _live_openai_post(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    if url not in (RESPONSES_URL, INPUT_TOKENS_URL):
        raise ValueError("only fixed OpenAI endpoints are supported")
    secret = os.environ.get("OPENAI_API_KEY", "").strip()
    if not secret:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    body = _json_bytes(payload)
    if len(body) > MAX_REQUEST_BYTES:
        raise ValueError("request exceeds size limit")
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Bearer " + secret, "Content-Type": "application/json",
        "User-Agent": "AEROTRACE/" + RUNNER_VERSION,
    })
    opener = urllib.request.build_opener(_NoRedirects())
    with opener.open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("response exceeds size limit")
        result = strict_json_loads(raw.decode("utf-8"), max_chars=MAX_RESPONSE_BYTES)
    if not isinstance(result, dict):
        raise ValueError("response must be an object")
    return result


def evaluate_openai_case(case, model, output_dir, *, budget_usd, ledger_path,
                         max_turns=8, max_output_tokens=4000,
                         request_fn: Callable | None = None, count_fn: Callable | None = None):
    """Run one ungraded candidate; both transports must be injected offline."""
    candidate = build_candidate_view(case)
    if not isinstance(model, str) or model not in OPENAI_MODEL_RATES:
        raise ValueError("unsupported model; verify pricing before adding a model")
    _budget_units(budget_usd)
    if isinstance(max_turns, bool) or not isinstance(max_turns, int) or not 1 <= max_turns <= 30:
        raise ValueError("max_turns must be an integer from 1 to 30")
    if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or not 128 <= max_output_tokens <= 16000:
        raise ValueError("max_output_tokens must be an integer from 128 to 16000")
    if (request_fn is None) != (count_fn is None):
        raise ValueError("inject both transports for offline operation")
    secret = os.environ.get("OPENAI_API_KEY", "").strip()
    started = time.monotonic()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:12]
    run_dir = Path(output_dir) / ("run_" + run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    artifact = {
        "schema_version": "aerotrace-run/v1", "runner_version": RUNNER_VERSION,
        "provider": "openai", "api_version": OPENAI_API_VERSION,
        "run_id": run_id, "run_dir": str(run_dir.resolve()), "case_id": candidate["id"],
        "kind": "model_run" if request_fn is None else "injected_transport",
        "requested_model": model, "returned_models": [], "started_at": _utc_now(),
        "completed_at": None, "duration_seconds": None, "execution_status": "running",
        "termination_reason": None, "submission": None, "turns": [],
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
                  "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "reasoning_tokens": 0},
        "limits": {"max_turns": max_turns, "max_output_tokens_per_turn": max_output_tokens,
                   "http_timeout_seconds": HTTP_TIMEOUT_SECONDS, "max_priced_input_tokens": MAX_PRICED_INPUT_TOKENS},
        "budget": {"requested_budget_usd": budget_usd, "ledger_path": str(Path(ledger_path).resolve()),
                   "pricing_verified_date": OPENAI_PRICING_VERIFIED_DATE, "pricing_source": OPENAI_PRICING_SOURCE,
                   "known_cost_nanousd": 0, "unresolved_reservations": []},
        "candidate_sha256": hashlib.sha256(_json_bytes(candidate)).hexdigest(),
        "tools_sha256": hashlib.sha256(_json_bytes(TOOL_SCHEMAS)).hexdigest(),
    }
    def persist():
        _atomic_json(run_dir / "run.json", _sanitize(artifact, secret))
    def stop(status, reason):
        artifact.update(execution_status=status, termination_reason=reason)
    _atomic_json(run_dir / "candidate.json", _sanitize(candidate, secret))
    persist()
    tools = EvidenceTools(candidate)
    initial = {"case_id": candidate["id"], "title": candidate["title"], "instructions": candidate["instructions"],
               "available_documents": tools.call("list_documents", {})["documents"]}
    history = [{"role": "user", "content": json.dumps(initial, ensure_ascii=False)}]
    transport = request_fn or (lambda payload: _live_openai_post(RESPONSES_URL, payload))
    counter = count_fn or (lambda payload: _live_openai_post(INPUT_TOKENS_URL, payload))
    try:
        if request_fn is None and not secret:
            stop("configuration_error", "OPENAI_API_KEY is not configured; no API request was made.")
        else:
            ledger = BudgetLedger(ledger_path, budget_usd, rates=OPENAI_MODEL_RATES,
                                  pricing_verified_date=OPENAI_PRICING_VERIFIED_DATE)
            for index in range(1, max_turns + 1):
                payload = {"model": model, "instructions": SYSTEM_INSTRUCTIONS,
                           "input": copy.deepcopy(history), "tools": copy.deepcopy(TOOL_SCHEMAS),
                           "tool_choice": "auto", "parallel_tool_calls": False,
                           "reasoning": {"effort": "medium"}, "service_tier": "default",
                           "store": False, "include": ["reasoning.encrypted_content"],
                           "prompt_cache_options": {"mode": "explicit"},
                           "max_output_tokens": max_output_tokens}
                if len(_json_bytes(payload)) > MAX_REQUEST_BYTES:
                    stop("limit_reached", "request_size_limit")
                    break
                turn = {"turn": index, "started_at": _utc_now(), "request": copy.deepcopy(payload),
                        "count_response": None, "response": None, "tool_calls": []}
                artifact["turns"].append(turn)
                persist()
                turn_start = time.monotonic()
                try:
                    count_payload = {key: copy.deepcopy(payload[key]) for key in
                                     ("model", "instructions", "input", "tools", "tool_choice", "reasoning")}
                    counted = counter(count_payload)
                    if (not isinstance(counted, dict) or not _nonnegative_int(counted.get("input_tokens"))
                            or len(_json_bytes(counted)) > MAX_RESPONSE_BYTES):
                        raise ValueError("invalid token count response")
                    turn["count_response"] = copy.deepcopy(counted)
                except Exception as exc:
                    turn["error"] = {"type": type(exc).__name__, "stage": "count_tokens"}
                    if isinstance(exc, urllib.error.HTTPError):
                        turn["error"]["http_status"] = exc.code
                    stop("transport_error", "token_count_failed_without_retry")
                    break
                if counted["input_tokens"] > MAX_PRICED_INPUT_TOKENS:
                    stop("limit_reached", "priced_input_token_limit")
                    break
                try:
                    reservation = ledger.reserve(model=model, input_tokens=counted["input_tokens"],
                                                 max_output_tokens=max_output_tokens, run_id=run_id, turn=index)
                except BudgetExceeded:
                    stop("budget_exhausted", "aggregate_budget_reservation_refused")
                    break
                turn["reservation"] = reservation
                artifact["budget"]["unresolved_reservations"].append(reservation["id"])
                persist()
                try:
                    response = transport(payload)
                    if not isinstance(response, dict) or len(_json_bytes(response)) > MAX_RESPONSE_BYTES:
                        raise ValueError("invalid response object or size")
                    turn["response"] = copy.deepcopy(response)
                except Exception as exc:
                    turn["error"] = {"type": type(exc).__name__, "stage": "responses"}
                    if isinstance(exc, urllib.error.HTTPError):
                        turn["error"]["http_status"] = exc.code
                    stop("transport_error", "request_failed_without_retry_reservation_retained")
                    break
                finally:
                    turn["duration_seconds"] = round(time.monotonic() - turn_start, 6)
                returned_model = response.get("model")
                if isinstance(returned_model, str) and returned_model not in artifact["returned_models"]:
                    artifact["returned_models"].append(returned_model)
                usage = response.get("usage")
                cost = _known_openai_cost(returned_model, usage, service_tier=response.get("service_tier"))
                reasoning_config = response.get("reasoning")
                if reasoning_config is None:
                    reasoning_config = {}
                if (not _zero_tool_usage(response.get("tool_usage")) or not isinstance(reasoning_config, dict)
                        or reasoning_config.get("mode", "standard") != "standard"):
                    cost = None
                if cost is None:
                    stop("usage_unavailable", "unknown_usage_or_pricing_reservation_retained")
                    break
                settlement = ledger.settle(reservation["id"], cost, _sanitize(copy.deepcopy(usage), secret))
                turn["settlement"] = settlement
                artifact["budget"]["known_cost_nanousd"] += cost
                artifact["budget"]["unresolved_reservations"].remove(reservation["id"])
                for key in ("input_tokens", "output_tokens", "total_tokens"):
                    artifact["usage"][key] += usage[key]
                artifact["usage"]["cache_read_input_tokens"] += usage["input_tokens_details"].get("cached_tokens", 0)
                artifact["usage"]["cache_creation_input_tokens"] += usage["input_tokens_details"].get("cache_write_tokens", 0)
                artifact["usage"]["reasoning_tokens"] += usage.get("output_tokens_details", {}).get("reasoning_tokens", 0)
                if settlement["reservation_exceeded"] or settlement["committed_nanousd"] > settlement["budget_nanousd"]:
                    stop("budget_stopped", "actual_cost_exceeded_budget_reservation")
                    break
                if returned_model != model:
                    stop("invalid_api_response", "returned_model_does_not_match_requested_model")
                    break
                status = response.get("status")
                if status == "incomplete":
                    stop("api_incomplete", "response_not_completed")
                    break
                if status != "completed":
                    stop("invalid_api_response", "unsupported_response_status")
                    break
                output = response.get("output")
                if (not isinstance(output, list) or len(output) > 64
                        or any(not isinstance(item, dict) or item.get("type") not in
                               ("message", "reasoning", "function_call") for item in output)):
                    stop("invalid_api_response", "invalid_output_items")
                    break
                text_parts, refusal, invalid = [], False, False
                for item in output:
                    if item["type"] != "message":
                        continue
                    content = item.get("content")
                    if not isinstance(content, list):
                        invalid = True
                        break
                    for part in content:
                        if not isinstance(part, dict):
                            invalid = True
                            break
                        if part.get("type") == "refusal":
                            refusal = True
                        elif part.get("type") == "output_text" and isinstance(part.get("text"), str):
                            text_parts.append(part["text"])
                        else:
                            invalid = True
                if invalid:
                    stop("invalid_api_response", "invalid_message_content")
                    break
                if refusal:
                    stop("refused", "model_refusal")
                    break
                history.extend(copy.deepcopy(output))
                calls = [item for item in output if item["type"] == "function_call"]
                if calls:
                    if len(calls) > MAX_TOOL_CALLS_PER_TURN:
                        stop("limit_reached", "tool_call_limit")
                        break
                    ids = [call.get("call_id") for call in calls]
                    if any(not isinstance(value, str) or not value or len(value) > 200 for value in ids) or len(set(ids)) != len(ids):
                        stop("invalid_api_response", "missing_or_duplicate_call_id")
                        break
                    for call in calls:
                        arguments = None
                        tool_start = time.monotonic()
                        try:
                            arguments = strict_json_loads(call.get("arguments"), max_chars=10000)
                            result = tools.call(call.get("name"), arguments)
                        except (ValueError, TypeError):
                            result = {"ok": False, "error": "invalid_tool_arguments", "message": "Arguments must be strict JSON."}
                        turn["tool_calls"].append({"call_id": call["call_id"], "name": call.get("name"),
                            "raw_arguments": call.get("arguments"), "arguments": arguments, "result": result,
                            "duration_seconds": round(time.monotonic() - tool_start, 6)})
                        history.append({"type": "function_call_output", "call_id": call["call_id"],
                                        "output": json.dumps(result, ensure_ascii=False, allow_nan=False)})
                    persist()
                    continue
                try:
                    submission = strict_json_loads("\n".join(text_parts))
                    if not isinstance(submission, dict):
                        raise ValueError("submission is not an object")
                except (ValueError, TypeError):
                    stop("invalid_submission", "final_answer_is_not_a_strict_json_object")
                    break
                artifact["submission"] = submission
                _atomic_json(run_dir / "submission.json", _sanitize(submission, secret))
                stop("completed", "submission_received_ungraded")
                break
            else:
                stop("limit_reached", "max_turns_exhausted")
    except (ValueError, OSError) as exc:
        artifact["error"] = {"type": type(exc).__name__}
        stop("ledger_error", "budget_ledger_failed_no_further_request")
    finally:
        artifact["completed_at"] = _utc_now()
        artifact["duration_seconds"] = round(time.monotonic() - started, 6)
        persist()
    return _sanitize(artifact, secret)
