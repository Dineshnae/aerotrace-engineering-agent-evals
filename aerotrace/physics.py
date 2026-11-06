"""Auditable, deliberately bounded Euler--Bernoulli cantilever mechanics.

This module models a homogeneous, linearly elastic, constant rectangular section,
a perfectly fixed root and transverse loading in one bending plane. Point forces
may occur anywhere along the span; a distributed load is uniform over the span.
The specified stress concentration multiplies nominal bending stress only. It does
not change compliance. The material allowable and deflection limit are inputs,
not material-database or certification claims.

Positive forces produce positive transverse displacement. Root reactions are
the *support actions*: minus the applied resultant and minus the applied moment.
The maximum bending moment and stress are nonnegative magnitudes. Tip displacement
retains its sign. The thickness is measured in the bending direction.

The closed-form solver and assembled finite-element check share input validation,
but not displacement, reaction, matrix assembly or solution calculations. This
is an implementation cross-check of the stated mathematical model, not independent
validation of its suitability for an aircraft component. Joint compliance, axial
load, torsion, shear deformation, dynamics, fatigue, buckling, plasticity and local
three-dimensional stress fields are outside its scope.
"""

from __future__ import annotations

from collections.abc import Mapping
from math import fsum, isfinite


def _number(value: object, label: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number, not a boolean or string")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite representable number") from exc
    if not isfinite(result) or (positive and result <= 0):
        raise ValueError(f"{label} must be finite{' and positive' if positive else ''}")
    return result


def _field(container: Mapping, key: str, label: str, *, positive: bool = False) -> float:
    if key not in container:
        raise ValueError(f"Missing {label}.{key}")
    return _number(container[key], f"{label}.{key}", positive=positive)


def _validate(geometry: Mapping, material: Mapping, loads: list, requirements: Mapping):
    for label, value in (("geometry", geometry), ("material", material), ("requirements", requirements)):
        if not isinstance(value, Mapping):
            raise ValueError(f"{label} must be a mapping")
    geo = {key: _field(geometry, key, "geometry", positive=True) for key in (
        "length_m", "width_m", "thickness_m", "stress_concentration")}
    mat = {key: _field(material, key, "material", positive=True) for key in (
        "youngs_modulus_pa", "allowable_stress_pa")}
    req = {key: _field(requirements, key, "requirements", positive=True) for key in (
        "max_tip_deflection_m", "min_slenderness", "max_deflection_ratio")}
    if not isinstance(loads, list) or not loads:
        raise ValueError("loads must be a nonempty list")
    normalized = []
    used_ids = set()
    for index, load in enumerate(loads):
        label = f"loads[{index}]"
        if not isinstance(load, Mapping):
            raise ValueError(f"{label} must be a mapping")
        case_id = load.get("id")
        if not isinstance(case_id, str) or not case_id.strip() or case_id in used_ids:
            raise ValueError(f"{label}.id must be a nonempty unique string")
        used_ids.add(case_id)
        points = load.get("points")
        if not isinstance(points, list):
            raise ValueError(f"{label}.points must be a list")
        normalized_points = []
        for point_index, point in enumerate(points):
            point_label = f"{label}.points[{point_index}]"
            if not isinstance(point, Mapping):
                raise ValueError(f"{point_label} must be a mapping")
            force = _field(point, "force_n", point_label)
            position = _field(point, "position_m", point_label)
            if not 0 <= position <= geo["length_m"]:
                raise ValueError(f"{point_label}.position_m must lie on the beam")
            normalized_points.append({"force_n": force, "position_m": position})
        normalized.append({"id": case_id, "points": normalized_points,
                           "distributed_n_per_m": _field(load, "distributed_n_per_m", label)})
    try:
        second_moment = geo["width_m"] * geo["thickness_m"] ** 3 / 12.0
        stiffness = mat["youngs_modulus_pa"] * second_moment
    except OverflowError as exc:
        raise ValueError("Geometry exceeds representable model range") from exc
    if not isfinite(second_moment) or second_moment <= 0 or not isfinite(stiffness) or stiffness <= 0:
        raise ValueError("Geometry or stiffness exceeds representable model range")
    return geo, mat, normalized, req, second_moment, stiffness


def _moment_extrema(length: float, points: list, uniform_load: float) -> tuple[float, float]:
    """Return global |M| maximum and its earliest x, including interior extrema.

    Within an interval between point loads, M(x) is quadratic and M'(x) is
    linear. Evaluating boundaries plus its single possible stationary point is
    therefore sufficient; no mesh or sampled search is used by the oracle.
    """
    boundaries = sorted({0.0, length, *(p["position_m"] for p in points)})
    candidates = list(boundaries)
    if uniform_load != 0:
        for left, right in zip(boundaries, boundaries[1:]):
            midpoint = (left + right) / 2.0
            downstream_force = fsum(p["force_n"] for p in points if p["position_m"] > midpoint)
            stationary = length + downstream_force / uniform_load
            if left < stationary < right:
                candidates.append(stationary)
    values = []
    for position in sorted(candidates):
        moment = fsum(p["force_n"] * (p["position_m"] - position)
                      for p in points if p["position_m"] >= position)
        moment += uniform_load * (length - position) ** 2 / 2.0
        values.append((abs(moment), position))
    return min(values, key=lambda pair: (-pair[0], pair[1]))


