# Publishing a measured model study

Run a pilot and then the comparison as described in
[Running models](RUNNING_MODELS.md). Preserve the entire campaign directory,
including every attempted trial and its `runs/` artifacts. Keep the shared
spending ledger private and unchanged across campaigns.

The offline `benchmark.json` report contains deterministic controls and verification
results. Live measurements live in the separate optional `model-study.json` export;
the presence of controls does not imply that a live study has been run. A site
with both artifacts presents the measured study separately from those controls.

After the study stops, create a public summary without making any API calls:

```text
python -m aerotrace.study_reporting --campaign private-runs/full-study/campaign.json --out site/dist/data/model-study.json
```

The importer accepts current live Claude and OpenAI campaign formats. The
provider is recorded in the public metadata and settings; older campaigns that
omit it are interpreted as Claude. OpenAI exports also preserve medium reasoning
effort, default service tier and `store: false`. The importer rejects injected/mock
campaigns, inconsistent schedules, changed evidence, changed prompt/tool contracts,
missing completed results, reused run artifacts, altered cost totals and grades
that do not match a fresh evaluation. A trial with a pre-call setup failure or an
interruption remains in the attempted count even when it has no linked run.
Unlinked run files are explicitly counted and prevent a complete-cost claim.

`candidate.json` must reproduce the generated candidate evidence exactly. Every
recorded submission must agree with the provider's final response, `submission.json`,
`grade.json` and campaign record. The importer hashes the original artifacts and
recomputes every grade. These checks establish consistency of the local files;
unsigned JSON is not independent proof that a provider issued a response.

## Public fields and privacy

The output uses `aerotrace-model-study/v1`. It contains:

- `meta`: study timestamps and status, manifest hash, selected-case dataset hash,
  full public-suite hash, and interpretation limits.
- `settings`: provider, exact requested models, cases, repeats, seed, concurrent
  worker count and admission policy, turn/output limits,
  runner/API versions and the prompt/tool hash.
- `models` and `summary`: explicit scheduled, attempted, graded, failed and
  unattempted counts; pass and false-PASS rates; known cost; elapsed time; and
  execution-status counts.
- `trials`: each scheduled attempt's identity, evidence hash, exact returned model
  IDs, execution status, decisions, individual grading gates, known cost, token
  usage and trace hashes.

The export does not copy provider response IDs, prompts, private filesystem paths,
API keys, raw responses, submission rationale or arbitrary exception text.
Raw traces remain local for inspection. Hashes identify artifacts for a reviewer
who is separately given the private originals; they do not make those files
downloadable or prove their contents were independently recorded.

`meta.public_dataset_hash` hashes all generated public cases and must match the
site's `benchmark.json` dataset hash. `meta.dataset_hash` hashes only the study's
selected cases, so a four-case pilot can be displayed beside the complete case
register without claiming to cover all 28 cases. A seed or case-generator change
requires fresh matching reports.

## Denominators and incomplete studies

The primary strict-pass rate divides strict passes by **every attempted trial**,
including invalid output, refusals, limits and execution failures. The separate
graded-only rate must always be shown with its smaller denominator. Scheduled
trials that never started are reported as unattempted; they are not silently
counted as either successes or model mistakes.

Concurrent campaigns retain case-major, model-interleaved admission order even
when run completion order differs. Every admitted attempt is recorded before its
worker starts. A systemic failure stops new admissions while already admitted
trials finish; those outcomes stay in the denominator. The exported worker count
and policy make this behavior explicit. Earlier single-worker manifests remain
compatible and export a worker count of one.

False PASS divides predicted PASS outcomes by attempted trials with a reference
FAIL or HOLD. Missing outputs do not create false approvals, so inspect the
execution-failure and graded counts beside that rate. Decision accuracy requires
a schema-valid submission with the correct case identity.

`known_cost_usd` sums settled turn costs at reviewed provider prices. OpenAI cached
and reasoning token counts are subsets of input and output respectively; they
are not added again to the total token count. If any reservation is
unresolved, a trial is missing its run, or unlinked runs remain, the report marks
cost incomplete. The amount is then a lower bound, not a final study bill. It
does not include taxes or unrelated account use. Latency measures complete runner
elapsed time, including token counting, API responses and local tool work.

These small, correlated public development cases support focused engineering
failure analysis. They do not establish a general model ranking. Preserve pilot
failures when changing limits or protocol, use a new campaign for the
changed experiment, and explain the change rather than merging selected successes.

## Reproduce importer checks

```text
python -m unittest tests.test_study_reporting -v
```

All importer tests use temporary offline fixtures with network access blocked.
Their model-shaped artifacts exercise validation and are never live results.
