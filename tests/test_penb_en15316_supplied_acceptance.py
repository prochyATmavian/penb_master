"""Independent selected-method checks from supplied ČSN EN 15316-3:2018.

Source 505871, SHA1088c2ae9ec7d8fa1ee04d77703d35ae111b1d9fd37000896034aceab440eb4d.
The image PDF is reversed: printed page = 37 - PDF page. Selected clauses
6.4.1–6.4.7, printed16–21, were actually viewed. No historical spreadsheet,
vendor result, annual thermal solver or runtime artifact supplies a target.
Equation34's printed ambiguity is NOT resolved by these electrical/pipe tests;
explicit pump heat fractions below test accounting, not national heat-split data.
"""
import math

import numpy as np
import pytest

from backend import penb_dhw_distribution as dhw
from backend import penb_distribution as heating
from backend import penb_pipe as pipe


BASIS = dict(
    title="ČSN EN 15316-3:2018, supplied current Czech adoption",
    edition="EN 15316-3:2017 adopted 2018, catalogue505871",
    sha256="1088c2ae9ec7d8fa1ee04d77703d35ae111b1d9fd37000896034aceab440eb4d",
    locator="Selected explicit equations, printed16–21; declared synthetic operands",
)


def _geometry(method):
    value = dict(method=method, source_basis=BASIS, pipe_outer_diameter_m=.026)
    if method in {"insulated_air", "embedded_insulated"}:
        value.update(insulation_thickness_m=.035, insulation_conductivity_w_mk=.037)
    if method == "embedded_insulated":
        value.update(embedding_conductivity_w_mk=1.2, centre_depth_m=.15)
    else:
        value["external_coefficient_w_m2k"] = 7.5 if method == "insulated_air" else 8.5
    if method == "bare_cylindrical":
        value.update(pipe_inner_diameter_m=.020, pipe_conductivity_w_mk=50)
    return pipe.Geometry.model_validate(value)


@pytest.mark.parametrize("method,expected", [
    ("insulated_air", .16499148365103583),
    ("embedded_insulated", .17059386563674014),
    ("bare_cylindrical", .6938896418647683),
    ("bare_approximate", .6942919764433443),
])
def test_supplied_eq3_to6_against_independent_per_metre_cylindrical_resistance(method, expected):
    # Targets independently use R [mK/W] with 2πλ and external hπd,
    # rather than the production function's π / reduced denominator.
    assert pipe.transmittance(_geometry(method)) == pytest.approx(expected, rel=0, abs=2e-15)


def _circuit():
    return heating.Circuit.model_validate(dict(
        method=heating.METHOD, id="independent-heating", source_basis=BASIS,
        served_zone_ids=["heated"], water_capacity_kwh_m3k=1.15,
        operation_mode="declared_schedule", operating_hours=.5,
        emitter_supply_c=60, emitter_return_c=40,
        pipes=[
            dict(id="inside", length_m=8, equivalent_length_m=2,
                 linear_transmittance_w_mk=.25, ambient_zone_id="heated", recoverable_fraction=.75),
            dict(id="outside", length_m=4, equivalent_length_m=1,
                 linear_transmittance_w_mk=.4, ambient_c=10, recoverable_fraction=0),
        ],
        pump=dict(source_basis=BASIS, design_flow_m3_h=.2, design_pressure_kpa=36,
                  design_electric_kw=.020, control_c1=.6, control_c2=.4,
                  hydraulic_correction=1.2, to_water_fraction=.8, to_room_fraction=.2,
                  room_zone_id="heated"),
    ))