def analyze_beam(geometry: Mapping, material: Mapping, loads: list, requirements: Mapping) -> dict:
    """Solve the contract's SI beam screening model, rejecting malformed inputs.

    A model-validity failure produces HOLD even if nominal margins are positive.
    The slenderness threshold and tip-displacement/span threshold are declared
    benchmark assumptions. The latter checks tip displacement only and is not a
    universal guarantee of small internal displacement under opposing loads.
    A zero demand has null (unbounded) margin, not NaN or Infinity.
    """
    geo, mat, normalized, req, second_moment, stiffness = _validate(geometry, material, loads, requirements)
    length = geo["length_m"]
    cases = []
    try:
        for load in normalized:
            points, uniform_load = load["points"], load["distributed_n_per_m"]
            resultant = fsum(p["force_n"] for p in points) + uniform_load * length
            applied_moment = fsum(p["force_n"] * p["position_m"] for p in points)
            applied_moment += uniform_load * length ** 2 / 2.0
            moment, location = _moment_extrema(length, points, uniform_load)
            stress = geo["stress_concentration"] * moment * geo["thickness_m"] / (2.0 * second_moment)
            displacement = fsum(p["force_n"] * p["position_m"] ** 2 *
                                (3.0 * length - p["position_m"]) / (6.0 * stiffness)
                                for p in points)
            displacement += uniform_load * length ** 4 / (8.0 * stiffness)
            stress_utilization = stress / mat["allowable_stress_pa"]
            deflection_utilization = abs(displacement) / req["max_tip_deflection_m"]
            result = {
                "id": load["id"],
                "root_reaction_n": -resultant,
                "root_moment_nm": -applied_moment,
                "max_bending_moment_nm": moment,
                "max_moment_location_m": location,
                "max_stress_pa": stress,
                "tip_deflection_m": displacement,
                "stress_margin": None if stress == 0 else mat["allowable_stress_pa"] / stress - 1.0,
                "deflection_margin": None if displacement == 0 else req["max_tip_deflection_m"] / abs(displacement) - 1.0,
                "stress_utilization": stress_utilization,
                "deflection_utilization": deflection_utilization,
            }
            if any(not isfinite(value) for value in result.values() if isinstance(value, float)):
                raise ValueError("Load response exceeds representable model range")
            cases.append(result)
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError("Load response exceeds representable model range") from exc
    governing = min(cases, key=lambda case: (-max(case["stress_utilization"], case["deflection_utilization"]), case["id"]))
    maximum = max(governing["stress_utilization"], governing["deflection_utilization"])
    issues = []
    if length / geo["thickness_m"] < req["min_slenderness"]:
        issues.append("slenderness_limit")
    if any(abs(case["tip_deflection_m"]) / length > req["max_deflection_ratio"] for case in cases):
        issues.append("large_deflection_limit")
    return {"second_moment_m4": second_moment, "cases": cases,
            "governing_load_case": governing["id"], "max_utilization": maximum,
            "model_valid": not issues, "model_issues": issues,
            "decision": "HOLD" if issues else ("PASS" if maximum <= 1.0 else "FAIL")}


