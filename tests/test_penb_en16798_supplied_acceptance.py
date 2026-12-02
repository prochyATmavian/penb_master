"""Selected supplied EN16798-5-1 equations; no annual thermal solver.

Direct visual review: printed29,34–39,44–45,48; SHA838278df...65c1ce0.
Synthetic component data are not product certificates or a complete national
M5-6 acceptance. Table27 defaults are local to these component examples;
the tests do not silently replace the ISO52016 zone air-property policy.
"""
from functools import lru_cache
import copy

import pytest

from backend import epb_building
from backend import penb_passive_heat_recovery as passive
from backend import penb_ventilation_standard as csn
from backend.penb_ventilation_fans import per_fan_power_w
from test_penb_supply_air import synthetic_case


BASIS = dict(
    title="Supplied ČSN EN16798-5-1 selected clauses; synthetic component operands",
    edition="EN16798-5-1:2017 Czech translation, supplied2026-10-27",
    sha256="838278df3f17473c5973a84e6e3d7ec2f06b1988099cfabd2305d83cb65c1ce0",
    locator="Printed29 Table27;36 Eq30/31;38–39 Eq39a/40;44 Eq70/72;45 Eq77; synthetic boundary only",
)
C_AIR = 1.204 * .000279 * 1000  # Wh/(m³K), Table27 at sea level


def _component(*, eta=.7, supply=.5, extract=.2, method=None,
               boundary="outdoors_or_downstream_extract", **extra):
    return passive.PassiveBalancedHeatRecovery.model_validate(dict(
        method=method or passive.METHOD, source_basis=BASIS, applicability_basis=BASIS,
        design_flow_m3_h=180., design_temperature_efficiency=eta,
        frost_free_domain=dict(source_basis=BASIS, minimum_outdoor_c=0., maximum_outdoor_c=35.,
            minimum_return_air_c=15., maximum_return_air_c=35.,
            dry_sensible_no_condensation_confirmed=True, frost_free_confirmed=True),
        fan_heat_allocation=dict(source_basis=BASIS, downstream_supply_fraction=supply,
            upstream_extract_fraction=extract, remaining_heat_boundary=boundary),
        **extra,
    ))


@lru_cache(maxsize=1)
def _unbound_typed_case():
    # Existing helper only constructs/validates typed inputs; it calls no solver.
    case = synthetic_case(external=False)
    z = case.zones[0]
    z.air_capacity_wh_m3k = C_AIR
    z.initial_temperature_c = 22.
    for n, h in enumerate(z.hours):
        k = (n - 744) % 8760
        h.temperature_c = 5.
        h.airflow_m3_h = (0. if k % 4 == 3 else 180.) + 30.
    return epb_building.Building.model_validate(case.model_dump(mode="json"))


def _case(*, component=None, role="actual"):
    c = _unbound_typed_case().model_copy(deep=True)
    z = c.zones[0]
    kwargs = {}
    if role != "actual":
        kwargs["reference_settings"] = passive.ReferencePassiveBalancedHeatRecovery(
            component=component or _component(), annual_heating_recovery_efficiency=.3,
            reference_parameter_basis=BASIS,
            component_to_annual_parameter_basis={**BASIS, "locator": "Explicit conditional component-to-annual mapping, not normative acceptance"})
    z.passive_balanced_heat_recovery = passive.bind(component or _component(), zone_id=z.id,
        role=role, eligible_flow=[180., 180., 180., 0.] * 2190,
        unrecovered_flow=30., hours=z.hours[744:],
        service=dict(fan_sfp_ws_m3=800., fan_count=2), **kwargs)
    passive.validate_zone(z)
    return c


def test_eq39a_30b_31_70_winter_ports_against_source_derived_numbers():
    z = _case().zones[0]
    row = passive.step(z, z.hours[744], 744, 22.)
    assert row["fan_electric_power_w"] == pytest.approx(80.)
    assert row["eligible_conductance_w_k"] == pytest.approx(60.46488)
    assert row["return_hr_c"] == pytest.approx(22.264616418654928)
    assert row["supply_c"] == pytest.approx(17.74677253969577)
    assert row["exhaust_hr_c"] == pytest.approx(10.17938492559648)
    assert row["heat_recovery_power_w"] == pytest.approx(730.732072)
    assert row["signed_supply_forcing_w"] == pytest.approx(770.732072)
    assert row["eligible_net_heat_w"] == pytest.approx(-257.170888)
    assert row["unrecovered_net_heat_w"] == pytest.approx(-171.31716)
    assert abs(row["component_first_law_residual_w"]) < 1e-10


