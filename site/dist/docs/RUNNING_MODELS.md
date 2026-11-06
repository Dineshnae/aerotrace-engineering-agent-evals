# Running models

The site and `python -m aerotrace demo` run offline. A model trial starts only
when you explicitly invoke `run` or `aerotrace.campaign` with a configured API
key. Offline reference replays and injected test transports are not model
measurements.

Choose the provider that holds your API credits: `--provider openai` uses
`OPENAI_API_KEY`; `--provider anthropic` uses `ANTHROPIC_API_KEY`. Campaigns default
to Anthropic for compatibility with earlier releases. **Both providers require
an explicit budget and the same shared ledger** when charged to one allowance.
The provider and inference settings are immutable within a campaign directory.

## Claude setup

Use Python 3.11 or newer from the repository root. No Python packages are needed.
Configure `ANTHROPIC_API_KEY` in the launching process using a local secret prompt
or your secret manager. Never put the key in source, command arguments, screenshots
or published files. This runner sends it only to the fixed
`https://api.anthropic.com` endpoints and refuses redirects.

A PowerShell session can read the key without displaying it or putting it in
command history:

```powershell
$aeroSecret = Read-Host 'Anthropic API key' -AsSecureString
$aeroCredential = [System.Management.Automation.PSCredential]::new('api', $aeroSecret)
$env:ANTHROPIC_API_KEY = $aeroCredential.GetNetworkCredential().Password
```

After running the desired commands, remove the session value with
`Remove-Item Env:ANTHROPIC_API_KEY` and close the terminal. This setup step does
not make an API call. A Claude chat subscription does not configure API access.