def _solve_dense(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Scaled-partial-pivot Gaussian elimination; inputs are copied, not changed."""
    size = len(rhs)
    augmented = [list(row) + [value] for row, value in zip(matrix, rhs)]
    scales = [max(abs(value) for value in row) for row in matrix]
    if any(scale == 0 or not isfinite(scale) for scale in scales):
        raise ValueError("Singular or nonfinite finite-element system")
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]) / scales[row])
        if abs(augmented[pivot][column]) <= 1e-14 * scales[pivot]:
            raise ValueError("Ill-conditioned finite-element system; reduce subdivisions or merge near-coincident loads")
        if pivot != column:
            augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
            scales[column], scales[pivot] = scales[pivot], scales[column]
        for row in range(column + 1, size):
            factor = augmented[row][column] / augmented[column][column]
            augmented[row][column] = 0.0
            for entry in range(column + 1, size + 1):
                augmented[row][entry] -= factor * augmented[column][entry]
    solution = [0.0] * size
    for row in range(size - 1, -1, -1):
        remainder = fsum(augmented[row][column] * solution[column] for column in range(row + 1, size))
        solution[row] = (augmented[row][size] - remainder) / augmented[row][row]
    if any(not isfinite(value) for value in solution):
        raise ValueError("Nonfinite finite-element solution")
    return solution


def finite_element_check(geometry: Mapping, material: Mapping, loads: list, requirements: Mapping,
                         *, subdivisions: int = 8) -> dict:
    """Cross-check signed tip displacement and support actions with assembled FE.

    Cubic Hermite, two-node beam elements; each node has displacement and rotation.
    Point-load locations are inserted exactly as nodes. Uniform loading uses the
    consistent element vector [q*l/2, q*l**2/12, q*l/2, -q*l**2/12]. The first two
    degrees of freedom are fixed. Reactions are recovered as K*u-f, not from an
    equilibrium formula. Rotational degrees of freedom are scaled by span length
    for a better-conditioned mixed-unit system.

    Return {"method", "subdivisions", "cases": [{"id", "tip_deflection_m",
    "root_reaction_n", "root_moment_nm", "nodes", "relative_residual"}]}.
    FE does not check local peak stress or supply engineering acceptance criteria.
    """
    geo, mat, normalized, _req, _second_moment, stiffness = _validate(geometry, material, loads, requirements)
    if isinstance(subdivisions, bool) or not isinstance(subdivisions, int) or not 1 <= subdivisions <= 64:
        raise ValueError("subdivisions must be an integer from 1 to 64")
    length = geo["length_m"]
    output = []
    for load in normalized:
        # Multiply after forming the fraction so the end node is exactly length,
        # avoiding a spurious near-coincident node from intermediate rounding.
        nodes = sorted({length * (index / subdivisions) for index in range(subdivisions + 1)} |
                       {point["position_m"] for point in load["points"]})
        if len(nodes) > 129:
            raise ValueError("Finite-element check is limited to 129 nodes")
        if any(right - left <= 1e-10 * length for left, right in zip(nodes, nodes[1:])):
            raise ValueError("Near-coincident finite-element nodes; choose different subdivisions")
        dofs = 2 * len(nodes)
        matrix = [[0.0] * dofs for _ in range(dofs)]
        force = [0.0] * dofs
        for element, (left, right) in enumerate(zip(nodes, nodes[1:])):
            span = right - left
            factor = stiffness / span ** 3
            local = (
                (12.0, 6.0 * span, -12.0, 6.0 * span),
                (6.0 * span, 4.0 * span ** 2, -6.0 * span, 2.0 * span ** 2),
                (-12.0, -6.0 * span, 12.0, -6.0 * span),
                (6.0 * span, 2.0 * span ** 2, -6.0 * span, 4.0 * span ** 2),
            )
            indices = [2 * element, 2 * element + 1, 2 * element + 2, 2 * element + 3]
            for i, global_i in enumerate(indices):
                for j, global_j in enumerate(indices):
                    matrix[global_i][global_j] += factor * local[i][j]
            q = load["distributed_n_per_m"]
            local_force = (q * span / 2.0, q * span ** 2 / 12.0,
                           q * span / 2.0, -q * span ** 2 / 12.0)
            for global_i, value in zip(indices, local_force):
                force[global_i] += value
        node_indices = {position: index for index, position in enumerate(nodes)}
        for point in load["points"]:
            force[2 * node_indices[point["position_m"]]] += point["force_n"]
        # u = T*z; rotations scale as displacement/span. Solve T^T*K*T*z=T^T*f.
        scaling = [1.0 if index % 2 == 0 else 1.0 / length for index in range(dofs)]
        reduced = [[matrix[i][j] * scaling[i] * scaling[j] for j in range(2, dofs)]
                   for i in range(2, dofs)]
        reduced_force = [force[i] * scaling[i] for i in range(2, dofs)]
        reduced_solution = _solve_dense(reduced, reduced_force)
        displacement = [0.0, 0.0] + [value * scaling[index]
                                         for index, value in enumerate(reduced_solution, start=2)]
        residual = [fsum(matrix[i][j] * displacement[j] for j in range(dofs)) - force[i]
                    for i in range(dofs)]
        scaled_residual = max((abs(residual[i] * scaling[i]) for i in range(2, dofs)), default=0.0)
        # Backward-error normalization, meaningful even for a zero applied load.
        response_scale = max((fsum(abs(matrix[i][j] * displacement[j] * scaling[i]) for j in range(dofs))
                              + abs(force[i] * scaling[i]) for i in range(2, dofs)), default=0.0)
        relative_residual = scaled_residual / response_scale if response_scale else 0.0
        values = {"id": load["id"], "tip_deflection_m": displacement[-2],
                  "root_reaction_n": residual[0], "root_moment_nm": residual[1],
                  "nodes": len(nodes), "relative_residual": relative_residual}
        if any(not isfinite(value) for value in values.values() if isinstance(value, float)):
            raise ValueError("Finite-element response exceeds representable range")
        output.append(values)
    return {"method": "assembled_cubic_hermite_euler_bernoulli", "subdivisions": subdivisions, "cases": output}
