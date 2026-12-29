# Verification and reproducibility

The release includes machine-readable evidence in `artifacts/`. Its website
uses the same generated `benchmark.json` as the downloadable report.

## Reproduce the offline result

From the extracted project root, with Python 3.11 or later:

```sh
python -m aerotrace demo
python scripts/package-release.py
python -m http.server 8787 --directory site/dist --bind 127.0.0.1
```

`demo` runs the test suite, verifies the separately implemented stiffness solution
against the closed-form calculation, checks deliberately corrupted submissions,
and regenerates the public reports. A failing check produces a nonzero exit code.
Node.js 20 or later enables browser/Python grader parity tests. When Node is
unavailable, those checks are explicitly skipped and excluded from the executed
test count. Test-method counts are not individual case or assertion counts.

| Artifact | Evidence |
|---|---|
| `test-results.json` | Executed/discovered/skipped methods, failures, errors and test log |
| `mechanics-verification.json` | Every checked displacement and support reaction, both values and absolute error |
| `mutation-audit.json` | Every intentional artifact defect and whether the grader caught it |
| `benchmark.json` | Dataset identity, original cases, control artifacts and full grading diagnostics |

The default suite contains 28 cases in 14 families. Read the generated reports
for check totals so a later code change cannot leave a hard-coded test count
masquerading as current evidence. Public references and correlated case pairs
make this a development suite, not a hidden independent test set.

## The website

`scripts/prerender-page.mjs` writes the numbers, tables and still pictures of the
page from the public data, the reports in `artifacts/` and the tests. Two commands
check the page. Both need Node.js 20 or later and no package:

```sh
node scripts/prerender-page.mjs check
node --test tests/page.test.mjs
```

The first fails if the page is not up to date, or if one of its sentences about the
data is no longer true. The second runs the page's own calculation, form and grader
on all 28 cases, the planted errors, the four controls and the 168 answers of the
study. Neither opens a browser.

## Release integrity

`scripts/package-release.py` creates `../aerotrace-source.zip`, copies it into
`site/dist/downloads/`, and writes a SHA-256 manifest beside it. Packaging uses
an explicit source/file-type allowlist, fixed archive timestamps and sorted paths.
It excludes credentials, private model runs, local runtime state and
hosting identity. The archive cannot contain its own download; regenerate it
after extracting the source if you want that link in the local website.

The source archive contains both repository documentation and copies used by the
static site. It needs no installed build tool or online package fetch to run the
core benchmark. Optional editable installation uses the setuptools build backend.

## Checks with separate status

- Provider tests use mock transports. They establish local request/response,
  tracing and budget behavior; they do not establish live API compatibility or
  measured model capability. A live study must preserve its manifest and traces.
- GitHub Actions runs the whole offline verification on Python 3.11, 3.12 and
  3.13 with every push, and the two checks of the website with Node 22.
- Docker builds and end-to-end Harbor execution were not available in the
  authoring environment. See [Harbor verification](HARBOR.md).
- Numerical agreement verifies this declared mathematical implementation. It is
  not physical validation of a real component.