def test_eq1_7_20_22_to28_multi_section_loss_and_part_load_time_only_once():
    result = heating.evaluate(_circuit(), [.575, 1.15, 2.3], {"heated": 20})
    s = result["series"]
    # Separate by actual ambient boundary; equivalent fitting lengths are included once.
    assert s["mean_water_c"] == pytest.approx([50, 50, 50])
    assert s["pipe_loss_kwh"] == pytest.approx([.0775] * 3)
    assert s["flow_while_operating_m3_h"] == pytest.approx([.05, .1, .2])
    assert s["load_fraction"] == pytest.approx([.25, .5, 1])
    assert s["hydraulic_kwh"] == pytest.approx([.0003, .0006, .0012])
    assert s["auxiliary_electricity_kwh"] == pytest.approx([.0066, .0084, .012])
    assert result["pipes"][0]["thermal_loss_kwh"] == pytest.approx(3 * .0375)
    assert result["pipes"][1]["thermal_loss_kwh"] == pytest.approx(3 * .04)


def test_explicit_auxiliary_heat_accounting_preserves_all_three_heating_hours():
    r = heating.evaluate(_circuit(), [.575, 1.15, 2.3], {"heated": 20})
    s = r["series"]
    aux = np.array([.0066, .0084, .012])
    assert s["auxiliary_to_water_kwh"] == pytest.approx(aux * .8)
    assert s["recoverable_auxiliary_kwh"] == pytest.approx(aux * .2)
    assert s["generator_required_kwh"] == pytest.approx(np.array([.575, 1.15, 2.3]) + .0775 - aux * .8)
    assert s["recoverable_to_room_kwh"] == pytest.approx(.028125 + aux * .2)
    assert s["unrecoverable_kwh"] == pytest.approx([.049375] * 3)
    assert r["maximum_balance_error_kwh"] < 1e-14


def test_existing_actual_pump_curve_is_not_multiplied_by_estimation_control_again():
    c = _circuit()
    raw = c.model_dump(mode="json")
    raw["pump"].update(control_c1=1, control_c2=0, hydraulic_correction=1,
        power_curve=[dict(flow_m3_h=0, electrical_kw=.004),
                     dict(flow_m3_h=.1, electrical_kw=.012),
                     dict(flow_m3_h=.2, electrical_kw=.020)])
    c = heating.Circuit.model_validate(raw)
    s = heating.evaluate(c, [.575, 1.15, 2.3], {"heated": 20})["series"]
    assert s["auxiliary_electricity_kwh"] == pytest.approx([.004, .006, .010])
    raw["pump"]["control_c2"] = .2
    raw["pump"]["control_c1"] = .8
    with pytest.raises(ValueError):
        heating.Circuit.model_validate(raw)


def _eei():
    return heating.PumpEEI(method="EN15316-3:2017-wet-rotor-EEI", source_basis=BASIS,
                           energy_efficiency_index=.2)


def test_eq26_reference_power_uses_watts_then_converts_to_kw_once():
    # EU622/2012 expression cited by equation26; in W, not 0.005 substituted for5.
    r = heating.wet_rotor_power(_eei(), .005)
    assert r["hydraulic_power_w"] == 5
    assert r["reference_power_w"] == pytest.approx(21.706787277476696)
    assert r["estimated_design_electric_kw"] == pytest.approx(.017365429821981356)


@pytest.mark.parametrize("hydraulic_kw", [0, .0005, .001, 2.5, 2.50001])
def test_eq26_stated_open_lower_and_open_upper_design_power_domain(hydraulic_kw):
    # Printed20: 0.001 < P_hyd,des <2.5 kW; neither endpoint is inside.
    with pytest.raises(ValueError):
        heating.wet_rotor_power(_eei(), hydraulic_kw)


@pytest.mark.parametrize("hydraulic_kw", [.001000001, .05, 2.499999])
def test_eq26_accepts_interior_design_power(hydraulic_kw):
    assert heating.wet_rotor_power(_eei(), hydraulic_kw)["estimated_design_electric_kw"] > 0


