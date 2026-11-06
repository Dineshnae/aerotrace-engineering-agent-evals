# Optional Harbor export

`aerotrace.harbor.export_harbor(case, output_dir)` exports a standalone task to
`output_dir/aerotrace-at-NNN`. It refuses to overwrite an existing task directory.
Harbor is optional; the main benchmark requires only Python's standard library.

```python
from aerotrace.cases import build_cases
from aerotrace.harbor import export_harbor

task = export_harbor(build_cases()[0], "artifacts/harbor")
print(task)
```

The [task layout](https://docs.harborframework.com/tasks/overview) includes
`instruction.md`, `task.toml`, `environment/`, `solution/` and `tests/`. The
candidate image receives only `/app/evidence/review-pack.json`; it must write
`/app/submission.json`.

The export sets `schema_version = "1.4"` and
`[verifier].environment_mode = "separate"`. Its dedicated `tests/Dockerfile`
contains the reference and an exact copy of the AEROTRACE scorer. The agent's
Dockerfile never copies those files. This follows Harbor's
[separate-verifier image rules](https://docs.harborframework.com/tasks/separate-verifier).

The `artifacts` array belongs **at the top level**, not inside `[verifier]`.
`source = "/app/submission.json"` and `destination = "submission.json"` preserve
the submission on the host and restore it to `/app/submission.json` for grading.
See [artifact transfer](https://docs.harborframework.com/tasks/artifacts).

The verifier starts with reward `0`, reads at most 1 MB of UTF-8 JSON, rejects
nonregular files and never executes submitted content. A complete strict pass
produces `/logs/verifier/reward.txt` containing `1`; missing, malformed or incorrect
submissions produce `0`. Diagnostics are written to `/logs/verifier/grade.json`.
Python's isolated mode prevents candidate working-directory imports or PYTHONPATH
from replacing the scorer. The runtime's own artifact sanitization is a separate
layer; this export does not claim a formal security proof.

`solution/solve.sh` copies a known-good answer fixture. This is an **oracle harness
sanity check**, not a measured AI result or a fresh engineering solution. The
actual mechanics implementation and its independent FE cross-check are in the
main repository. Harbor's [oracle workflow](https://docs.harborframework.com/tasks/solution)
supplies the solution directory only for that workflow.

## Verification status

- Checked locally: generated TOML, candidate/verifier file separation, Unix script
  line endings, path validation, overwrite refusal and standalone verifier runs
  using the actual scorer. Every exported golden answer is exercised; bad, absent,
  oversized and malformed submissions must receive zero.
- **Not executed here:** Docker image builds, Harbor's full task launcher, actual
  sandbox artifact transfer, or an agent trial. Docker and Harbor executables were
  unavailable in this authoring environment. Local tests are not a Harbor
  compatibility certification.
- Both Dockerfiles use `python:3.12-slim`, a mutable tag, **not a pinned digest**.
  Before a reproducibility-sensitive study, build and test the images on the
  target host, pin a verified image digest, record the Harbor version and preserve
  the exported task.

On a machine with a compatible Harbor installation and Docker, inspect the task,
then perform the missing integration check:

```sh
harbor run -p artifacts/harbor/aerotrace-at-001 -a oracle
```

Expect an oracle reward of `1`. Also run a task with no submission and confirm zero.
Until both runs are recorded, this project claims no end-to-end Harbor validation.
The published development references remain public; exported files are not a
hidden benchmark.

Documentation checked on 2026-10-30:
[configuration](https://docs.harborframework.com/tasks/configuration),
[environment](https://docs.harborframework.com/tasks/environment).
