"""Claude Messages runner with an aggregate, crash-persistent spending ledger.

No calls are retried. Both transports must be injected for offline operation.
Reservations limit this harness's estimates, not the provider account's invoice.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request
import uuid

from .runner import (
    HTTP_TIMEOUT_SECONDS, MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES,
    MAX_TOOL_CALLS_PER_TURN, RUNNER_VERSION, SYSTEM_INSTRUCTIONS,
    _NoRedirects, _json_bytes, _sanitize, _utc_now, build_candidate_view,
)
from .tools import EvidenceTools, TOOL_SCHEMAS, strict_json_loads

MESSAGES_URL = "https://api.anthropic.com/v1/messages"
COUNT_TOKENS_URL = "https://api.anthropic.com/v1/messages/count_tokens"
API_VERSION = "2026-10-21"
PRICING_VERIFIED_DATE = "2026-11-06"
PRICING_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"
# Prices in integer nanodollars per token: input, output, 5m write, 1h write, read.
MODEL_RATES = {
    "claude-sonnet-5-5": (2000, 10000, 2500, 4000, 100),
    "claude-opus-5-5": (4000, 20000, 5000, 8000, 200),
}
MAX_AUTHORIZED_BUDGET_USD = 35
NANODOLLARS_PER_USD = 1_000_000_000
_THREAD_LOCKS: dict[str, Any] = {}
_THREAD_LOCKS_GUARD = threading.Lock()
ANTHROPIC_TOOL_SCHEMAS = [
    {"name": tool["name"], "description": tool["description"],
     "input_schema": copy.deepcopy(tool["parameters"])}
    for tool in TOOL_SCHEMAS
]


class BudgetExceeded(ValueError):
    """The next full reservation would exceed the shared spending ceiling."""


def _budget_units(value: Any) -> int:
    try:
        amount = Decimal(str(value))
        if isinstance(value, bool) or not amount.is_finite() or not 0 < amount <= MAX_AUTHORIZED_BUDGET_USD:
            raise ValueError("budget_usd must be positive and at most 35")
        result = int((amount * NANODOLLARS_PER_USD).to_integral_value(rounding=ROUND_FLOOR))
        if result <= 0:
            raise ValueError("budget_usd is below ledger precision")
        return result
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("budget_usd must be a finite number") from exc


def _atomic_json(path: Path, value: Any) -> None:
    """Same-directory replace prevents partially written ledger/run JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Windows can briefly deny rename while a scanner/indexer has an open
        # handle. Retry only that local atomic rename, with the caller's ledger
        # locks still held. Never retry a paid API request or replace by unlinking
        # the previous ledger: persistent denial must leave it intact and fail.
        for attempt in range(40):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 39:
                    raise
                time.sleep(0.025)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


@contextmanager
def _ledger_lock(path: Path):
    """Serialize threads and processes before any ledger read/replace.

    The stable .lock file must not be removed while a campaign can still run.
    Lock acquisition times out safely without authorizing a request.
    """
    path = path.resolve()
    # Windows byte-range locks alone do not provide a portable thread mutex.
    # Hold this mutex until the OS-lock handle has also closed, so one thread
    # cannot replace a ledger while another thread still has it open for reading.
    key = os.path.normcase(str(path))
    with _THREAD_LOCKS_GUARD:
        thread_lock = _THREAD_LOCKS.setdefault(key, threading.Lock())
    if not thread_lock.acquire(timeout=10):
        raise TimeoutError("spending ledger is locked")
    try:
        with _process_lock(path):
            yield
    finally:
        thread_lock.release()


