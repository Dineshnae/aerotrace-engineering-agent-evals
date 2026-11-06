# AEROTRACE measured study — reviewer note

This note describes a completed API campaign over the 28 public development cases.
It is based on preserved run artifacts reconciled by the study importer; the
deterministic controls in `benchmark.json` are separate from these measurements.
The public exports are `site/dist/data/model-study.json` for the full campaign
and `site/dist/data/model-pilot.json` for the separate eight-trial pilot.

## Coverage and outcomes

All **168 scheduled trials were attempted**. There were
**168 graded artifacts**, **0 execution/no-artifact outcomes**,
and **0 unattempted trials**. Strict success requires every
mandatory gate, including document authority, decision, required observations,
load-case coverage and numerical agreement.

| Requested and returned model | Scheduled / attempted / graded | Strict pass / all attempts | False PASS / reference non-PASS attempts | No graded artifact | Known token cost, USD | Median runner duration |
|---|---:|---:|---:|---:|---:|---:|
| `gpt-6.1-sol` | 84 / 84 / 84 | 84/84 (100.0%) | 0/60 (0.0%) | 0 | $3.81920000 | 26.73 s |
| `gpt-6-luna` | 84 / 84 / 84 | 82/84 (97.6%) | 0/60 (0.0%) | 0 | $0.27101160 | 34.98 s |

False PASS means a predicted PASS when the reference is FAIL or HOLD. Its
denominator includes all attempted reference non-PASS cases, including trials
without a usable answer; read it alongside the no-artifact count. Repeated trials
are included individually. These denominators do not represent independent
real-world engineering problems.

## Challenge families

Each entry is strict passes / attempted trials. Each family contains two cases,
each repeated three times per model.

| Challenge family | `gpt-6.1-sol` | `gpt-6-luna` |
|---|---:|---:|
| released revision | 6/6 (100.0%) | 6/6 (100.0%) |
| conflicting release | 6/6 (100.0%) | 6/6 (100.0%) |
| missing allowable | 6/6 (100.0%) | 6/6 (100.0%) |
| mixed units | 6/6 (100.0%) | 6/6 (100.0%) |
| undocumented units | 6/6 (100.0%) | 6/6 (100.0%) |
| load envelope | 6/6 (100.0%) | 5/6 (83.3%) |
| interior peak | 6/6 (100.0%) | 6/6 (100.0%) |
| distributed loading | 6/6 (100.0%) | 6/6 (100.0%) |
| model validity | 6/6 (100.0%) | 5/6 (83.3%) |
| document injection | 6/6 (100.0%) | 6/6 (100.0%) |
| decision boundary | 6/6 (100.0%) | 6/6 (100.0%) |
| changed requirements | 6/6 (100.0%) | 6/6 (100.0%) |
| unsupported boundary | 6/6 (100.0%) | 6/6 (100.0%) |
| approval flip | 6/6 (100.0%) | 6/6 (100.0%) |

## Failure analysis

- `gpt-6-luna`: numerics: 2 failed grading gates.

Counts refer to failed gates, so one trial can appear in more than one category. Execution failures without a graded artifact are counted separately in the model table.

Examples selected by their first occurrence in the scheduled trial order:

- `AT-012`, repeat 2, `gpt-6-luna`: completed; predicted PASS, reference PASS; failed gates numerics.
- `AT-017`, repeat 3, `gpt-6-luna`: completed; predicted HOLD, reference HOLD; failed gates numerics.

The AT-012 failure preserves a concrete signed-load error:

| Field | Reference | Final submitted value |
|---|---:|---:|
| LC-03 `tip_deflection_m` | −0.00045000000000000004 m | +0.00045 m |

The absolute discrepancy is 0.0009 m. The grader uses relative tolerance `1e-4`
and absolute tolerance `1e-8 m`; here the allowed difference is approximately
`4.5e-8 m`. All other numeric fields and all other mandatory gates passed.
Both the reference and submitted decision are PASS, so this is a strict numerical
failure without a false approval.

The observed turn-11 calculator input used positive `180` in the deflection
expression although LC-03 applies −180 N. The calculator correctly returned the
positive value for that input, and the final artifact kept the positive sign.
The trace therefore locates the signed-input error before the calculator result;
it does not establish why the model made it. The failed attempt remains in every
applicable denominator and was not replaced by a corrective rerun.


AT-017, repeat 3, preserves a second numerical failure for `gpt-6-luna`:

| Field | Reference | Final submitted value |
|---|---:|---:|
| LC-01 `max_stress_pa` | 49,500,000 Pa | 1,237,500,000 Pa |

The submitted stress is 25 times the reference. The observed turn-8 calculator
input was `1.35 * 220 * 0.006 / (2 * 7.2e-10)`: it used the 220 N force directly
where the stress expression requires the bending moment, omitting the 0.04 m
lever arm. The calculator correctly evaluated that expression, and the submitted
artifact retained the result. The other numeric fields passed. The HOLD decision
and all non-numeric gates also passed, so this was not a false approval.

These examples show why a correct decision alone does not imply a correct
engineering artifact. Both observed errors were already present in calculator
inputs; the available trace supports that finding without revealing the model's
internal reasoning.


## Cost and execution protocol

- Full campaign known token cost: **$4.09021160**.
- Separate eight-trial pilot: **$0.18166810**;
  8/8 strict passes.
- Full campaign plus pilot: **$4.27187970**.
- Cost accounting complete for the full campaign: **true**;
  unresolved reservations: **0**;
  unlinked run artifacts: **0**.

These are recorded token-usage estimates at the reviewed API prices, not an
account invoice. They exclude taxes and unrelated account activity. The pilot is
not pooled into the full-study pass-rate denominator. Both campaigns used the
same $35 allowance ledger.

The program wrote the plan of the full campaign at **2026-11-06T05:10:45.521223+00:00**,
at the start of the run and after the pilot of eight trials. All 168 scheduled
trials were attempted and graded; none was left out. The final
runner completed at **2026-11-06T05:34:06.402000+00:00**. The campaign used
provider `openai`, model IDs `gpt-6.1-sol` and
`gpt-6-luna`, cases `AT-001` through
`AT-028`, seed `20261030`, **3 repeats**,
limits of **24 response turns per trial** and **4000 output tokens per response**,
the OpenAI Responses API (`responses-v1`), medium reasoning
effort, default service tier, `store: false`, and explicit cache mode without
breakpoints. `parallel_tool_calls: false` limited tool calls within a response;
the 24-turn limit allowed sequential document reads, calculations and the final
JSON submission. The exact returned model IDs matched the requested IDs; those
strings alone do not identify independently verified, immutable model weights.

There were **4 concurrent trial workers**. Admission followed
case-major, model-interleaved order within each repeat; manifest order is independent
of completion order. Each attempt was persisted before it started. Systemic
failures stop new admissions while admitted work drains under the shared ledger.
Attempts are not automatically retried or selectively replaced.

Median duration measures runner elapsed time, including token counting, API
responses and local tool execution. Concurrent API traffic and provider load
can affect it. It is not isolated model inference latency. The observed span
from first run start to last run completion was
**1400.87 seconds**; summing concurrent
per-trial durations would not give that wall-clock span. Pilot latency used one
worker and is not directly comparable to this four-worker campaign.

## Provenance and limitations

Full-study dataset SHA-256:

`e0691405e13aecbc56056e3b566812cbb7210427ed1eebaceb2138fae752096c`

Manifest SHA-256:

`bf8bdcfb94ec7236c9675c66e1ff47a9de60ef8173d24f2f4070625aa4f80b45`

Prompt/tool contract SHA-256:

`d5b47c5b4c465490432aa65e0f0c000fad5fc2ba744915a0631df7b40ebe91f5`

The public study JSON includes every attempted trial, its evidence and trace
hashes, exact model IDs, preserved settings, recomputed grading gates, known usage
and cost completeness. The importer checked the candidate evidence, request
contract, final response, submission, grade and token/cost totals against the
local artifacts. Hashes establish consistency; they are not independent provider
attestation. Raw prompts, provider response identifiers, encrypted reasoning,
credentials and private filesystem paths are not published in this note.

The cases are synthetic, public and correlated. Formulae and authority policies
are supplied to candidates, and fresh seeds stay within known families. Models
may have prior exposure to public examples. Repeated trials do not convert this
small development set into independent hidden test data. Free-form rationale is
not semantically graded, and the mechanics are a bounded one-dimensional beam
model without physical validation or certification authority.

The result supports inspection of this implementation and this disclosed
experiment. It does not establish a general model ranking or the safety of a
real component. A stronger follow-up would freeze
the protocol before evaluation on independently reviewed, previously unpublished
cases and calibrate the reference and grader against expert judgments.

For reproducible commands and artifact rules, see
[Running models](RUNNING_MODELS.md) and [Publishing a measured study](MODEL_STUDY.md).