The supported model IDs and standard global token rates were checked against
the official [model documentation](https://platform.claude.com/docs/en/about-claude/models/overview)
and [pricing](https://platform.claude.com/docs/en/about-claude/pricing) on
**6 November 2026**:

| Model ID | Input / million tokens | Output / million tokens |
| --- | ---: | ---: |
| `claude-sonnet-5-5` | $2 | $10 |
| `claude-opus-5-5` | $4 | $20 |

The adapter uses API version `2026-10-21`. It does not request fast mode,
priority service, region-restricted inference, server tools, or prompt caching.
Recheck model availability, API compatibility and prices before a later study;
add new models only with reviewed prices and regression checks.

## One trial, then a scheduled comparison

This single-case command can incur usage charges. Keep the ledger outside the
public `site/dist` directory and use **the same ledger path for every pilot,
model, repeat and campaign charged to the same allowance**:

```text
python -m aerotrace run --provider anthropic --model claude-sonnet-5-5 --case AT-001 --out private-runs/pilot --budget-usd 35 --ledger private-runs/budget.json --max-turns 8 --max-output-tokens 2000
```

Inspect the resulting `candidate.json`, `run.json`, `submission.json` when
present, and `grade.json`. The run records the exact prompts, tool requests and
results, provider responses, returned model IDs, limits, timestamps, usage and
termination reason. A structurally valid JSON submission is subsequently graded;
the model never receives the reference solution or grader feedback during a run.

Run a small pilot with two models and four cases:

```text
python -m aerotrace.campaign --out private-runs/pilot-study --ledger private-runs/budget.json --budget-usd 35 --models claude-sonnet-5-5 claude-opus-5-5 --cases AT-001 AT-003 AT-013 AT-020 --repeats 1
```

After checking the pilot traces and remaining allowance, the full comparison is:

```text
python -m aerotrace.campaign --out private-runs/full-study --ledger private-runs/budget.json --budget-usd 35 --models claude-sonnet-5-5 claude-opus-5-5 --repeats 3
```

This schedules 28 cases × 2 models × 3 repeats = **168 trials**, in case-major,
model-interleaved order within each repeat. Pilot costs remain in the shared
ledger. The allowance may stop execution before all planned trials finish;
168 is a schedule, not a claim of completed results or a price guarantee.

`campaign.json` is written before the first trial. Each attempt is written
atomically before its runner starts, and concurrent resumes of the same campaign
are serialized. Re-running the identical command skips every existing attempt,
including invalid output and interrupted trials. It does not selectively retry
failures. Changing cases, models, limits, seed, ledger path, budget or the prompt
and tool contract requires a different campaign directory. New campaigns must
still share the original ledger when they belong to the same allowance.
Injected offline transports are labelled in the manifest and summary, and their
campaign cannot be resumed as a live measurement.

`--workers` controls concurrent trials, from 1 to 4; its default is 1. The setting
is immutable for a campaign, and older manifests without it mean one worker.
Admission always follows the scheduled case-major, model-interleaved order.
Each attempt is persisted before its worker starts, and the manifest retains that
order even when responses finish out of order. Only the scheduler writes the
campaign manifest; each worker writes its own run artifacts.

After a setup, transport or budget failure is observed, no new trials are admitted.
Already admitted trials finish under the shared spending ledger and their outcomes
are retained. The scheduler drains all finished results before filling free slots.
Concurrency changes elapsed time and exposure to provider rate limits; report it
as part of the study protocol. A resume skips every earlier attempt, including
failures, and can continue only with the original settings.

A missing key, ledger failure, transport error, unknown pricing/usage or invalid
provider response stops the campaign for inspection. The recorded attempt stays
in the manifest. A failed JSON answer, refusal or exhausted model turn limit
remains an outcome and does not prevent later planned trials. The campaign exits
nonzero when it stops early. Report scheduled, attempted, graded and failed counts
together; the summary includes pass rates over both graded and attempted trials.

## How the allowance works

The Claude adapter requires an explicit positive budget, capped at **$35** in this
release. Its shared ledger uses integer nanodollars, atomic writes, a per-path
thread mutex and an operating system process lock. A later invocation can reduce
the stored cap but cannot increase it.
Never delete, reset or substitute this ledger to continue the same allowance.
The stable `.lock` file must remain in place while a runner may be using it.

Before every paid Messages request, the adapter calls the official
[token counting API](https://platform.claude.com/docs/en/build-with-claude/token-counting).
It reserves 125% of counted input plus 1,024 input tokens and the entire configured
output allowance. If that reservation would exceed the remaining cap, no Messages
request is made. Recorded provider usage settles the reservation at reviewed
prices. Unknown usage, a timeout or an uncertain failure retains the reservation.
There are no automatic API retries. A known cost exceeding its reservation is
recorded and stops the run.

This is a conservative **harness usage estimate**, not an account-wide billing
limit or invoice guarantee. Token counting is an estimate, prices can change,
and taxes or unrelated API use are outside the ledger. Use the provider's account
controls as well if an invoice ceiling is required. Do not release an unresolved
reservation without reconciling it against provider usage records.

## OpenAI setup and comparison

The budgeted Responses API adapter reads `OPENAI_API_KEY` locally and sends it
only to fixed `https://api.openai.com` endpoints, with redirects refused. Set
the environment variable through a local secret prompt, as above, substituting
`OPENAI_API_KEY` for `ANTHROPIC_API_KEY`. A ChatGPT subscription is separate from
API access and credits.

The supported standard-tier model rates were checked against the official
[OpenAI pricing documentation](https://developers.openai.com/api/docs/pricing)
on **6 November 2026**:

| Model ID | Ordinary input / million tokens | Output / million tokens |
| --- | ---: | ---: |
| `gpt-6.1-sol` | $2 | $10 |
| `gpt-6-luna` | $0.10 | $0.50 |

The campaign uses medium reasoning effort, default service tier, `store: false`,
and explicit cache mode without breakpoints. The CLI default remains eight turns
with 4,000 output tokens per response; output includes reasoning tokens. For this
document-and-calculation study, use **24 turns explicitly**, as in the commands
below. OpenAI requests disable parallel tool calls, so reading the evidence
documents, checking several numerical quantities across a load envelope, and
returning a final answer can require more than eight responses. The higher limit
allows that workflow while the shared spending cap still bounds estimated usage.

Record this limit before starting the study. Exact request settings and returned
model IDs remain in the private artifacts. A turn limit is part of the experiment,
not a guarantee that every case will complete; limit exhaustion remains a result.

Start with a single trial or a four-case, two-model pilot:

```text
python -m aerotrace run --provider openai --model gpt-6.1-sol --case AT-001 --out private-runs/openai-trial --budget-usd 35 --ledger private-runs/budget.json --max-turns 24 --max-output-tokens 4000
python -m aerotrace.campaign --provider openai --out private-runs/openai-pilot --ledger private-runs/budget.json --budget-usd 35 --models gpt-6.1-sol gpt-6-luna --cases AT-001 AT-003 AT-013 AT-020 --repeats 1 --max-turns 24 --max-output-tokens 4000 --workers 1
```

Inspect the pilot, then start the complete comparison using the same ledger:

```text
python -m aerotrace.campaign --provider openai --out private-runs/openai-full --ledger private-runs/budget.json --budget-usd 35 --models gpt-6.1-sol gpt-6-luna --repeats 3 --max-turns 24 --max-output-tokens 4000 --workers 4
```

This schedules 168 trials with at most four running together. As with Claude, all attempts are retained and the
allowance can stop the study early. Changing provider, cases, models, limits or
other declared settings requires a new study directory and a disclosed protocol
change, while preserving the same ledger for the shared allowance.

Before each paid Responses request, the runner calls the input-token counting
endpoint and reserves 125% of the count plus 1,024 input tokens and the entire
output limit. It stops above 200,000 counted input tokens, below the reviewed
long-context price transition. Known costs account for cached input and declared
cache-write lifetimes; unknown usage or pricing retains the reservation. No API
request is automatically retried. This is a conservative harness estimate, with
the same invoice and unrelated-use limitations described above.

The older unbudgeted `runner.evaluate_case` remains an internal compatibility
adapter for offline replay tests. The public `run --provider openai` command and
OpenAI campaigns use `openai_runner.evaluate_openai_case` with mandatory spending
accounting.

## Offline checks and publication

```text
python -m unittest tests.test_anthropic_runner tests.test_openai_budget_runner tests.test_runner tests.test_campaign tests.test_study_reporting -v
```

These tests block network access and inject response bodies. They exercise tool
round trips, candidate/reference separation, errors, secret redaction, durable
reservations, thread/process contention and campaign resume behavior. Passing
them verifies the implementation under those scenarios; it does not demonstrate
a successful live provider call.

Keep raw runs and ledgers private until reviewed for credentials, local paths and
unintended personal data. The source-release packager excludes these directories.
Publish measured results with their exact model IDs, trial counts, settings,
dataset hash, failures and trace provenance. Keep all attempted outcomes visible,
and disclose that these 28 correlated public development cases support a focused
engineering evaluation, not a general model ranking.
