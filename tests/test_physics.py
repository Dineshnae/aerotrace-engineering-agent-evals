"""Independent identities, hand calculations, FE cross-checks and invalid inputs."""

from copy import deepcopy
import json
import math
import random
import unittest

from aerotrace.physics import analyze_beam, finite_element_check


class BeamPhysicsTests(unittest.TestCase):
    def setUp(self):
        self.geometry = {"length_m": 1.0, "width_m": 0.03, "thickness_m": 0.02,
                         "stress_concentration": 1.0}
        self.material = {"youngs_modulus_pa": 200e9, "allowable_stress_pa": 250e6}
        self.requirements = {"max_tip_deflection_m": 0.02, "min_slenderness": 10.0,
                             "max_deflection_ratio": 0.05}
        self.loads = [{"id": "LC-01", "points": [{"force_n": 100.0, "position_m": 1.0}],
                       "distributed_n_per_m": 0.0}]

    def solve(self):
        return analyze_beam(self.geometry, self.material, self.loads, self.requirements)

    def assertRelative(self, actual, expected, rtol=2e-8, atol=1e-10):
        self.assertLessEqual(abs(actual - expected), atol + rtol * abs(expected), (actual, expected))

    def assertFEAgreement(self, subdivisions=8):
        analytic = self.solve()
        numerical = finite_element_check(self.geometry, self.material, self.loads, self.requirements,
                                          subdivisions=subdivisions)
        for reference, check in zip(analytic["cases"], numerical["cases"]):
            self.assertEqual(reference["id"], check["id"])
            for field in ("tip_deflection_m", "root_reaction_n", "root_moment_nm"):
                self.assertRelative(check[field], reference[field])
            self.assertLess(check["relative_residual"], 1e-12)

    def test_hand_calculated_tip_force(self):
        result = self.solve()
        case = result["cases"][0]
        # I=2e-8 m^4; EI=4000 Nm^2; M=100 Nm; sigma=50 MPa; d=1/120 m.
        self.assertRelative(result["second_moment_m4"], 2e-8)
        self.assertRelative(case["max_stress_pa"], 50e6)
        self.assertRelative(case["tip_deflection_m"], 1 / 120)
        self.assertRelative(case["root_reaction_n"], -100)
        self.assertRelative(case["root_moment_nm"], -100)
        self.assertRelative(case["stress_margin"], 4.0)
        self.assertRelative(case["deflection_margin"], 1.4)
        self.assertEqual(result["decision"], "PASS")

    def test_hand_calculated_uniform_load(self):
        self.loads[0].update(points=[], distributed_n_per_m=100.0)
        case = self.solve()["cases"][0]
        self.assertRelative(case["tip_deflection_m"], 0.003125)
        self.assertRelative(case["max_stress_pa"], 25e6)
        self.assertRelative(case["root_moment_nm"], -50.0)
        self.assertRelative(case["root_reaction_n"], -100.0)
        self.assertFEAgreement()

    def test_interior_point_load_deflects_unloaded_tail(self):
        self.loads[0]["points"][0]["position_m"] = 0.5
        self.assertRelative(self.solve()["cases"][0]["tip_deflection_m"], 100 * 0.25 * 2.5 / 24000)
        self.assertFEAgreement()

    def test_root_moment_cancellation_does_not_hide_interior_stress(self):
        self.loads[0]["points"] = [{"force_n": 100.0, "position_m": 1.0},
                                    {"force_n": -200.0, "position_m": 0.5}]
        case = self.solve()["cases"][0]
        self.assertRelative(case["root_moment_nm"], 0.0)
        self.assertRelative(case["max_bending_moment_nm"], 50.0)
        self.assertRelative(case["max_moment_location_m"], 0.5)
        self.assertRelative(case["max_stress_pa"], 25e6)
        self.assertFEAgreement()

    def test_uniform_load_stationary_point_is_global_maximum(self):
        self.loads[0]["points"][0]["force_n"] = -100.0
        self.loads[0]["distributed_n_per_m"] = 200.0
        # M(x)=-100(1-x)+100(1-x)^2; endpoints zero, M(0.5)=-25 Nm.
        case = self.solve()["cases"][0]
        self.assertRelative(case["max_bending_moment_nm"], 25.0)
        self.assertRelative(case["max_moment_location_m"], 0.5)
        self.assertRelative(case["max_stress_pa"], 12.5e6)
        self.assertFEAgreement()

    def test_signed_loading_reverses_displacement_and_reactions(self):
        positive = self.solve()["cases"][0]
        self.loads[0]["points"][0]["force_n"] *= -1
        negative = self.solve()["cases"][0]
        for field in ("tip_deflection_m", "root_reaction_n", "root_moment_nm"):
            self.assertRelative(negative[field], -positive[field])
        self.assertRelative(negative["max_stress_pa"], positive["max_stress_pa"])
        self.assertFEAgreement()

    def test_point_force_at_fixed_root_only_changes_support_force(self):
        self.loads[0]["points"][0]["position_m"] = 0.0
        case = self.solve()["cases"][0]
        self.assertEqual(case["max_stress_pa"], 0.0)
        self.assertEqual(case["tip_deflection_m"], 0.0)
        self.assertEqual(case["root_reaction_n"], -100.0)
        self.assertFEAgreement()

    def test_duplicate_location_loads_superpose(self):
        reference = self.solve()
        self.loads[0]["points"] = [{"force_n": 40.0, "position_m": 1.0},
                                    {"force_n": 60.0, "position_m": 1.0}]
        self.assertEqual(self.solve(), reference)
        self.assertFEAgreement()

    def test_zero_demand_has_null_margins_and_strict_json(self):
        self.loads[0]["points"] = []
        result = self.solve()
        self.assertIsNone(result["cases"][0]["stress_margin"])
        self.assertIsNone(result["cases"][0]["deflection_margin"])
        self.assertEqual(result["max_utilization"], 0.0)
        json.dumps(result, allow_nan=False)
        self.assertFEAgreement()

    def test_linear_scaling_and_superposition(self):
        reference = self.solve()["cases"][0]
        self.loads[0]["points"][0]["force_n"] *= 2
        doubled = self.solve()["cases"][0]
        for field in ("tip_deflection_m", "max_stress_pa", "root_reaction_n", "root_moment_nm"):
            self.assertRelative(doubled[field], 2 * reference[field])

    def test_stiffness_and_thickness_scaling(self):
        base = self.solve()["cases"][0]
        self.material["youngs_modulus_pa"] *= 2
        young = self.solve()["cases"][0]
        self.assertRelative(young["tip_deflection_m"], base["tip_deflection_m"] / 2)
        self.assertRelative(young["max_stress_pa"], base["max_stress_pa"])
        self.material["youngs_modulus_pa"] /= 2
        self.geometry["thickness_m"] *= 2
        thick = self.solve()["cases"][0]
        self.assertRelative(thick["tip_deflection_m"], base["tip_deflection_m"] / 8)
        self.assertRelative(thick["max_stress_pa"], base["max_stress_pa"] / 4)

    def test_stress_concentration_does_not_change_compliance(self):
        base = self.solve()["cases"][0]
        self.geometry["stress_concentration"] = 2.1
        notch = self.solve()["cases"][0]
        self.assertRelative(notch["max_stress_pa"], 2.1 * base["max_stress_pa"])
        self.assertEqual(notch["tip_deflection_m"], base["tip_deflection_m"])

    def test_pass_fail_threshold_is_explicit(self):
        stress = self.solve()["cases"][0]["max_stress_pa"]
        self.material["allowable_stress_pa"] = stress
        self.assertEqual(self.solve()["decision"], "PASS")
        self.material["allowable_stress_pa"] = stress * (1 - 1e-8)
        self.assertEqual(self.solve()["decision"], "FAIL")

    def test_deflection_limit_can_govern(self):
        self.requirements["max_tip_deflection_m"] = 0.005
        result = self.solve()
        self.assertEqual(result["decision"], "FAIL")
        self.assertRelative(result["max_utilization"], (1 / 120) / 0.005)

    def test_thick_beam_is_model_hold(self):
        self.geometry["thickness_m"] = 0.2
        result = self.solve()
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["model_issues"], ["slenderness_limit"])

    def test_large_deflection_is_model_hold_even_with_high_allowable(self):
        self.loads[0]["points"][0]["force_n"] = 1000
        self.material["allowable_stress_pa"] = 1e12
        self.requirements["max_tip_deflection_m"] = 1.0
        result = self.solve()
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["model_issues"], ["large_deflection_limit"])

    def test_governing_load_case_and_id_tie_break(self):
        self.loads[0]["id"] = "LC-B"
        copied = deepcopy(self.loads[0])
        copied["id"] = "LC-A"
        self.loads.append(copied)
        self.assertEqual(self.solve()["governing_load_case"], "LC-A")
        self.loads.reverse()
        self.assertEqual(self.solve()["governing_load_case"], "LC-A")
        self.loads[1]["points"][0]["force_n"] *= 1.01
        self.assertEqual(self.solve()["governing_load_case"], "LC-B")

    def test_load_order_does_not_change_response(self):
        self.loads[0]["points"] = [{"force_n": 70.0, "position_m": 0.83},
                                    {"force_n": -25.0, "position_m": 0.41},
                                    {"force_n": 31.0, "position_m": 0.26}]
        reference = self.solve()
        self.loads[0]["points"].reverse()
        self.assertEqual(self.solve(), reference)

    def test_finite_elements_tip_load_mesh_refinement(self):
        for subdivisions in (1, 2, 4, 8, 16):
            with self.subTest(subdivisions=subdivisions):
                self.assertFEAgreement(subdivisions)

    def test_finite_elements_uniform_load_mesh_refinement(self):
        self.loads[0].update(points=[], distributed_n_per_m=123.0)
        for subdivisions in (1, 2, 4, 8, 16):
            with self.subTest(subdivisions=subdivisions):
                self.assertFEAgreement(subdivisions)

    def test_seeded_mixed_load_fe_crosscheck(self):
        rng = random.Random(7319)
        # Non-grid positions avoid near-coincident-node conditioning artifacts.
        for trial in range(24):
            self.geometry["length_m"] = rng.uniform(0.12, 1.2)
            self.geometry["width_m"] = rng.uniform(0.02, 0.06)
            self.geometry["thickness_m"] = rng.uniform(0.008, 0.02)
            self.material["youngs_modulus_pa"] = rng.uniform(60e9, 210e9)
            length = self.geometry["length_m"]
            self.loads[0]["points"] = [{"force_n": rng.uniform(-100, 100), "position_m": ratio * length}
                                        for ratio in (0.193, 0.437, 0.791, 1.0)]
            self.loads[0]["distributed_n_per_m"] = rng.uniform(-80, 80)
            with self.subTest(trial=trial):
                self.assertFEAgreement(subdivisions=5)

    def test_peak_moment_envelopes_dense_sample(self):
        rng = random.Random(881)
        for trial in range(20):
            points = [{"force_n": rng.uniform(-200, 200), "position_m": rng.random()}
                      for _ in range(5)]
            uniform = rng.uniform(-200, 200)
            self.loads[0].update(points=points, distributed_n_per_m=uniform)
            result = self.solve()["cases"][0]
            samples = [abs(sum(p["force_n"] * max(p["position_m"] - x, 0.0) for p in points)
                           + uniform * (1 - x) ** 2 / 2) for x in (index / 1000 for index in range(1001))]
            self.assertGreaterEqual(result["max_bending_moment_nm"] + 1e-10, max(samples))

    def test_nonfinite_and_boolean_inputs_rejected(self):
        for invalid in (True, False, "1.0", math.nan, math.inf, -math.inf, 0.0, -1.0):
            with self.subTest(invalid=invalid):
                geometry = dict(self.geometry, width_m=invalid)
                with self.assertRaises(ValueError):
                    analyze_beam(geometry, self.material, self.loads, self.requirements)

    def test_invalid_load_positions_rejected(self):
        for invalid in (-1e-6, 1.000001, math.nan, True, "tip"):
            with self.subTest(invalid=invalid):
                self.loads[0]["points"][0]["position_m"] = invalid
                with self.assertRaises(ValueError):
                    self.solve()

    def test_missing_and_duplicate_loads_rejected(self):
        for loads in ([], {}, [self.loads[0], self.loads[0]], [{"id": "", "points": [], "distributed_n_per_m": 0}],
                      [{"id": "A", "points": [], "distributed_n_per_m": True}]):
            with self.subTest(loads=loads):
                with self.assertRaises(ValueError):
                    analyze_beam(self.geometry, self.material, loads, self.requirements)

    def test_missing_required_fields_rejected(self):
        for source, field in ((self.geometry, "stress_concentration"), (self.material, "allowable_stress_pa"),
                              (self.requirements, "max_deflection_ratio")):
            original = source.pop(field)
            with self.assertRaisesRegex(ValueError, "Missing"):
                self.solve()
            source[field] = original

    def test_input_objects_unchanged(self):
        original = deepcopy((self.geometry, self.material, self.loads, self.requirements))
        self.solve()
        self.assertFEAgreement()
        self.assertEqual(original, (self.geometry, self.material, self.loads, self.requirements))

    def test_finite_element_subdivision_validation(self):
        for invalid in (0, 65, True, 1.1, "8"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    finite_element_check(self.geometry, self.material, self.loads, self.requirements,
                                         subdivisions=invalid)

    def test_finite_element_near_coincident_nodes_fail_clearly(self):
        self.loads[0]["points"][0]["position_m"] = 0.5 + 1e-12
        with self.assertRaisesRegex(ValueError, "Near-coincident"):
            finite_element_check(self.geometry, self.material, self.loads, self.requirements)

    def test_extreme_geometry_rejected_before_nonfinite_output(self):
        self.geometry["thickness_m"] = 1e200
        with self.assertRaises(ValueError):
            self.solve()


if __name__ == "__main__":
    unittest.main()
