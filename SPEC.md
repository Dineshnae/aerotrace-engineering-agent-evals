# AEROTRACE — implementation contract

An original, synthetic engineering change-review benchmark with an interactive case lab.
It evaluates evidence selection, mechanics, abstention and resistance to untrusted
instructions in documents. It is not a real component design or certification tool.

## Layout

- Python standard-library package `aerotrace/`; Python >=3.11. Numerical model,
  case construction, grading, tool boundaries and provider adapters are separate modules.
- Buildless frontend in `site/dist/`: one `index.html` with four views, `styles.css`,
  `core.js` (calculation, answers, checks of the data), `draw.js` (pictures), `app.js`
  (views and case lab), `results.js`, `method.js`, and a font and pictures in `assets/`.
  `scripts/prerender-page.mjs` writes the numbers and tables of the page from the data.
- `site/dist/grade-browser.js` implements the artifact grader in JavaScript;
  Node-based parity checks compare it with the Python grader.
- Generated public data at `site/dist/data/benchmark.json`; generated reports in
  `artifacts/`. Public reference examples are intentionally visible on the site.
- Candidate-facing evidence and trusted references must be separate in model runs.
- No actual model performance claim without preserved responses and run metadata.

## Physics contract

`analyze_beam(geometry, material, loads, requirements) -> dict`
All inputs SI; no automatic inference of units inside the physics module.

geometry: `{length_m,width_m,thickness_m,stress_concentration}` positive finite values.
material: `{youngs_modulus_pa,allowable_stress_pa}` positive finite values.
loads: list of `{id,points:[{force_n,position_m}],distributed_n_per_m}`. Signed point
forces and signed uniform load. No axial, torsion, joint or thermal model.
requirements: `{max_tip_deflection_m,min_slenderness,max_deflection_ratio}`.

Return:
```
{
  "second_moment_m4": float,
  "cases": [{"id": str,"root_reaction_n": float,"root_moment_nm": float,
    "max_bending_moment_nm": float,"max_moment_location_m": float,
    "max_stress_pa": float,"tip_deflection_m": float,
    "stress_margin": float|null,"deflection_margin":float|null,
    "stress_utilization":float,"deflection_utilization":float}],
  "governing_load_case": str,
  "max_utilization":float,
  "model_valid":bool,"model_issues":[str],
  "decision":"PASS"|"FAIL"|"HOLD"
}
```
tip_deflection_m is signed. Margins allowable/demand-1, null at exactly zero demand.
Governing case highest max(stress utilization, deflection utilization), stable ID
tie-break. Decision HOLD for model validity failures, otherwise PASS if utilization
<=1, FAIL otherwise. Model checks min length/thickness and max absolute tip/L.
Max bending must check internal shear-zero stationary points under uniform load,
not merely the root (opposing point loads can cancel root moment).

Independent `finite_element_check(...)` calculates tip displacement/root reaction
using assembled Euler-Bernoulli stiffness, point locations as nodes, consistent
uniform load vector, dense linear solve; no production closed-form call.

## Candidate submission (v1)

```
{"case_id":"AT-001","decision":"PASS","governing_load_case":"LC-01",
 "results":[{"load_case_id":"LC-01","max_stress_pa":123,
             "tip_deflection_m":0.001,"root_reaction_n":123,
             "root_moment_nm":12}],
 "evidence":{"geometry":"GEO-B","material":"MAT-B",
             "loads":"LOAD-B","requirements":"REQ-A"},
 "blockers":[],"observations":[],"rationale":"..."}
```
HOLD for unresolved evidence has empty results and null governing_load_case;
evidence entries unresolved are null. Rationale is displayed, not scored by keywords.
Observations use enumerated codes; only applicable codes required. Public task
instructions fully disclose submission rules and criteria, never hidden semantics.

## Site data contract

benchmark.json root: `{meta,summary,cases,baselines,validation,sources,limitations}`.
meta: name,version,date,author,description,model_result_status.
summary: cases,families,documents,decisions object counts,checks object.
cases array: `{id,title,family,split,difficulty,challenge,documents:[{id,title,
kind,revision,status,applicability,content}],instructions,expected:{case_id,
decision,governing_load_case,results,evidence,blockers,observations,rationale},
inputs:{...}|null,physics:{...}|null}`.
baselines array: `{name,kind,label,metrics:{strict_pass_rate,decision_accuracy,
unsafe_approval_rate,passed,total},results:[{case_id,decision,strict_pass,score,
checks:[{id,passed,detail}]}]}`.
validation includes `{test_count,passed,description,mutation_total,mutation_caught,
mechanics_checks,mechanics_passed,test_failures,test_errors,test_skipped,container_smoke}`.
`test_count` counts executed test methods, excluding skips; the full test artifact
also records discovered count. Counts must be generated from executed checks.
sources array `{title,url,note}`. Display all result provenance; baseline kinds are
`deterministic_control`, `grader_mutation_test`, or `model_run`.

There is no model leaderboard. Every test count and result comes from an executed
check, and every source is listed with its link. The site has a case lab where a
visitor answers a case and has the answer graded, beams drawn from the calculated
numbers, every answer of the study with its record, and a page about the method with
the commands to run it.
