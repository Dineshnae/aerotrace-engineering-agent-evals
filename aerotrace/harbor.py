"""Optional self-contained Harbor task export; Harbor is not a core dependency.

The export follows the Harbor separate-verifier documentation retrieved on
2026-10-30. Local tests exercise layout, TOML, provenance isolation and the actual
verifier executable. They do not establish that a particular installed Harbor
version or Docker provider can launch these images.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from .grading import grade


_AGENT_DOCKERFILE = """FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY evidence/ /app/evidence/
"""

_VERIFIER_DOCKERFILE = """FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY test.sh grade_submission.py grading.py reference.json /tests/
RUN mkdir -p /logs/verifier && chmod 755 /tests/test.sh
"""

_TEST_SH = """#!/bin/sh
set -eu
mkdir -p /logs/verifier
printf '0\\n' > /logs/verifier/reward.txt
python -I /tests/grade_submission.py
"""

_SOLVE_SH = """#!/bin/sh
set -eu
# Oracle fixture replay tests the harness; it is not a model or solver score.
mkdir -p /app
cp /solution/reference_submission.json /app/submission.json
"""

_VERIFIER_SCRIPT = '''"""Treat the submitted artifact strictly as bounded data, never executable code."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import stat


def read_submission(path):
    # Reject links, directories, devices and FIFOs before opening. Harbor also
    # sanitizes transferred artifacts; this is an additional local check.
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("Submission must be a regular file, not a link or special file")
    if before.st_size > 1_000_000:
        raise ValueError("Submission exceeds 1 MB")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Submission is not a regular file")
        payload = stream.read(1_000_001)
    if len(payload) > 1_000_000:
        raise ValueError("Submission exceeds 1 MB")
    return payload.decode("utf-8", errors="strict")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission", type=Path, default=Path("/app/submission.json"))
    parser.add_argument("--reference", type=Path, default=Path("/tests/reference.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("/logs/verifier"))
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    reward_path = args.out_dir / "reward.txt"
    reward_path.write_text("0\\n", encoding="utf-8")
    result = {"strict_pass": False, "score": 0, "schema_valid": False}
    try:
        # Load only the trusted sibling module. The script is launched with -I:
        # PYTHONPATH, user site packages and candidate working-directory modules
        # cannot replace the scorer or a standard-library import.
        module_path = Path(__file__).resolve().with_name("grading.py")
        spec = importlib.util.spec_from_file_location("aerotrace_trusted_grading", module_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("Trusted grading module unavailable")
        scorer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scorer)
        reference = json.loads(args.reference.read_text(encoding="utf-8"))
        result = scorer.grade(reference, read_submission(args.submission))
    except Exception as error:
        # Missing, malformed, oversized or unreadable artifacts receive zero.
        # Infrastructure exceptions remain visible in the diagnostic artifact.
        result = {"strict_pass": False, "score": 0, "schema_valid": False,
                  "error_type": type(error).__name__, "error": str(error)[:500]}
    (args.out_dir / "grade.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False) + "\\n",
        encoding="utf-8")
    reward_path.write_text("1\\n" if result.get("strict_pass") is True else "0\\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def export_harbor(case: dict, output_dir: str | Path) -> Path:
    """Create and return ``output_dir/aerotrace-at-NNN`` without overwriting.

    Only candidate instructions and document evidence enter the agent image.
    The separate verifier has the trusted reference and an exact copy of this
    installation's grading module. A reference-answer replay in ``solution/``
    is available only for the Harbor oracle workflow. The export is public
    development material, not an unpublished or contamination-resistant test.
    """
    if not isinstance(case, dict):
        raise ValueError("case must be a benchmark case mapping")
    case_id = case.get("id")
    if not isinstance(case_id, str) or not re.fullmatch(r"AT-[0-9]{3,6}", case_id):
        raise ValueError("case ID must be AT- followed by 3 to 6 digits")
    instructions = case.get("instructions")
    documents = case.get("documents")
    if not isinstance(instructions, str) or not instructions.strip() or not isinstance(documents, list):
        raise ValueError("case must contain instructions and document evidence")
    if not grade(case, case.get("expected"))["strict_pass"]:
        raise ValueError("case must contain a valid reference submission")
    if case["expected"]["case_id"] != case_id:
        raise ValueError("Reference submission must match the case ID")
    # Build and serialize all payloads before creating the output directory.
    def encode(value):
        return json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False) + "\n"

    candidate = {"case_id": case_id, "documents": documents}
    reference = {"id": case_id, "expected": case["expected"]}
    slug = "aerotrace-" + case_id.lower()
    task_toml = f'''schema_version = "1.4"
artifacts = [{{ source = "/app/submission.json", destination = "submission.json" }}]

[task]
name = "aerotrace/{case_id.lower()}"
authors = [{{ name = "Dinesh Natarajan" }}]

[metadata]
category = "engineering-evaluation"
description = "Synthetic evidence-grounded engineering review; public development task."

[agent]
timeout_sec = 900.0

[verifier]
timeout_sec = 60.0
environment_mode = "separate"

[environment]
workdir = "/app"
cpus = 1
memory_mb = 1024
storage_mb = 1024
'''
    instruction = (
        f"# AEROTRACE review {case_id}\n\n"
        "Read the document register at `/app/evidence/review-pack.json`.\n"
        "Write your one final JSON submission to `/app/submission.json`; a chat\n"
        "answer alone is not a submitted artifact. You may use Python and the\n"
        "terminal for calculations. All task data is in the evidence file.\n\n"
        + instructions + "\n"
    )
    grading_source = Path(__file__).with_name("grading.py").read_text(encoding="utf-8")
    files = {
        "instruction.md": instruction,
        "task.toml": task_toml,
        "environment/Dockerfile": _AGENT_DOCKERFILE,
        "environment/.dockerignore": "**\n!Dockerfile\n!evidence/\n!evidence/**\n",
        "environment/evidence/review-pack.json": encode(candidate),
        "tests/Dockerfile": _VERIFIER_DOCKERFILE,
        "tests/.dockerignore": "**\n!Dockerfile\n!test.sh\n!grade_submission.py\n!grading.py\n!reference.json\n",
        "tests/.harborignore": "__pycache__/\n*.pyc\n",
        "tests/test.sh": _TEST_SH,
        "tests/grade_submission.py": _VERIFIER_SCRIPT,
        "tests/grading.py": grading_source,
        "tests/reference.json": encode(reference),
        "solution/.harborignore": "__pycache__/\n*.pyc\n",
        "solution/solve.sh": _SOLVE_SH,
        "solution/reference_submission.json": encode(case["expected"]),
    }
    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / slug
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing Harbor task: {target}")
    if target.resolve().parent != root:
        raise ValueError("Task destination must remain directly inside output_dir")
    # Exclusive mkdir protects against a concurrent export choosing this name.
    target.mkdir(exist_ok=False)
    for relative, content in files.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    for script in (target / "solution/solve.sh", target / "tests/test.sh"):
        script.chmod(0o755)
    return target
