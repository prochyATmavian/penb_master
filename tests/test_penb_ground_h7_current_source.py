"""Current-source H.7 arithmetic acceptance; no whole hourly method acceptance.

The expected values use 60-digit Decimal arithmetic in a separately authored
oracle, bound to the newly readable private Czech source photographs. No
vendor heat demand, fitted zero coefficient, annual solver or UI is used.
"""
import hashlib
import importlib.util
import json
import math
from pathlib import Path

import pytest

from backend.penb_ground_basement import Basement, calculate


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "validation/penb/iso13370-h7-current-source-2026-10-29/cases.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text())
SPEC = importlib.util.spec_from_file_location("h7_current_source_oracle", ROOT / FIXTURE["oracle_path"])
ORACLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ORACLE)


def basement(inputs, **changes):
    values = dict(inputs)
    for key, value in values.items():
        if key not in ("periodic_penetration_method", "periodic_soil_category"):
            values[key] = float(value)
    values.update(
        method="ISO-13370:2017-basement", operation="heated",
        source_basis=dict(title="Current Czech H.7 source, independent synthetic coefficient test",
                          edition="CSN EN ISO 13370:2019, catalogue 508211",
                          sha256=FIXTURE["source_pages"][-1]["sha256"],
                          locator="Printed pp.24-25,45,47-48; equations12,15,H.1,H.8,H.9"),
        perimeter_bridge_w_mk=0, internal_mean_c=20, internal_amplitude_k=0,
        external_mean_c=10, external_amplitude_k=10, minimum_temperature_month=1,
    )
    values.update(changes)
    return Basement.model_validate(values)


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=lambda c: c["id"])
def test_current_heated_basement_coefficients_match_independent_decimal_targets(case):
    expected = case["expected"]
    result = calculate(basement(case["inputs"]))
    for key in ("equivalent_floor_thickness_m", "equivalent_wall_thickness_m", "periodic_penetration_depth_m"):
        assert result[key] == pytest.approx(float(expected[key]), rel=5e-15, abs=1e-14)
    for actual, target in (("heated_internal_periodic_coefficient_w_k", "internal_total_w_k"),
                           ("heated_external_periodic_coefficient_w_k", "external_total_w_k")):
        assert result[actual] == pytest.approx(float(expected[target]), rel=2e-14, abs=1e-15)
        assert result[actual] > 0
    assert result["internal_periodic_coefficient_w_k"] == result["heated_internal_periodic_coefficient_w_k"]
    assert result["external_periodic_coefficient_w_k"] == result["heated_external_periodic_coefficient_w_k"]
    # Accepting two scalar coefficients cannot approve the separate hourly
    # ground mapping or issue a certificate for a complete building.
    assert result["independent_full_case_validated"] is False
    assert result["full_czech_penb_validated"] is False
    assert result["can_issue"] is False


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=lambda c: c["id"])
def test_frozen_expected_values_reproduce_at_60_digits_without_production_helpers(case):
    regenerated = {key: str(value) for key, value in ORACLE.coefficients(case["inputs"]).items()}
    assert regenerated == case["expected"]


def test_source_binding_identifies_new_readable_current_pages_and_independent_oracle():
    assert {p["printed_page"] for p in FIXTURE["source_pages"]} == {24, 25, 45, 47, 48}
    for row in FIXTURE["source_pages"]:
        assert hashlib.sha256((ROOT / row["path"]).read_bytes()).hexdigest() == row["sha256"]
    assert hashlib.sha256((ROOT / FIXTURE["oracle_path"]).read_bytes()).hexdigest() == FIXTURE["oracle_sha256"]
    assert "vendor Hpe=0 runtime/report discrepancy" in FIXTURE["excludes"]


def test_equal_thickness_case_has_separately_simplified_closed_form():
    case = next(c for c in FIXTURE["cases"] if c["id"] == "equal_equivalent_and_penetration_depth")
    result = calculate(basement(case["inputs"]))
    # df=dw=delta=2.2 m. The two terms reduce independently to one
    # attenuation factor and the outside logarithm is exactly ln(2).
    expected_i = (80 + 36 * 1.5) / 2.2 * math.sqrt(2 / 5)
    expected_e = .37 * 36 * math.log(2) * (2 - math.exp(-1.5 / 2.2))
    assert result["heated_internal_periodic_coefficient_w_k"] == pytest.approx(expected_i, rel=1e-14)
    assert result["heated_external_periodic_coefficient_w_k"] == pytest.approx(expected_e, rel=1e-14)


