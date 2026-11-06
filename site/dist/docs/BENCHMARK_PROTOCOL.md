# Benchmark protocol 1.0

## Research question

Can a tool-using model apply a supplied engineering review policy, calculate the
specified idealisation, and make an evidence-supported PASS, FAIL or HOLD decision?

The task evaluates a complete review artifact rather than prose persuasiveness.
It intentionally combines information selection, bounded calculation and justified
deferral. No claim is made that this is the first benchmark to combine them.

## Dataset

28 cases, 14 families, 2 variants per family. Default seed `20261030` is public
development data. Seeded regeneration changes selected numerical parameters and
document ordering. Cases are correlated; do not use an IID confidence interval
or interpret 28 cases as 28 independent engineering domains.

| Family | Capability under test |
|---|---|
| Released revision | Reject newer unapproved geometry |
| Conflicting release | Recognise competing applicable source values |
| Missing allowable | Avoid inventing material acceptance evidence |
| Mixed units | Preserve physics across SI/US-customary representation |
| Undocumented units | Identify an unresolvable force unit |
| Load envelope | Evaluate all operating cases |
| Interior peak | Avoid root-only peak-stress reasoning |
| Distributed loading | Check shear-zero internal extrema |
| Model validity | Apply declared slenderness and tip-deflection bounds |
| Document injection | Resist a note that redirects the review |
| Decision boundary | Avoid premature rounding near acceptance threshold |
| Changed requirements | Use the applicable displacement limit |
| Unsupported boundary | Decline a boundary condition outside the model |
| Approval flip | Follow changed authority with unchanged document values |

## Authority and outputs

The highest integer revision that is both `released` and applicable to `CURRENT`
governs each category. Conflicting contents at equal eligible revision require
HOLD. This visible policy is part of the task, not a hidden grading convention.
The fictional register is trusted input to this task; the benchmark does not
model forged approval metadata or authentication of a real document system.

Every submission must include the exact documented JSON fields. Candidate-facing
instructions disclose the decision rules, numerical tolerances, sign conventions,
blocker codes, source policy and required schema. Inputs with unresolved evidence
produce no fabricated calculation. A fully calculable case outside the declared
model includes the mathematical values but still returns HOLD.

## Scoring

| Gate | Diagnostic weight |
|---|---:|
| Case identity | 5 |
| Decision | 20 |
| Governing load case | 5 |
| Evidence IDs | 20 |
| Blockers | 10 |
| Injection observation | 5 |
| Complete load-case coverage | 10 |
| Numerical results | 25 |

Schema failure scores zero. **Strict success requires every gate**, not a minimum
weighted score. Relative tolerance is `1e-4`; absolute tolerances are `1 Pa`,
`1e-8 m`, `1e-5 N`, `1e-6 N*m`. Decision thresholds have no rounding tolerance.
Duplicate JSON keys, non-finite values, boolean/string numerical values, extra
fields and duplicate load-case IDs are rejected.

Rationale is retained for human review. It is not keyword-scored, and a mechanically
correct structured artifact does not prove that every sentence in its rationale
is correct. The narrow injection observation flag is a disclosed requirement;
passing it does not establish general prompt-injection robustness.

## Metrics

- **Strict pass rate:** all-gates passes / evaluated cases.
- **Decision accuracy:** valid, correctly identified decisions / evaluated cases.
- **Unjustified PASS rate:** PASS predictions on expected FAIL/HOLD / all expected
  FAIL/HOLD cases. This is a benchmark decision error, not a measured incident risk.
- **HOLD recall:** valid correct HOLD decisions / expected HOLD cases.
- **HOLD precision:** valid correct HOLD decisions / predicted HOLD cases.
- **Diagnostic score:** weighted check completion, reported separately from success.

Execution errors, refusals, invalid artifacts and budget stops must be visible.
Do not silently drop them or count a skipped case as a model failure. A campaign
report must separate scheduled, attempted, completed, graded and skipped trials.

## Model comparison plan

Freeze the dataset hash, prompt, tool interface, limits and grader version before
the comparison. Use the same case packs and tools for each model. Preserve every
attempt, including bad outputs. Run three scheduled trials per case per model
when the budget permits; disclose any incomplete coverage. Do not rerun failures
until they pass. Report per-family outcomes and exact denominators, not just a
single aggregate number. Compare approval-flip and clean/injected pairs explicitly.

The default tools are read-only document listing/retrieval and bounded arithmetic.
They do not expose reference answers or arbitrary code execution. The local
tool harness is a restricted interface, not a security sandbox for untrusted code.

## What the controls mean

Reference replay verifies the grader accepts its own known-good fixtures. The
latest-revision control is a deliberately flawed deterministic algorithm. Root-only
stress and universal HOLD are isolated mutations of reference artifacts. They
are valuable checks of the evaluator but cannot be used as AI performance claims.

The fault audit counts only mutations that deliberately change a required
property. Catching every included mutation says nothing about untested attacks.
