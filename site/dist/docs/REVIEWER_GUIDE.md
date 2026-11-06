# A five-minute reviewer path

1. **Open the case lab.** Inspect AT-013: root moment cancels while the internal
   bending moment remains nonzero. Compare the reference with the root-only
   control. Look at the actual calculation and failed grading check.
2. **Inspect AT-027 and AT-028.** The geometry documents contain the same values;
   only approval status changes. The applicable document and decision must change.
3. **Inspect AT-003.** Two released geometries conflict at the same revision. A
   confident numerical decision is not justified; the grader requires HOLD.
4. **Run `python -m aerotrace demo`.** Confirm the tests, finite-element cross-check
   and mutation audit succeed on your machine, and inspect their JSON artifacts.
5. **Inspect the measured study.** Read [the findings](LIVE_RESULTS.md) alongside
   `site/dist/data/model-study.json`. Check attempted-trial denominators, grading
   gates and the two retained numerical failures. The public export includes
   artifact hashes; raw prompts and model/tool traces remain private. Offline
   controls are separate from these measured results.

## What each part shows

| Area | Inspectable evidence |
|---|---|
| Domain task design | Synthetic source conflicts, units, model limits and governing cases |
| Evaluation engineering | Strict artifact schema, multidimensional grading and mutation tests |
| Agent tooling | Evidence retrieval, bounded calculator and preserved tool traces |
| Numerical verification | Analytical solver and separately assembled beam stiffness check |
| Research integrity | Controls distinguished from model runs, disclosed scope and provenance |
| Software delivery | Zero-dependency core, tests, CLI, portable export and interactive case lab |