def test_exact_affine_current_hour_operator_matches_component_and_does_not_use_previous_air():
    z = _case().zones[0]
    diagonal, rhs = passive.coefficients(z, z.hours[744], 744)
    assert diagonal == pytest.approx(42.325416)
    assert rhs == pytest.approx(51.2)
    a = passive.step(z, z.hours[744], 744, 22.)
    b = passive.step(z, z.hours[744], 744, 25.)
    assert b["supply_c"] - a["supply_c"] == pytest.approx(.7 * 3)
    assert a["signed_supply_forcing_w"] == pytest.approx(diagonal * (22 - 5) + rhs)


def test_eq77_summer_heat_recovery_is_signed_and_not_gated_by_heating_need():
    z = _case().zones[0]
    hour = z.hours[744].model_copy(update={"temperature_c": 30.})
    row = passive.step(z, hour, 744, 24.)
    assert row["heat_recovery_power_w"] == pytest.approx(-242.752496)
    assert row["supply_c"] == pytest.approx(26.64677253969577)
    assert row["signed_supply_forcing_w"] == pytest.approx(-202.752496)
    assert row["eligible_net_heat_w"] == pytest.approx(160.036784)
    assert row["unrecovered_net_heat_w"] == pytest.approx(60.46488)


@pytest.mark.parametrize("eta,supply,net", [
    (0., 5.66154104663732, -987.90296),
    (1., 22.926157465292246, 56.),
])
def test_effectiveness_endpoints_preserve_explicit_fan_heat_without_supply_temperature_clipping(eta, supply, net):
    z = _case(component=_component(eta=eta)).zones[0]
    row = passive.step(z, z.hours[744], 744, 22.)
    assert row["supply_c"] == pytest.approx(supply)
    assert row["eligible_net_heat_w"] == pytest.approx(net)
    assert abs(row["component_first_law_residual_w"]) < 1e-10


def test_off_flow_has_no_fan_or_recovered_heat_but_keeps_unrecovered_infiltration():
    z = _case().zones[0]
    row = passive.step(z, z.hours[747], 747, 22.)
    for key in ["fan_electric_power_w", "heat_recovery_power_w", "signed_supply_forcing_w", "eligible_net_heat_w"]:
        assert row[key] == 0
    assert row["supply_c"] == 5
    assert row["unrecovered_net_heat_w"] == pytest.approx(-171.31716)
    assert passive.coefficients(z, z.hours[747], 747) == (0., 0.)


def test_eq72_existing_actual_fan_ledger_has_one_watt_to_kwh_conversion():
    # Twofans q=.05m³/s, eachΔp400Pa/η.5=>40W, foronehour=.08kWh.
    assert 2 * per_fan_power_w(180., 180., 800.) == pytest.approx(80.)
    z = _case().zones[0]
    audit = passive.audit_rows([z])[z.id]
    passive.accumulate(audit, z, z.hours[744], 744, 22.)
    assert audit["fan_electricity_kwh"] == pytest.approx(.08)
    assert audit["recovered_heat_kwh"] == pytest.approx(.730732072)
    assert audit["maximum_component_first_law_error_w"] < 1e-10


def test_separate_reference_annual_parameter_does_not_silently_replace_nominal_component_efficiency():
    z = _case(role="classification_reference").zones[0]
    row = passive.step(z, z.hours[744], 744, 22.)
    assert z.passive_balanced_heat_recovery.component.design_temperature_efficiency == .7
    assert z.passive_balanced_heat_recovery.annual_heating_recovery_efficiency == .3
    assert row["fan_electric_power_w"] == pytest.approx(150.)  # independent Czech reference SFP
    diagonal, rhs = passive.coefficients(z, z.hours[744], 744)
    assert diagonal == pytest.approx(42.325416)
    assert rhs == pytest.approx(96.)
    audit = passive.audit_rows([z])[z.id]
    assert audit["reference_annual_mapping_normatively_accepted"] is False
    assert audit["annual_reference_parameter_is_nominal_component_efficiency"] is False
    assert audit["full_normative_validation"] is False