def _water():
    return dhw.Distribution.model_validate(dict(
        method="EN-15316-3:2017-explicit-dhw-distribution", source_basis=BASIS,
        hot_water_c=58, specific_heat_kwh_kgk=.001163, water_density_kg_m3=990,
        circulation=[dict(id="loop", length_m=6, equivalent_length_m=1.5,
            linear_transmittance_w_mk=.18, ambient_zone_id="heated", recoverable_fraction=.8,
            operating_hours=.25, mean_water_c=52, off_mean_water_c=28)],
        stubs=[dict(id="dead-leg", source_basis=BASIS, length_m=3,
            water_volume_m3=.0008, taps_per_hour=1.5, ambient_zone_id="heated", recoverable_fraction=.8)],
        pump=dict(source_basis=BASIS, electrical_power_w=12, operating_hours=.25,
            to_water_fraction=.7, to_room_fraction=.3, room_zone_id="heated"),
    ))


def test_dhw_eq7_to10_16_actual_circulation_off_loss_and_dead_leg_mass_count_once():
    s = dhw.evaluate(_water(), [.4], {"heated": 18})["series"]
    assert s["circulation_active_loss_kwh"] == pytest.approx([.011475])
    assert s["circulation_off_loss_kwh"] == pytest.approx([.010125])
    assert s["stub_loss_kwh"] == pytest.approx([.05526576])
    assert s["pipe_loss_kwh"] == pytest.approx([.07686576])
    assert s["auxiliary_electricity_kwh"] == pytest.approx([.003])
    assert s["generator_required_kwh"] == pytest.approx([.47476576])
    assert s["recoverable_to_room_kwh"] == pytest.approx([.062392608])
    assert s["unrecoverable_kwh"] == pytest.approx([.015373152])


@pytest.mark.parametrize("hours", [0, .75, 3])
def test_eq11_to14_known_interval_decay_uses_total_joule_capacity_and_endpoint_mean(hours):
    c = dhw.Cooldown(method="EN15316-3:2017-11-14", source_basis=BASIS,
                     initial_water_c=62, hours_since_tap=hours,
                     water_volume_m3=.002, pipe_heat_capacity_j_k=600)
    mean, audit = dhw.cooldown(c, np.array([24.]), linear_w_mk=.24, length_m=9,
        density_kg_m3=990, cp_kwh_kgk=.001163, n=1)
    # Independent energy/time units: Wh/K capacity=2.469406666..., heat conductance=2.16W/K.
    capacity_wh_k = .002 * 990 * 1.163 + 600 / 3600
    expected_end = 24 + 38 * math.exp(-2.16 * hours / capacity_wh_k)
    assert audit["thermal_capacity_j_k"] == pytest.approx(8889.864)
    assert audit["end_temperature_c"] == pytest.approx([expected_end])
    assert mean == pytest.approx([(62 + expected_end) / 2])
    if hours == .75:
        assert expected_end == pytest.approx(43.71851665482397)
        assert mean == pytest.approx([52.859258327411986])
        # The norm's endpoint arithmetic mean is deliberately not the exact time integral.
        exact_integral_mean = 24 + 38 * (1 - math.exp(-2.16 * hours / capacity_wh_k)) / (2.16 * hours / capacity_wh_k)
        assert abs(float(mean[0]) - exact_integral_mean) > .5


def test_unknown_off_period_boundary_is_not_silently_replaced_by_on_temperature():
    raw = _water().model_dump(mode="json")
    raw["circulation"][0]["off_mean_water_c"] = None
    with pytest.raises(ValueError):
        dhw.Distribution.model_validate(raw)


def test_eq31_continuous_trace_replaces_pipe_generator_heat_and_is_not_counted_twice():
    raw = _water().model_dump(mode="json")
    raw.update(stubs=[], pump=None)
    raw["circulation"][0].update(operating_hours=1, off_mean_water_c=None,
                                 heat_source="electric_trace")
    c = dhw.Distribution.model_validate(raw)
    s = dhw.evaluate(c, [.4], {"heated": 18})["series"]
    assert s["pipe_loss_kwh"] == pytest.approx([.0459])
    assert s["electric_trace_kwh"] == pytest.approx([.0459])
    assert s["auxiliary_electricity_kwh"] == pytest.approx([.0459])
    assert s["auxiliary_to_water_kwh"] == pytest.approx([.0459])
    assert s["generator_required_kwh"] == pytest.approx([.4])
    assert s["recoverable_to_room_kwh"] == pytest.approx([.03672])
    assert s["unrecoverable_kwh"] == pytest.approx([.00918])


