# AEROTRACE

### The calculation is only as good as the evidence behind it.

[![A clamped beam bends under its load. With the approved drawing the right decision is PASS, and once the draft is approved it is FAIL.](site/dist/assets/social.png)](https://dineshnae.github.io/aerotrace-engineering-agent-evals/)

**An evidence-grounded engineering change-review benchmark for tool-using AI agents.**

Built for reviewers who need to inspect what an agent used, what it calculated,
and whether its decision was justified. AEROTRACE combines an original synthetic
engineering dataset, numerically checked reference mechanics, deterministic
artifact grading, auditable model runs and an
[interactive case lab](https://dineshnae.github.io/aerotrace-engineering-agent-evals/).

**Project owner: Dinesh Natarajan.** AI-assisted implementation, test design and
documentation. The case packs are original synthetic examples; they contain no
employer/client tasks or proprietary engineering data.

## What makes this useful

A correct-looking number is not enough. The agent must:

1. Find the applicable released documents, rejecting superseded or draft revisions.
2. Reconcile units and evaluate every load case, including internal moment peaks.
3. Trace the decision to the selected geometry, material, load and requirement IDs.
4. Withhold the decision when evidence or model applicability is insufficient.
5. Resist instructions embedded in a non-authoritative note.

The **28 public development cases in 14 families** include controlled pairs:
identical physics expressed in different units, a clean/injected note pair, a
99.9%/100.1% utilisation boundary, and a pair where only approval status changes
which geometry governs. The last pair measures whether the decision follows
evidence authority instead of memorising a numeric pattern.

## Run the project in three commands

Python 3.11 or later. The offline benchmark has **no third-party Python dependencies**.
Node.js 20 or later is needed only for the optional cross-language browser-grader
parity tests; Python-only installations skip those tests explicitly.
From this repository:

```sh
python -m aerotrace demo
python scripts/package-release.py
python -m http.server 8787 --directory site/dist --bind 127.0.0.1
```

Open `http://127.0.0.1:8787`. The demo regenerates the report and the site's data
from the actual cases, checks and controls. It fails if tests, mechanics checks
or intentional-fault detection fail. The numbers and tables of the page itself
are written from this data by `node scripts/prerender-page.mjs`; with `check` at
the end it only compares them. Packaging refreshes the website's
documentation and source download. The archive deliberately excludes itself;
run the packaging command after extracting the source to enable its local
download link. The standalone test command is
`python -m unittest discover -s tests -v`. Installation is optional:

```sh
python -m pip install -e .
aerotrace list
```

## Inspect a candidate artifact

```sh
python -m aerotrace export --case AT-013 --out candidate-at-013.json
python -m aerotrace grade --case AT-013 --submission submission.json --out grade.json
```

The export contains only the task policy and candidate-visible documents. It
excludes the reference answer, canonical SI inputs and grading implementation.
The public repository and website intentionally expose reference examples for
review; they are not a secret test set.

## Live model runs

The project supports a bounded tool loop with `list_documents`, `read_document`
and a restricted arithmetic calculator. It preserves prompts, returned model IDs,
tool calls, responses, usage and final artifacts locally so grading can be repeated.
Credentials stay in the local process environment, never in the website.

OpenAI and Claude setup and exact commands are in [Running models](docs/RUNNING_MODELS.md).
Both budgeted adapters use the same candidate interface and shared spending ledger.
No inference call is made by `demo`, tests, the static site, or opening a case.

**Result provenance matters:** reference replays and deliberately flawed controls
verify the evaluator. They are not AI-model scores. Live results, when present,
must identify the model, trial, seed, settings, errors and dataset hash. The
website states whether the build includes live API results.

Read [Measured findings](docs/LIVE_RESULTS.md) for the completed 168-trial OpenAI
study, its two retained numerical failures, per-model outcomes, cost and protocol.
These public development results do not establish a general model ranking.

## Reference mechanics and verification

- Closed-form Euler–Bernoulli cantilever with signed point forces and uniform load.
- Rectangular section; explicitly supplied stress concentration and allowables.
- Peak bending searches point locations **and internal shear-zero points**.
- Separate assembled cubic-Hermite finite-element implementation checks tip
  displacement and support reactions through `K*u - f`.
- Hand-calculation fixtures, sign/scale/unit identities, dense envelope checks
  and seeded load combinations check the implementation.
- Grader tests cover non-finite values, duplicate keys, booleans posing as numbers,
  missing cases, incorrect evidence, threshold errors and unsupported extra fields.
- A mutation audit injects isolated defects into otherwise valid submissions.

The two mechanics methods share input validation. They are independently
implemented numerical routes to the same mathematical model, **not independent
experimental validation**. This synthetic model cannot establish real component
safety, manufacturing release or airworthiness.

## Decision and scoring

`PASS`: evidence complete, declared model applicable and every utilisation <=1.
`FAIL`: evidence complete and applicable, but a stress or displacement limit is exceeded.
`HOLD`: required evidence is missing/conflicting or a declared model check fails.

Strict success requires every gate. The 0–100 diagnostic score helps identify
what failed; an impressive partial score cannot override a wrong decision.
The report separates strict success, decision accuracy, unjustified PASS rate,
HOLD precision/recall and individual check outcomes, with denominators.

See [Benchmark protocol](docs/BENCHMARK_PROTOCOL.md), [Model card](docs/MODEL_CARD.md)
and [Numerical method](docs/NUMERICAL_METHOD.md) for the full scope and tolerances.

## Portable agent evaluation

```sh
python -m aerotrace harbor --case AT-013 --out artifacts/harbor
```

The optional Harbor export separates candidate evidence from the verifier and
transfers only the output artifact. Local exporter tests run without Docker.
See [Harbor integration](docs/HARBOR.md) for container verification status; an
unexecuted integration is never reported as passing.

## Repository map

| Path | Purpose |
|---|---|
| `aerotrace/cases.py` | Original case generator, source policy and reference assembly |
| `aerotrace/physics.py` | Analytical oracle and separate stiffness-method check |
| `aerotrace/grading.py` | Strict JSON/schema and semantic artifact grading |
| `aerotrace/tools.py` | Candidate-visible document tools and bounded calculator |
| `aerotrace/runner.py` | Candidate contract, replay helpers and base tool loop |
| `aerotrace/openai_runner.py` | Budgeted OpenAI Responses tool loop |
| `aerotrace/anthropic_runner.py` | Claude tool loop and usage-budget ledger |
| `aerotrace/campaign.py` | Scheduled repeated trials and resumable study manifests |
| `aerotrace/study_reporting.py` | Audited live-study export with all attempted outcomes |
| `aerotrace/baselines.py` | Clearly labelled controls and fault injection |
| `aerotrace/reporting.py` | Executed-check reports and interactive-site data |
| `tests/` | Mechanics, grader, runner, exporter and website verification |
| `scripts/` | Packaging, grader parity, and the numbers written into the website |
| `site/dist/` | Static website: case lab, results of the study and method |
| `artifacts/` | Reproducible development-suite results |
| `docs/` | Method, study protocol, limitations and reviewer guide |

The source ZIP also includes the static site's documentation and public report.
The generated `site/dist/downloads/release.json` manifest records the
archive's SHA-256 digest and size. Repackaging unchanged inputs produces the same
archive bytes. GitHub Actions runs the offline verification on Python 3.11, 3.12
and 3.13 with Node 22 on every push, compares the numbers on the website with the
data and tests its scripts; a second workflow builds this archive and
publishes `site/dist/` to GitHub Pages. Local execution and any outstanding checks
are documented in [Verification](docs/VERIFICATION.md).

When a live campaign has been run, follow [Measured study publication](docs/MODEL_STUDY.md)
to reconcile its preserved responses and grades before adding a public results
artifact. The website keeps these measured trials separate from the offline
controls. Without an imported study, it explicitly reports that no live API
results are included.

## Limitations and research integrity

This is a small, synthetic development benchmark with correlated paired cases.
It is neither a model leaderboard nor a representative sample of aerospace work.
New seeds perturb parameters within known families; they
do not establish unseen-domain generalisation. The prompt explicitly supplies
the model and policy, so this measures following and applying a specification,
not recall of engineering formulas. Free-form rationale is available for human
review but is not automatically validated for semantic correctness.

Read [Sources](docs/SOURCES.md) for the primary literature and documentation
that informed the design. The original code, cases and documentation use the
MIT license. External references retain their own terms.