@contextmanager
def _process_lock(path: Path):
    """OS lock for other processes; automatically released after a crash."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"0")
            stream.flush()
        deadline = time.monotonic() + 10
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (OSError, BlockingIOError):
                if time.monotonic() >= deadline:
                    raise TimeoutError("spending ledger is locked") from None
                time.sleep(0.025)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


class BudgetLedger:
    """All models, trials and processes in one study must share this path."""

    def __init__(self, path: str | Path, budget_usd: float, *, rates=None,
                 pricing_verified_date=PRICING_VERIFIED_DATE):
        self.path = Path(path).resolve()
        self.budget_nanousd = _budget_units(budget_usd)
        self.rates = copy.deepcopy(MODEL_RATES if rates is None else rates)
        if (not isinstance(self.rates, dict) or not self.rates or any(
                not isinstance(model, str) or not isinstance(values, (tuple, list))
                or len(values) < 2 or any(not _nonnegative_int(value) for value in values)
                for model, values in self.rates.items())):
            raise ValueError("invalid ledger rate table")
        self.pricing_verified_date = pricing_verified_date
        with _ledger_lock(self.path):
            state = self._read()
            # A later invocation can reduce, but never raise, the recorded cap.
            state["budget_nanousd"] = min(state["budget_nanousd"], self.budget_nanousd)
            _atomic_json(self.path, state)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": "aerotrace-budget/v1", "currency": "USD",
                    "budget_nanousd": self.budget_nanousd, "entries": []}
        state = strict_json_loads(self.path.read_text(encoding="utf-8"), max_chars=50_000_000)
        if (not isinstance(state, dict) or state.get("schema_version") != "aerotrace-budget/v1"
                or state.get("currency") != "USD" or not _nonnegative_int(state.get("budget_nanousd"))
                or not 0 < state["budget_nanousd"] <= MAX_AUTHORIZED_BUDGET_USD * NANODOLLARS_PER_USD
                or not isinstance(state.get("entries"), list)):
            raise ValueError("invalid spending ledger; refusing to reset it")
        seen = set()
        for entry in state["entries"]:
            if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                    or entry["id"] in seen or entry.get("status") not in ("reserved", "settled")
                    or not _nonnegative_int(entry.get("reserved_nanousd"))
                    or (entry["status"] == "settled" and not _nonnegative_int(entry.get("actual_nanousd")))):
                raise ValueError("invalid spending ledger entry; refusing to reset it")
            seen.add(entry["id"])
        return state

    @staticmethod
    def _committed(state: dict[str, Any]) -> int:
        return sum(entry["actual_nanousd"] if entry["status"] == "settled" else entry["reserved_nanousd"]
                   for entry in state["entries"])

    def reserve(self, *, model: str, input_tokens: int, max_output_tokens: int,
                run_id: str, turn: int) -> dict[str, Any]:
        if model not in self.rates or not _nonnegative_int(input_tokens) or not _nonnegative_int(max_output_tokens):
            raise ValueError("invalid reservation parameters")
        # Token counting is an estimate. Reserve 25% padding plus 1024 tokens.
        padded_input = (input_tokens * 5 + 3) // 4 + 1024
        amount = padded_input * self.rates[model][0] + max_output_tokens * self.rates[model][1]
        with _ledger_lock(self.path):
            state = self._read()
            ceiling = min(state["budget_nanousd"], self.budget_nanousd)
            if self._committed(state) + amount > ceiling:
                raise BudgetExceeded("aggregate budget cannot cover the next full reservation")
            entry = {"id": uuid.uuid4().hex, "run_id": run_id, "turn": turn, "model": model,
                     "status": "reserved", "reserved_at": _utc_now(), "counted_input_tokens": input_tokens,
                     "padded_input_tokens": padded_input, "max_output_tokens": max_output_tokens,
                     "reserved_nanousd": amount, "pricing_verified_date": self.pricing_verified_date}
            state["entries"].append(entry)
            _atomic_json(self.path, state)
            return copy.deepcopy(entry)

    def settle(self, reservation_id: str, actual_nanousd: int, usage: dict[str, Any]) -> dict[str, Any]:
        if not _nonnegative_int(actual_nanousd):
            raise ValueError("invalid actual cost")
        with _ledger_lock(self.path):
            state = self._read()
            matches = [entry for entry in state["entries"] if entry["id"] == reservation_id]
            if len(matches) != 1 or matches[0]["status"] != "reserved":
                raise ValueError("reservation is missing or already settled")
            entry = matches[0]
            entry.update(status="settled", actual_nanousd=actual_nanousd,
                         usage=usage, settled_at=_utc_now())
            _atomic_json(self.path, state)
            return {"reservation_exceeded": actual_nanousd > entry["reserved_nanousd"],
                    "committed_nanousd": self._committed(state), "budget_nanousd": state["budget_nanousd"]}

    def snapshot(self) -> dict[str, Any]:
        with _ledger_lock(self.path):
            state = self._read()
            state["committed_nanousd"] = self._committed(state)
            return state


def _live_post(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    if url not in (MESSAGES_URL, COUNT_TOKENS_URL):
        raise ValueError("only the fixed Anthropic endpoints are supported")
    secret = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not secret:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured")
    body = _json_bytes(payload)
    if len(body) > MAX_REQUEST_BYTES:
        raise ValueError("request exceeds size limit")
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Bearer " + secret, "Content-Type": "application/json",
        "anthropic-version": API_VERSION, "User-Agent": "AEROTRACE/" + RUNNER_VERSION,
    })
    opener = urllib.request.build_opener(_NoRedirects())
    with opener.open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("response exceeds size limit")
        result = strict_json_loads(body.decode("utf-8"), max_chars=MAX_RESPONSE_BYTES)
    if not isinstance(result, dict):
        raise ValueError("response must be an object")
    return result


def _known_cost(model: str, usage: Any) -> int | None:
    if not isinstance(model, str) or model not in MODEL_RATES or not isinstance(usage, dict):
        return None
    if not all(_nonnegative_int(usage.get(key)) for key in ("input_tokens", "output_tokens")):
        return None
    cache_read = usage.get("cache_read_input_tokens", 0)
    cache_write = usage.get("cache_creation_input_tokens", 0)
    if not all(_nonnegative_int(value) for value in (cache_read, cache_write)):
        return None
    creation = usage.get("cache_creation") or {}
    if not isinstance(creation, dict):
        return None
    five = creation.get("ephemeral_5m_input_tokens", 0)
    hour = creation.get("ephemeral_1h_input_tokens", 0)
    if not all(_nonnegative_int(value) for value in (five, hour)) or five + hour != cache_write:
        return None
    if (usage.get("speed", "standard") != "standard"
            or usage.get("service_tier", "standard") != "standard"
            or usage.get("inference_geo", "global") != "global"):
        return None
    server_usage = usage.get("server_tool_use")
    if server_usage is not None and (not isinstance(server_usage, dict)
                                    or any(value != 0 for value in server_usage.values())):
        return None
    rates = MODEL_RATES[model]
    return (usage["input_tokens"] * rates[0] + usage["output_tokens"] * rates[1]
            + five * rates[2] + hour * rates[3] + cache_read * rates[4])


def evaluate_claude_case(
    case: dict[str, Any], model: str, output_dir: str | Path, *,
    budget_usd: float, ledger_path: str | Path, max_turns: int = 8,
    max_output_tokens: int = 2000,
    request_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    count_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run and persist one ungraded candidate attempt, with no automatic retries."""
    candidate = build_candidate_view(case)
    if not isinstance(model, str) or model not in MODEL_RATES:
        raise ValueError("unsupported model; pricing must be verified before adding a model")
    _budget_units(budget_usd)
    if isinstance(max_turns, bool) or not isinstance(max_turns, int) or not 1 <= max_turns <= 30:
        raise ValueError("max_turns must be an integer from 1 to 30")
    if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or not 128 <= max_output_tokens <= 16000:
        raise ValueError("max_output_tokens must be an integer from 128 to 16000")
    if (request_fn is None) != (count_fn is None):
        raise ValueError("inject both request_fn and count_fn for offline operation")
    secret = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    start = time.monotonic()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:12]
    run_dir = Path(output_dir) / ("run_" + run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    artifact = {
        "schema_version": "aerotrace-run/v1", "runner_version": RUNNER_VERSION,
        "provider": "anthropic", "api_version": API_VERSION,
        "run_id": run_id, "run_dir": str(run_dir.resolve()), "case_id": candidate["id"],
        "kind": "model_run" if request_fn is None else "injected_transport",
        "requested_model": model, "returned_models": [], "started_at": _utc_now(),
        "completed_at": None, "duration_seconds": None, "execution_status": "running",
        "termination_reason": None, "submission": None, "turns": [],
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
                  "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
        "limits": {"max_turns": max_turns, "max_output_tokens_per_turn": max_output_tokens,
                   "http_timeout_seconds": HTTP_TIMEOUT_SECONDS},
        "budget": {"requested_budget_usd": budget_usd, "ledger_path": str(Path(ledger_path).resolve()),
                   "pricing_verified_date": PRICING_VERIFIED_DATE, "pricing_source": PRICING_SOURCE,
                   "known_cost_nanousd": 0, "unresolved_reservations": []},
        "candidate_sha256": hashlib.sha256(_json_bytes(candidate)).hexdigest(),
        "tools_sha256": hashlib.sha256(_json_bytes(ANTHROPIC_TOOL_SCHEMAS)).hexdigest(),
    }

    def persist():
        _atomic_json(run_dir / "run.json", _sanitize(artifact, secret))

    def stop(status, reason):
        artifact.update(execution_status=status, termination_reason=reason)

    _atomic_json(run_dir / "candidate.json", _sanitize(candidate, secret))
    persist()
    evidence = EvidenceTools(candidate)
    initial = {"case_id": candidate["id"], "title": candidate["title"],
               "instructions": candidate["instructions"],
               "available_documents": evidence.call("list_documents", {})["documents"]}
    messages = [{"role": "user", "content": json.dumps(initial, ensure_ascii=False)}]
    transport = request_fn or (lambda payload: _live_post(MESSAGES_URL, payload))
    counter = count_fn or (lambda payload: _live_post(COUNT_TOKENS_URL, payload))
    try:
        if request_fn is None and not secret:
            stop("configuration_error", "ANTHROPIC_API_KEY is not configured; no API request was made.")
        else:
            ledger = BudgetLedger(ledger_path, budget_usd)
            for index in range(1, max_turns + 1):
                payload = {"model": model, "system": SYSTEM_INSTRUCTIONS,
                           "messages": copy.deepcopy(messages), "tools": copy.deepcopy(ANTHROPIC_TOOL_SCHEMAS),
                           "max_tokens": max_output_tokens, "tool_choice": {"type": "auto"}}
                if len(_json_bytes(payload)) > MAX_REQUEST_BYTES:
                    stop("limit_reached", "request_size_limit")
                    break
                turn = {"turn": index, "started_at": _utc_now(), "request": copy.deepcopy(payload),
                        "count_response": None, "response": None, "tool_calls": []}
                artifact["turns"].append(turn)
                persist()
                turn_start = time.monotonic()
                try:
                    count_payload = {key: copy.deepcopy(value) for key, value in payload.items() if key != "max_tokens"}
                    counted = counter(count_payload)
                    if (not isinstance(counted, dict) or not _nonnegative_int(counted.get("input_tokens"))
                            or len(_json_bytes(counted)) > MAX_RESPONSE_BYTES):
                        raise ValueError("invalid token count response")
                    turn["count_response"] = copy.deepcopy(counted)
                except Exception as exc:
                    turn["error"] = {"type": type(exc).__name__, "stage": "count_tokens"}
                    stop("transport_error", "token_count_failed_without_retry")
                    break
                try:
                    reservation = ledger.reserve(model=model, input_tokens=counted["input_tokens"],
                                                 max_output_tokens=max_output_tokens, run_id=run_id, turn=index)
                except BudgetExceeded:
                    stop("budget_exhausted", "aggregate_budget_reservation_refused")
                    break
                turn["reservation"] = reservation
                artifact["budget"]["unresolved_reservations"].append(reservation["id"])
                persist()  # Durable reservation and run record precede every paid call.
                try:
                    response = transport(payload)
                    if not isinstance(response, dict) or len(_json_bytes(response)) > MAX_RESPONSE_BYTES:
                        raise ValueError("invalid response object or response size")
                    turn["response"] = copy.deepcopy(response)
                except Exception as exc:
                    turn["error"] = {"type": type(exc).__name__, "stage": "messages"}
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
                cost = _known_cost(returned_model, usage)
                if cost is None:
                    stop("usage_unavailable", "unknown_usage_or_pricing_reservation_retained")
                    break
                settlement = ledger.settle(reservation["id"], cost, _sanitize(copy.deepcopy(usage), secret))
                turn["settlement"] = settlement
                artifact["budget"]["known_cost_nanousd"] += cost
                artifact["budget"]["unresolved_reservations"].remove(reservation["id"])
                for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                    artifact["usage"][key] += usage.get(key, 0)
                artifact["usage"]["total_tokens"] = sum(artifact["usage"][key] for key in
                    ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                if settlement["reservation_exceeded"] or settlement["committed_nanousd"] > settlement["budget_nanousd"]:
                    stop("budget_stopped", "actual_cost_exceeded_budget_reservation")
                    break
                if returned_model != model:
                    stop("invalid_api_response", "returned_model_does_not_match_requested_model")
                    break
                content = response.get("content")
                if not isinstance(content, list) or len(content) > 64 or any(not isinstance(item, dict) for item in content):
                    stop("invalid_api_response", "invalid_content_blocks")
                    break
                stop_details = response.get("stop_details")
                if (response.get("stop_reason") == "refusal" or any(item.get("type") == "refusal" for item in content)
                        or isinstance(stop_details, dict) and stop_details.get("type") == "refusal"):
                    stop("refused", "model_refusal")
                    break
                reason = response.get("stop_reason")
                calls = [item for item in content if item.get("type") == "tool_use"]
                if reason == "max_tokens":
                    stop("limit_reached", "max_output_tokens_exhausted")
                    break
                if reason not in ("end_turn", "tool_use") or (reason == "tool_use") != bool(calls):
                    stop("invalid_api_response", "unsupported_or_inconsistent_stop_reason")
                    break
                messages.append({"role": "assistant", "content": copy.deepcopy(content)})
                if calls:
                    if len(calls) > MAX_TOOL_CALLS_PER_TURN:
                        stop("limit_reached", "tool_call_limit")
                        break
                    ids = [call.get("id") for call in calls]
                    if any(not isinstance(value, str) or not value or len(value) > 200 for value in ids) or len(set(ids)) != len(ids):
                        stop("invalid_api_response", "missing_or_duplicate_call_id")
                        break
                    results = []
                    for call in calls:
                        arguments = call.get("input")
                        tool_start = time.monotonic()
                        if len(_json_bytes(arguments)) > 10000:
                            result = {"ok": False, "error": "invalid_arguments", "message": "Tool arguments exceed the size limit."}
                        else:
                            result = evidence.call(call.get("name"), arguments)
                        turn["tool_calls"].append({"call_id": call["id"], "name": call.get("name"),
                            "arguments": copy.deepcopy(arguments), "result": result,
                            "duration_seconds": round(time.monotonic() - tool_start, 6)})
                        results.append({"type": "tool_result", "tool_use_id": call["id"],
                                        "content": json.dumps(result, ensure_ascii=False, allow_nan=False),
                                        "is_error": not result.get("ok", False)})
                    messages.append({"role": "user", "content": results})
                    persist()
                    continue
                text = "\n".join(item["text"] for item in content
                                 if item.get("type") == "text" and isinstance(item.get("text"), str))
                try:
                    submission = strict_json_loads(text)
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
        artifact["duration_seconds"] = round(time.monotonic() - start, 6)
        persist()
    return _sanitize(artifact, secret)