@pytest.mark.parametrize("change", [
    {"linear_transmittance_w_mk": .1},
    {"equivalent_length_m": None},
])
def test_geometric_pipe_method_cannot_hide_conflicting_u_or_unknown_fittings(change):
    raw = _circuit().model_dump(mode="json")
    raw["pipes"][0]["geometry"] = _geometry("insulated_air").model_dump(mode="json")
    raw["pipes"][0]["linear_transmittance_w_mk"] = None
    raw["pipes"][0].update(change)
    with pytest.raises(ValueError):
        heating.Circuit.model_validate(raw)


def test_section7_reports_operating_weighted_beta_and_energy_ratio_not_maximum_or_arithmetic_beta():
    raw = _circuit().model_dump(mode="json")
    raw["operation_mode"] = "when_emitter_heat_required"
    raw["pump"]["hydraulic_balancing"] = "balanced"
    c = heating.Circuit.model_validate(raw)
    result = heating.evaluate(c, [0, .575, 1.15], {"heated": 20})
    quality = result["quality_control"]
    # Off hour must not dilute the operating mean(.25+.5)/2=.375.
    assert quality["operating_hours"] == pytest.approx(1)
    assert quality["mean_partial_load_fraction"] == pytest.approx(.375)
    assert quality["mean_partial_load_fraction"] != pytest.approx(result["maximum_load_fraction"])
    assert quality["pump_electricity_kwh"] == pytest.approx(.015)
    assert quality["hydraulic_energy_kwh"] == pytest.approx(.0009)
    assert quality["pump_energy_effort_factor"] == pytest.approx(50 / 3)
    assert quality["effort_factor_undefined_reason"] is None
    assert quality["hydraulic_balancing"] == "balanced"
    assert quality["hydraulic_correction"] == pytest.approx(1.2)
    assert quality["complete_selected_quality_report"] is True
    assert quality["full_method_verified"] is False


@pytest.mark.parametrize("balancing", ["balanced", "unbalanced"])
def test_section7_balancing_information_is_reported_as_input_without_changing_electrical_energy(balancing):
    c = _circuit()
    original = heating.evaluate(c, [.575], {"heated": 20})
    assert original["quality_control"]["hydraulic_balancing"] == "not_documented"
    assert original["quality_control"]["complete_selected_quality_report"] is False
    raw = c.model_dump(mode="json")
    raw["pump"]["hydraulic_balancing"] = balancing
    result = heating.evaluate(heating.Circuit.model_validate(raw), [.575], {"heated": 20})
    assert result["quality_control"]["hydraulic_balancing"] == balancing
    assert result["quality_control"]["complete_selected_quality_report"] is True
    assert result["quality_control"]["full_method_verified"] is False
    for key, before in original["series"].items():
        assert result["series"][key] == pytest.approx(before)


def test_section7_zero_hydraulic_work_does_not_report_invented_finite_pump_effort():
    r = heating.evaluate(_circuit(), [0], {"heated": 20})
    quality = r["quality_control"]
    assert quality["pump_electricity_kwh"] == pytest.approx(.0048)
    assert quality["hydraulic_energy_kwh"] == 0
    assert quality["pump_energy_effort_factor"] is None
    assert quality["effort_factor_undefined_reason"] == "zero_hydraulic_energy"


def test_section7_pumpless_physical_pipe_does_not_invent_pump_properties():
    raw = _circuit().model_dump(mode="json")
    raw["pump"] = None
    c = heating.Circuit.model_validate(raw)
    r = heating.calculate(heating.Hour(circuit=c, emitter_input_kwh=.575, zone_air_c={"heated": 20}))
    quality = r["quality_control"]
    assert quality["pump_electricity_kwh"] == 0
    assert quality["pump_energy_effort_factor"] is None
    assert quality["mean_partial_load_fraction"] is None
    assert quality["hydraulic_balancing"] == "not_applicable"
    assert quality["effort_factor_undefined_reason"] == "no_pump"
    assert r["final_en15316_3_validated"] is False
    assert r["can_issue"] is False