def test_static_wall_minimum_is_not_an_operand_of_periodic_H8_or_H9():
    case = FIXTURE["cases"][0]
    result = calculate(basement(case["inputs"]))
    assert result["equivalent_floor_thickness_m"] > result["equivalent_wall_thickness_m"]
    assert result["wall_formula_floor_thickness_m"] == result["equivalent_wall_thickness_m"]
    # The static equation16 substitution does not replace the H.7 floor df.
    wrong_inputs = dict(case["inputs"])
    wrong_inputs["floor_resistance_m2k_w"] = str(
        float(case["inputs"]["wall_resistance_m2k_w"])
        + float(case["inputs"]["wall_interior_surface_resistance_m2k_w"])
        - float(case["inputs"]["interior_surface_resistance_m2k_w"])
        - float(case["inputs"]["wall_thickness_m"]) / float(case["inputs"]["ground_conductivity_w_mk"]))
    wrong = ORACLE.coefficients(wrong_inputs)
    assert float(wrong["internal_total_w_k"]) > 1.1 * result["heated_internal_periodic_coefficient_w_k"]
    assert float(wrong["external_total_w_k"]) > 1.1 * result["heated_external_periodic_coefficient_w_k"]


def test_H8_additive_one_is_inside_square_root_denominator():
    c = basement(FIXTURE["cases"][0]["inputs"])
    r = calculate(c)
    df, dw, delta = (r[k] for k in ("equivalent_floor_thickness_m", "equivalent_wall_thickness_m", "periodic_penetration_depth_m"))
    # Discriminator for a known possible transcription mistake: putting +1
    # outside the reciprocal fraction would substantially change Hpi.
    wrong = c.area_m2*c.ground_conductivity_w_mk/df * math.sqrt(2/(1+delta/df)**2+1)
    wrong += c.basement_depth_m*c.exposed_perimeter_m*c.ground_conductivity_w_mk/dw * math.sqrt(2/(1+delta/dw)**2+1)
    assert wrong > 1.1*r["heated_internal_periodic_coefficient_w_k"]


def test_positive_Hpe_is_not_cut_off_at_one_watt_per_kelvin():
    c = next(c for c in FIXTURE["cases"] if c["id"] == "small_positive_coefficients")
    result = calculate(basement(c["inputs"]))
    assert 0 < result["heated_external_periodic_coefficient_w_k"] < .001
    assert result["heated_external_periodic_coefficient_w_k"] == pytest.approx(float(c["expected"]["external_total_w_k"]), rel=2e-14)


@pytest.mark.parametrize("changes", [
    {"perimeter_bridge_w_mk": .2},
    {"internal_mean_c": 25, "external_mean_c": -5, "internal_amplitude_k": 3, "external_amplitude_k": 20},
    {"floor_u_exterior_surface_resistance_m2k_w": 0, "wall_u_exterior_surface_resistance_m2k_w": 0,
     "hourly_interior_surface_resistance_m2k_w": 1/5.83, "hourly_wall_interior_surface_resistance_m2k_w": 1/7.63},
])
def test_H7_does_not_reuse_bridges_temperature_amplitudes_or_other_film_contexts(changes):
    original = calculate(basement(FIXTURE["cases"][0]["inputs"]))
    changed = calculate(basement(FIXTURE["cases"][0]["inputs"], **changes))
    for key in ("heated_internal_periodic_coefficient_w_k", "heated_external_periodic_coefficient_w_k"):
        assert changed[key] == original[key]


def test_coefficients_scale_with_area_and_perimeter_without_an_annual_solver():
    base = FIXTURE["cases"][0]["inputs"]
    original = calculate(basement(base))
    scaled = calculate(basement(base, area_m2=300, exposed_perimeter_m=120))
    for key in ("heated_internal_periodic_coefficient_w_k", "heated_external_periodic_coefficient_w_k"):
        assert scaled[key] == pytest.approx(3*original[key], rel=1e-14)


def test_at_zero_depth_the_wall_periodic_terms_vanish_but_floor_term_stays():
    case = next(c for c in FIXTURE["cases"] if c["id"] == "zero_depth_uninsulated")
    assert float(case["expected"]["internal_wall_w_k"]) == 0
    assert float(case["expected"]["external_wall_w_k"]) == 0
    assert float(case["expected"]["internal_floor_w_k"]) > 0
    assert float(case["expected"]["external_floor_w_k"]) > 0


def test_deep_basement_retains_wall_response_when_floor_response_is_attenuated():
    case = next(c for c in FIXTURE["cases"] if c["id"] == "deep_basement")
    expected = case["expected"]
    assert 0 < float(expected["external_floor_w_k"]) < .001*float(expected["external_wall_w_k"])
    result = calculate(basement(case["inputs"]))
    assert result["heated_external_periodic_coefficient_w_k"] > .999*float(expected["external_wall_w_k"])