@pytest.mark.parametrize("mutation", ["outdoor_frost_domain", "return_frost_domain", "partial_flow", "clock", "warmup", "infiltration_duplicate"])
def test_unsupported_or_stale_component_boundary_is_rejected_without_clipping(mutation):
    z = _case().zones[0]
    if mutation == "outdoor_frost_domain":
        z.passive_balanced_heat_recovery.component.frost_free_domain.minimum_outdoor_c = 6.
    elif mutation == "return_frost_domain":
        z.passive_balanced_heat_recovery.component.frost_free_domain.maximum_return_air_c = 20.
        with pytest.raises(ValueError):
            passive.step(z, z.hours[744], 744, 22.)
        return
    elif mutation == "partial_flow":
        z.passive_balanced_heat_recovery.eligible_flow_m3_h[0] = 90.
        z.hours[744].airflow_m3_h = 120.
    elif mutation == "clock":
        z.hours[744].hour_ending = 2
    elif mutation == "warmup":
        z.hours[0].temperature_c = 6.
    elif mutation == "infiltration_duplicate":
        z.passive_balanced_heat_recovery.unrecovered_flow_m3_h = 0.
    with pytest.raises(ValueError):
        passive.validate_zone(z)


def test_equal_annual_volume_but_wrong_hourly_fan_schedule_does_not_pass_energy_binding():
    z = _case().zones[0]
    audit = passive.audit_rows([z])[z.id]
    actual = dict(mechanical_flow_m3_h=[180., 180., 180., 0.] * 2190,
                  fan_sfp_ws_m3=800., fan_count=2)
    passive.validate_service_ledger(audit, actual, False)
    stale = copy.deepcopy(actual)
    stale["mechanical_flow_m3_h"] = [180., 0., 180., 180.] * 2190
    assert sum(stale["mechanical_flow_m3_h"]) == sum(actual["mechanical_flow_m3_h"])
    with pytest.raises(ValueError):
        passive.validate_service_ledger(audit, stale, False)


def test_bypass_or_frost_controller_is_not_silently_accepted_by_no_control_model():
    raw = _component().model_dump(mode="json")
    raw["heat_recovery_control"] = "bypass"
    with pytest.raises(ValueError):
        passive.PassiveBalancedHeatRecovery.model_validate(raw)


def _native(test_standard="EN308_core", **overrides):
    unit = test_standard in {"EN13141-7_unit", "EN13141-8_unit"}
    params = dict(method=csn.METHOD, efficiency_test_standard=test_standard,
        choices_basis={**BASIS, "locator": "Synthetic actual method choices: balanceddesign/onoff, dryplate, no controller or non-sensible treatment; not an approval flag"},
        zero_other_treatments_basis={**BASIS, "locator": "Synthetic explicit absence of earthpreheat, recirculation, coils and humidity; adiabatic ducts/casing"})
    if unit:
        params.update(supply=0., extract=0., boundary="included_in_unit_test_efficiency")
    params.update(overrides)
    return _component(**params)


@pytest.mark.parametrize("test_standard", ["EN308_core", "declared_core_only"])
def test_native_core_route_preserves_separate_SUP_and_ETA_fan_heat_with_same_physics(test_standard):
    old = _case().zones[0]
    native = _case(component=_native(test_standard)).zones[0]
    before = passive.step(old, old.hours[744], 744, 22.)
    after = passive.step(native, native.hours[744], 744, 22.)
    assert after == pytest.approx(before)
    assert passive.coefficients(native, native.hours[744], 744) == pytest.approx((42.325416, 51.2))
    # 40W reaches supply directly, .7*16W of the upstream extract fan follows HR.
    assert after["signed_supply_forcing_w"] - 719.532072 == pytest.approx(40 + .7 * 16)


@pytest.mark.parametrize("test_standard", ["EN13141-7_unit", "EN13141-8_unit"])
def test_eq30a_unit_efficiency_never_adds_SUP_or_ETA_fan_temperature_a_second_time(test_standard):
    z = _case(component=_native(test_standard)).zones[0]
    row = passive.step(z, z.hours[744], 744, 22.)
    assert row["fan_electric_power_w"] == pytest.approx(80.)  # electrical service survives
    assert row["return_hr_c"] == pytest.approx(22.)
    assert row["supply_c"] == pytest.approx(16.9)
    assert row["exhaust_hr_c"] == pytest.approx(10.1)
    assert row["heat_recovery_power_w"] == pytest.approx(719.532072)
    assert row["eligible_net_heat_w"] == pytest.approx(-308.370888)
    assert passive.coefficients(z, z.hours[744], 744) == pytest.approx((42.325416, 0.))
    audit = passive.audit_rows([z])[z.id]
    selected = audit["selected_standard"]
    assert selected["fan_temperature_rule"] == "equation30a_zero_SUP_and_ETA"
    assert selected["temperature_balance_scope"] == "normalized_test_efficiency_boundary_not_complete_AHU_first_law"
    assert selected["test_standard_declared_not_product_authentication"] is True
    assert audit["full_normative_validation"] is False


