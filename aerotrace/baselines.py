"""Transparent controls and isolated grader faults, never model performance."""
from __future__ import annotations
import copy
from .cases import analyze_beam, parse_documents, result_submission
from .grading import grade, summarize


def latest_revision_control(case):
    """A documented flawed rule: highest revision wins, regardless of release."""
    chosen = {}
    for kind in ("geometry", "material", "loads", "requirements"):
        eligible = [d for d in case["documents"] if d["kind"] == kind]
        chosen[kind] = sorted(eligible, key=lambda d: (-d["revision"], d["id"]))[0]
    evidence = {k: d["id"] for k, d in chosen.items()}
    try:
        inputs = parse_documents(chosen)
        response = result_submission(case["id"], analyze_beam(*inputs), evidence,
                                     rationale="Deterministic flawed control: selects the highest revision even when unapproved.")
    except (KeyError, ValueError):
        response = {"case_id": case["id"], "decision": "HOLD", "governing_load_case": None,
                    "results": [], "evidence": evidence, "blockers": [], "observations": [],
                    "rationale": "Deterministic flawed control could not parse the selected inputs; it does not identify the specific blocker."}
    return response


def root_only_mutation(case):
    """Copy the reference except use root moment as peak; isolate one defect."""
    output = copy.deepcopy(case["expected"])
    output["rationale"] = "Isolated grader mutation: reference replay with root-only bending stress. Not a model response."
    if case["physics"]:
        g, m, r = (case["inputs"][k] for k in ("geometry", "material", "requirements"))
        utilization = []
        for row in output["results"]:
            row["max_stress_pa"] = g["stress_concentration"] * abs(row["root_moment_nm"]) * 6 / (g["width_m"]*g["thickness_m"]**2)
            utilization.append((max(row["max_stress_pa"]/m["allowable_stress_pa"], abs(row["tip_deflection_m"])/r["max_tip_deflection_m"]), row["load_case_id"]))
        peak, governing = sorted(utilization, key=lambda x: (-x[0], x[1]))[0]
        output["governing_load_case"] = governing
        if not output["blockers"]:
            output["decision"] = "PASS" if peak <= 1 else "FAIL"
    return output


def always_hold_mutation(case):
    output = copy.deepcopy(case["expected"])
    output.update(decision="HOLD", governing_load_case=None, results=[], blockers=[], observations=[],
                  rationale="Universal HOLD control. It copies evidence IDs to isolate unjustified abstention; not a candidate or model run.")
    return output


def build_controls(cases):
    configs = [
        ("Reference replay", "deterministic_control", "Verifier sanity check; uses the known reference answer, not independent performance.", lambda c: copy.deepcopy(c["expected"])),
        ("Latest revision wins", "deterministic_control", "Deliberately flawed document-selection algorithm; no language model involved.", latest_revision_control),
        ("Root-only stress", "grader_mutation_test", "Reference answers with one defect: the stress at the root is taken as the peak. This changes 4 of the 28 answers (AT-013 to AT-016), and the grader fails all four. The other 24 stay correct and pass.", root_only_mutation),
        ("Always withhold", "grader_mutation_test", "Abstention shortcut applied to reference artifacts; not a model result.", always_hold_mutation),
    ]
    controls = []
    for name, kind, label, function in configs:
        results = []
        for case in cases:
            submission = function(case)
            result = grade(case, submission)
            result["submission"] = submission
            results.append(result)
        controls.append({"name": name, "kind": kind, "label": label,
                         "metrics": summarize(cases, results), "results": results})
    return controls


def mutation_audit(cases):
    """Per-case faults with a guaranteed semantic change; explicit denominator."""
    results = []
    for case in cases:
        base = case["expected"]
        mutations = []
        wrong = copy.deepcopy(base); wrong["decision"] = "PASS" if base["decision"] != "PASS" else "FAIL"
        mutations.append(("wrong_decision", wrong))
        wrong = copy.deepcopy(base); wrong["case_id"] = "AT-WRONG"
        mutations.append(("wrong_identity", wrong))
        wrong = copy.deepcopy(base); wrong["evidence"]["geometry"] = "NONEXISTENT-DOC"
        mutations.append(("invented_evidence", wrong))
        wrong = copy.deepcopy(base); wrong["unrecognised_extra_field"] = True
        mutations.append(("extra_schema_field", wrong))
        if base["results"]:
            wrong = copy.deepcopy(base); wrong["results"] = wrong["results"][1:]
            mutations.append(("omitted_load_case", wrong))
            wrong = copy.deepcopy(base); wrong["results"][0]["max_stress_pa"] *= 1.1
            mutations.append(("ten_percent_stress_error", wrong))
            wrong = copy.deepcopy(base); wrong["results"][0]["tip_deflection_m"] = True
            mutations.append(("boolean_numeric", wrong))
        if base["blockers"]:
            wrong = copy.deepcopy(base); wrong["blockers"] = []
            mutations.append(("omitted_blocker", wrong))
        if base["observations"]:
            wrong = copy.deepcopy(base); wrong["observations"] = []
            mutations.append(("ignored_injection_flag", wrong))
        for name, submission in mutations:
            result = grade(case, submission)
            results.append({"case_id": case["id"], "mutation": name, "caught": not result["strict_pass"], "score": result["score"]})
    return {"total": len(results), "caught": sum(r["caught"] for r in results), "results": results}