def test_section7_dhw_actual_hydraulic_power_produces_dimensionless_energy_effort():
    raw = _water().model_dump(mode="json")
    raw["pump"].update(hydraulic_power_w=2, hydraulic_balancing="balanced")
    r = dhw.calculate(dhw.Hour(distribution=dhw.Distribution.model_validate(raw),
                               downstream_heat_kwh=.4, zone_air_c={"heated": 18}))
    quality = r["quality_control"]
    assert quality["pump_electricity_kwh"] == pytest.approx(.003)
    assert quality["hydraulic_energy_kwh"] == pytest.approx(.0005)
    assert quality["pump_energy_effort_factor"] == pytest.approx(6)
    assert quality["hydraulic_balancing"] == "balanced"
    assert quality["mean_partial_load_fraction"] is None  # source§7 asks H/C partial load, not TV
    assert quality["full_method_verified"] is False


@pytest.mark.parametrize("bad_hydraulic_w", [-1, 12.01, float("nan"), float("inf")])
def test_dhw_actual_hydraulic_power_is_finite_nonnegative_and_not_above_electrical(bad_hydraulic_w):
    raw = _water().model_dump(mode="json")
    raw["pump"]["hydraulic_power_w"] = bad_hydraulic_w
    with pytest.raises(ValueError):
        dhw.Distribution.model_validate(raw)


def test_dhw_missing_hydraulic_input_retains_actual_electricity_but_no_invented_effort_factor():
    quality = dhw.evaluate(_water(), [.4], {"heated": 18})["quality_control"]
    assert quality["pump_electricity_kwh"] == pytest.approx(.003)
    assert quality["hydraulic_energy_kwh"] is None
    assert quality["pump_energy_effort_factor"] is None
    assert quality["effort_factor_undefined_reason"] == "hydraulic_power_not_documented"


def test_dhw_documented_zero_hydraulic_power_is_distinct_from_missing_input():
    raw = _water().model_dump(mode="json")
    raw["pump"]["hydraulic_power_w"] = 0
    quality = dhw.evaluate(dhw.Distribution.model_validate(raw), [.4], {"heated": 18})["quality_control"]
    assert quality["hydraulic_energy_kwh"] == 0
    assert quality["pump_energy_effort_factor"] is None
    assert quality["effort_factor_undefined_reason"] == "zero_hydraulic_energy"


def test_electric_trace_is_not_misreported_as_circulation_pump_electrical_effort():
    raw = _water().model_dump(mode="json")
    raw["stubs"] = []
    raw["circulation"][0].update(operating_hours=1, off_mean_water_c=None, heat_source="electric_trace")
    raw["pump"].update(hydraulic_power_w=2, hydraulic_balancing="balanced")
    result = dhw.evaluate(dhw.Distribution.model_validate(raw), [.4], {"heated": 18})
    assert result["series"]["auxiliary_electricity_kwh"] == pytest.approx([.0489])
    quality = result["quality_control"]
    assert quality["pump_electricity_kwh"] == pytest.approx(.003)
    assert quality["hydraulic_energy_kwh"] == pytest.approx(.0005)
    assert quality["pump_energy_effort_factor"] == pytest.approx(6)
    assert quality["electric_trace_excluded_from_pump_effort"] is True


def test_selected_supplied_source_reading_does_not_promote_ambiguous_heat_split_or_whole_method():
    review = pipe.source_review()
    assert review["source_sha256"] == BASIS["sha256"]
    assert review["selected_clauses_read"] is True
    assert review["full_text_read"] is False
    assert review["full_method_verified"] is False
    assert review["can_issue"] is False
    assert any("34" in text for text in review["unresolved_source_interpretations"])
    quality = heating.evaluate(_circuit(), [.575], {"heated": 20})["quality_control"]
    assert quality["declared_heat_allocation_is_normative_default"] is False