@pytest.mark.parametrize("field", ["efficiency_test_standard", "choices_basis", "zero_other_treatments_basis"])
def test_native_scope_cannot_be_selected_by_identifier_without_its_actual_boundary_sources(field):
    raw = _native().model_dump(mode="json")
    raw.pop(field)
    with pytest.raises(ValueError):
        passive.PassiveBalancedHeatRecovery.model_validate(raw)


@pytest.mark.parametrize("side", ["downstream_supply_fraction", "upstream_extract_fraction"])
def test_eq30a_rejects_double_fan_heat_in_either_stream_instead_of_silently_resetting_it(side):
    raw = _native("EN13141-7_unit").model_dump(mode="json")
    raw["fan_heat_allocation"][side] = .1
    with pytest.raises(ValueError):
        passive.PassiveBalancedHeatRecovery.model_validate(raw)


@pytest.mark.parametrize("test_standard,bad_boundary", [
    ("EN13141-7_unit", "outdoors_or_downstream_extract"),
    ("EN13141-8_unit", "outdoors_or_downstream_extract"),
    ("EN308_core", "included_in_unit_test_efficiency"),
    ("declared_core_only", "included_in_unit_test_efficiency"),
])
def test_efficiency_test_boundary_labels_must_match_the_heat_accounting_branch(test_standard, bad_boundary):
    raw = _native(test_standard).model_dump(mode="json")
    raw["fan_heat_allocation"]["remaining_heat_boundary"] = bad_boundary
    with pytest.raises(ValueError):
        passive.PassiveBalancedHeatRecovery.model_validate(raw)


def test_legacy_without_new_boundary_fields_stays_legacy_and_is_not_promoted_by_new_source_delivery():
    legacy = _component()
    assert legacy.method == passive.METHOD
    assert legacy.efficiency_test_standard is None
    audit = csn.selection_audit(legacy)
    assert audit["selected_CSN_route"] is False
    assert audit["efficiency_test_standard"] == "not_documented_legacy"
    assert audit["choices_basis"] is None
    assert audit["zero_other_treatments_basis"] is None
    assert audit["full_method_verified"] is False


def test_native_selected_choices_and_actual_air_capacity_are_audited_without_full_acceptance():
    z = _case(component=_native()).zones[0]
    model = z.passive_balanced_heat_recovery.component
    audit = passive.audit_rows([z])[z.id]
    assert audit["selected_method"] == csn.METHOD
    assert audit["air_capacity_wh_m3k"] == pytest.approx(.335916)
    selected = audit["selected_standard"]
    assert selected["selected_CSN_route"] is True
    assert selected["choices_basis"] == model.choices_basis.model_dump(mode="json")
    assert selected["zero_other_treatments_basis"] == model.zero_other_treatments_basis.model_dump(mode="json")
    assert selected["choices"]["heat_recovery_control"] == "NO_CTRL"
    assert selected["choices"]["balanced_design_flow_or_off"] is True
    assert selected["choices"]["ducts_and_casing_thermal_exchange"] == "explicitly_adiabatic"
    assert selected["full_method_verified"] is False
    assert selected["source_review"]["source_sha256"] == BASIS["sha256"]
    assert selected["source_review"]["selected_clauses_read"] is True
    assert selected["source_review"]["full_text_read"] is False
    assert selected["source_review"]["full_method_verified"] is False
    assert selected["source_review"]["can_issue"] is False


def test_native_air_treatment_zero_basis_is_not_permission_to_enable_an_unimplemented_controller():
    raw = _native().model_dump(mode="json")
    raw["heat_recovery_control"] = "bypass"
    with pytest.raises(ValueError):
        passive.PassiveBalancedHeatRecovery.model_validate(raw)


def test_native_typed_payload_roundtrip_keeps_independent_unit_boundary_and_hourly_binding():
    c = _case(component=_native("EN13141-8_unit"))
    typed = epb_building.Building.model_validate(c.model_dump(mode="json"))
    z = typed.zones[0]
    assert z.passive_balanced_heat_recovery.component.method == csn.METHOD
    assert z.passive_balanced_heat_recovery.component.efficiency_test_standard == "EN13141-8_unit"
    passive.validate_service_ledger(passive.audit_rows([z])[z.id],
        dict(mechanical_flow_m3_h=[180., 180., 180., 0.] * 2190, fan_sfp_ws_m3=800., fan_count=2), False)
    assert passive.step(z, z.hours[744], 744, 22.)["supply_c"] == pytest.approx(16.9)
