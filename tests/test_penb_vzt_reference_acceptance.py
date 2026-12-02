"""Independent reference-H/fan checks; no thermal annual solver calls.

Confirmed primary interpretation: current264/2020 Annex1 Table1 annual-H
coefficient0/.3, paragraph2 inheritance, and ISO52016 Eq38/61. This is a
bounded mechanical heating-only reference, not nominal product effectiveness.
Pre-implementation Decimal targets live in the audit artifact, never imported
as runtime expected data. Legacy previous-air remains a separate convention.
"""
from copy import deepcopy
from types import SimpleNamespace
import hashlib
from datetime import datetime, timedelta
from functools import lru_cache

import pytest

from backend import penb_reference_ventilation as rv
from backend import penb_systems as systems
from backend.penb_assessment_models import ZoneUse
from backend.penb_document import DocumentData
from backend import penb_reference_ventilation_acceptance as accept
from backend import penb_reference_calculation as references_module
from backend import penb_assessment_calc as calc
from backend import penb_project_adapter as adapter
from backend.models import demo_document
from backend.penb_assessment_models import Assessment
from backend.penb_declared_profiles import Profile
from backend.penb_requirements import Route
from penb_examples import candidate
from test_penb_assessment import service_fixture


BASIS = dict(title="Authored mechanical reference zone/nominal fan facts",
    edition="2026-10-27, independent source-bound synthetic operands",
    sha256=hashlib.sha256(b"mechanical-reference-independent-source-facts-20261027").hexdigest(),
    locator="Synthetic zone use and mechanical installation facts; no product certificate or approval flag")


def _fact(*, residential=False, purpose="classification", zone="z", nominal=None):
    raw = dict(purpose=purpose, zone_id=zone, residential=residential,
        source_basis={**BASIS, "locator": f"Synthetic documentedzoneuse {zone}; purpose {purpose}"})
    if nominal is not None:
        raw["fan_design"] = dict(nominal_flow_m3_h=nominal, fan_count=2,
            source_basis={**BASIS, "locator": f"Declared actual installed fan nominal flow {nominal}m3/h and twofans; {purpose}"})
    return rv.ReferenceVentilationZoneFacts.model_validate(raw)


@pytest.mark.parametrize("residential,expected_H,expected_net,expected_recovery", [
    (True, 71.4, -1.4178, 0.),
    (False, 53.04, -1.12404, .29376),
])
def test_current_reference_H_and_four_hour_signed_balance_from_decimal_oracle(residential, expected_H, expected_net, expected_recovery):
    model = rv.current_heating_rule(_fact(residential=residential))
    zone = SimpleNamespace(id="z", reference_ventilation_recovery=model, air_capacity_wh_m3k=.34)
    audit = rv.audit_rows([zone])["z"]
    physical = []
    unrecovered_net_kwh = 0.
    for q, air, outdoor in [(180., 22., 5.), (180., 24., 30.), (0., 22., 0.), (90., 20., 10.)]:
        hour = SimpleNamespace(airflow_m3_h=q+30, reference_ventilation_airflow_m3_h=q, temperature_c=outdoor)
        original = hour.airflow_m3_h
        reduction, rhs = rv.adjustment(zone, hour, previous_air_c=-999)
        assert rhs == 0
        assert hour.airflow_m3_h == original  # physical flow is never reduced
        if q == 180:
            assert original * .34 - reduction == pytest.approx(expected_H)
        physical.append(original)
        rv.accumulate(audit, zone, hour, previous_air_c=-999, current_air_c=air)
        unrecovered_net_kwh += 30 * .34 * (outdoor - air) / 1000
    assert physical == [210., 210., 30., 120.]
    # This named audit field intentionally covers the eligible stream only;
    # infiltration stays in the ordinary physical ventilation balance.
    assert unrecovered_net_kwh == pytest.approx(-.4386)
    assert audit["eligible_ventilation_net_heat_kwh"] + unrecovered_net_kwh == pytest.approx(expected_net)
    assert audit["recovered_heat_kwh"] == pytest.approx(expected_recovery)
    assert audit["eligible_annual_volume_m3"] == 450
    assert audit["physical_outdoor_annual_volume_m3"] == 570
    assert audit["infiltration_recovered"] is False
    assert audit["hourly_heating_power_gate"] is False


@pytest.mark.parametrize("previous", [-1000., 18., 1000.])
def test_current_coefficient_never_uses_previous_air_or_a_heating_power_gate(previous):
    model = rv.current_heating_rule(_fact())
    zone = SimpleNamespace(reference_ventilation_recovery=model, air_capacity_wh_m3k=.34)
    hour = SimpleNamespace(reference_ventilation_airflow_m3_h=180., temperature_c=5.)
    assert rv.adjustment(zone, hour, previous) == pytest.approx((18.36, 0.))


def test_legacy_previous_air_convention_is_preserved_and_not_claimed_as_current_coefficient():
    legacy = rv.prescribed_rule(residential=False)
    zone = SimpleNamespace(reference_ventilation_recovery=legacy, air_capacity_wh_m3k=.34)
    hour = SimpleNamespace(reference_ventilation_airflow_m3_h=180., temperature_c=5.)
    reduction, forcing = rv.adjustment(zone, hour, 18.)
    assert reduction == 0
    assert forcing == pytest.approx(238.68)
    assert 71.4 * (5 - 22) + forcing == pytest.approx(-975.12)
    assert legacy.coefficient_evidence is None
    assert legacy.extract_temperature_basis == "previous_hour_air"
    assert "vendor_method_locator" in rv.method_attribution(legacy)


@pytest.mark.parametrize("change", ["efficiency", "lag", "source"])
def test_current_source_contract_cannot_be_relabelled_to_an_arbitrary_operator(change):
    raw = rv.current_heating_rule(_fact()).model_dump(mode="json")
    if change == "efficiency": raw["sensible_efficiency"] = .7
    if change == "lag": raw["extract_temperature_basis"] = "previous_hour_air"
    if change == "source": raw["source_basis"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        rv.AnnualHeatingReferenceRecovery.model_validate(raw)


def _ledger(*, nominal=360., mechanical=True, declared=True):
    cfg, services, thermal = service_fixture()
    cfg.zones = {"z": ZoneUse(profile_id="Obyt2", residential=False,
                             mechanical_ventilation=mechanical, fan_count=2)}
    cfg.reference_ventilation_convention = rv.CurrentHeatingReferenceConvention(
        method=rv.CURRENT_METHOD,
        references={p: {"z": _fact(purpose=p, nominal=nominal if declared else None)}
                    for p in ["classification", "requirement"]})
    services["zones"]["z"].update(mechanical_flow_m3_h=[180.] * 8760,
        residential=False, mechanical_ventilation=mechanical, fan_sfp_ws_m3=800.,
        outdoor_flow_m3_h=[180.] * 8760, infiltration_flow_m3_h=30.)
    return cfg, services, thermal


def test_reference_nominal_rating_is_documented_not_replaced_by_profile_peak():
    cfg, service, thermal = _ledger()
    before = deepcopy(service)
    result = systems.calculate(thermal, service, cfg, reference=True, reference_purpose="classification")
    # q/qnom=.5; polynomial=.5426875; onefanSFP814.03125Ws/m³.
    # Twofans power81.403125W; 8760hours =>713.091375kWh (oneWh-to-kWh conversion).
    assert result["end_uses"]["ventilation"] == pytest.approx(713.091375)
    assert result["carrier_end_uses_kwh"]["electricity"]["ventilation"] == pytest.approx(713.091375)
    assert service == before
    row = result["reference_ventilation_fan_audit"]["z"]
    assert row["nominal_flow_m3_h"] == 360
    assert row["profile_peak_flow_m3_h"] == 180
    assert row["fan_count"] == 2
    assert row["normalization_basis"] == "source_declared_nominal_flow"
    assert row["source_basis"] == cfg.reference_ventilation_convention.references["classification"]["z"].fan_design.source_basis.model_dump(mode="json")
    assert row["physical_hourly_flow_changed"] is False
    assert row["complete_method_verified"] is False


def test_reference_purposes_use_their_own_source_and_rating_even_when_peak_is_identical():
    cfg, service, thermal = _ledger()
    cfg.reference_ventilation_convention.references["requirement"]["z"] = _fact(purpose="requirement", nominal=180.)
    classification = systems.calculate(thermal, service, cfg, reference=True, reference_purpose="classification")
    requirement = systems.calculate(thermal, service, cfg, reference=True, reference_purpose="requirement")
    assert classification["end_uses"]["ventilation"] == pytest.approx(713.091375)
    assert requirement["end_uses"]["ventilation"] == pytest.approx(1314.)
    assert classification["reference_ventilation_fan_audit"]["z"]["purpose"] == "classification"
    assert requirement["reference_ventilation_fan_audit"]["z"]["purpose"] == "requirement"


def test_undeclared_legacy_profile_max_rating_stays_numerically_legacy_but_unverified():
    cfg, service, thermal = _ledger(declared=False)
    result = systems.calculate(thermal, service, cfg, reference=True, reference_purpose="classification")
    assert result["end_uses"]["ventilation"] == pytest.approx(1314.)
    row = result["reference_ventilation_fan_audit"]["z"]
    assert row["normalization_basis"] == "legacy_profile_max_not_source_verified"
    assert row["source_basis"] is None


@pytest.mark.parametrize("error", ["missing_purpose", "flow_exceeds_rating", "service_fan_count", "configuration_fan_count", "wrong_zone", "wrong_purpose"])
def test_nominal_reference_fan_source_identity_and_domain_are_not_silently_repaired(error):
    cfg, service, thermal = _ledger()
    purpose = "classification"
    if error == "missing_purpose": purpose = None
    if error == "flow_exceeds_rating": service["zones"]["z"]["mechanical_flow_m3_h"][0] = 361.
    if error == "service_fan_count": service["zones"]["z"]["fan_count"] = 3
    if error == "configuration_fan_count": cfg.zones["z"].fan_count = 3
    if error == "wrong_zone": cfg.reference_ventilation_convention.references["classification"]["z"].zone_id = "other"
    if error == "wrong_purpose": cfg.reference_ventilation_convention.references["classification"]["z"].purpose = "requirement"
    with pytest.raises((ValueError, KeyError)):
        systems.calculate(thermal, service, cfg, reference=True, reference_purpose=purpose)


@pytest.mark.parametrize("bad", [True, "360", 0., -1., float("nan"), float("inf")])
def test_reference_nominal_flow_is_explicit_finite_strict_positive_data(bad):
    with pytest.raises(ValueError):
        rv.ReferenceFanDesign(nominal_flow_m3_h=bad, fan_count=2, source_basis=BASIS)


def test_reference_nominal_fan_does_not_create_mechanical_equipment_in_a_naturally_ventilated_zone():
    cfg, _, _ = _ledger(mechanical=False)
    with pytest.raises(ValueError):
        rv.validate_configuration(cfg)


def _reporting_only_document(flow):
    return DocumentData(source_basis=BASIS, municipality="Synthetic", municipality_part="",
        street="Test", house_number="1", cadastral_territory="Synthetic", parcel_numbers=["TEST"],
        predominant_use="Synthetic", construction_period="2026", building_heritage_protected=False,
        territory_heritage_protected=False, building_description="Synthetic reporting-only test data",
        external_conditioned_volume_m3=216., zone_reference_areas_m2={"z": 80.},
        part_of_project_documentation=False,
        equipment_metadata=dict(ventilation={"z": dict(nominal_flow_m3_h=flow, source_basis=BASIS)}))


def test_reporting_only_G_nameplate_cannot_become_an_implicit_reference_SFP_operand():
    cfg, service, thermal = _ledger()
    cfg.document_data = _reporting_only_document(999.)
    result = systems.calculate(thermal, service, cfg, reference=True, reference_purpose="classification")
    assert result["reference_ventilation_fan_audit"]["z"]["nominal_flow_m3_h"] == 360
    assert result["end_uses"]["ventilation"] == pytest.approx(713.091375)
    assert cfg.document_data.equipment_metadata.ventilation["z"].nominal_flow_m3_h == 999


@lru_cache(maxsize=4)
def _compiled_fixture(residential=False, sale=False, cooling=False):
    """Actual typed compiler/reference builder; no thermal calculation.

    An authored alternating profile makes an annual-total-only fan replay
    insufficient. A large actual scalar recovery intentionally differs from
    the legal reference coefficient and must never be inherited.
    """
    doc = demo_document("Synthetic-mechanical-H-reference")
    doc.rooms = doc.rooms[:1]
    cfg = candidate(doc)
    cfg.include_gain_attribution = False
    cfg.include_sensitivity = False
    cfg.hot_water.enabled = False
    cfg.requirement_route = Route(method="CZ264:2024-explicit-requirement-route",
        source_basis=BASIS, exemptions_claimed=False,
        purpose="existing_sale_or_rent" if sale else "new_building_from_2022")
    cfg.requirement_reference_regime = None if sale else "nzeb_2022"
    hours = []
    for i in range(8760):
        date = datetime(2001, 1, 1) + timedelta(hours=i)
        hours.append(dict(month=date.month, day=date.day, hour_ending=date.hour + 1,
            heating_c=20., cooling_c=26. if cooling else None, air_changes_h=[1., .5, 1., 0.][i % 4],
            people_sensible_w_m2=0., equipment_w_m2=0., lighting_usage=0., illuminance_lx=0.))
    for zid, use in cfg.zones.items():
        use.residential = residential
        use.mechanical_ventilation = True
        use.cooling_enabled = cooling
        use.heating_enabled = True
        use.heat_recovery_efficiency = .91
        use.infiltration_air_changes = .1
        use.fan_count = 2
        use.fan_sfp_ws_m3 = 800.
        use.profile_id = "DECLARED:mechanical-current-reference"
        use.declared_profile = Profile(id=use.profile_id, label="Authored reference input transport test",
            purpose="controlled_validation", source_basis=BASIS, design_occupancy_m2_unit=40., hours=hours)
    purposes = ["classification"] if sale else ["classification", "requirement"]
    cfg.reference_ventilation_convention = rv.CurrentHeatingReferenceConvention(method=rv.CURRENT_METHOD,
        references={purpose: {zid: _fact(residential=residential, purpose=purpose, zone=zid, nominal=360.)
                    for zid in cfg.zones} for purpose in purposes})
    cfg = Assessment.model_validate(cfg.model_dump(mode="json"))
    compiled = adapter.compile_project(doc, cfg)
    plan = calc.reference_plan(compiled, cfg)
    refs = references_module.build_references(compiled, cfg,
        requirement_regime=plan["requirement_regime"] or "nzeb_2022", requirement_applicable=plan["requirement_applicable"])
    return doc, cfg, compiled, refs


def _fresh_fixture(residential=False, sale=False, cooling=False):
    doc, cfg, compiled, refs = _compiled_fixture(residential, sale, cooling)
    return doc.model_copy(deep=True), cfg.model_copy(deep=True), deepcopy(compiled), deepcopy(refs)


@lru_cache(maxsize=2)
def _synthetic_bound_results(residential=False):
    """Exercise result/fan-ledger binding without claiming thermal prediction.

    The thermal rows are explicitly authored zeros, not a solved building;
    their identity is tested while actual thermal-method acceptance remains
    outside the reference operator/fan proof.
    """
    _, cfg, compiled, refs = _fresh_fixture(residential)
    result = {}
    cases = [("actual", compiled["actual"], False, None)] + [
        (role, refs[purpose]["case"], True, purpose) for purpose, role in
        [("classification", "reference"), ("requirement", "reference_requirement")]]
    for role, case, is_reference, purpose in cases:
        ids = [z.id for z in case.zones]
        thermal = dict(input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
            warmup_hours=744, hours_calculated=8760,
            hourly=[dict(zones={z: dict(power_w=0., air_temperature_c=20.) for z in ids}) for _ in range(8760)])
        ledger = systems.calculate(thermal, compiled["services"], cfg,
            reference=is_reference, reference_purpose=purpose)
        result[role] = dict(physical_input=case, thermal=thermal, systems=ledger)
    return result


@pytest.mark.parametrize("residential", [True, False])
def test_fresh_mechanical_H_only_source_operator_and_design_fan_inputs_are_accepted_without_whole_method_promotion(residential):
    _, cfg, compiled, refs = _fresh_fixture(residential)
    cfg_before = cfg.model_dump(mode="json")
    physical_before = compiled["actual"].model_dump(mode="json")
    review = accept.evaluate(cfg, compiled, refs)
    assert review["status"] == "verified_component_for_declared_scope", review["reasons"]
    assert review["phase"] == "inputs_and_operator_only"
    assert review["reference_operator_verified"] is True
    assert review["reference_fans_verified"] is True
    assert review["fan_results_checked"] is False
    assert review["whole_reference_accepted"] is False
    assert review["can_issue"] is False
    assert review["required_purposes"] == ["classification", "requirement"]
    assert cfg.model_dump(mode="json") == cfg_before
    assert compiled["actual"].model_dump(mode="json") == physical_before
    hashes = []
    for purpose, role in [("classification", "reference"), ("requirement", "reference_requirement")]:
        z = refs[purpose]["case"].zones[0]
        zid = z.id
        model = z.reference_ventilation_recovery
        assert model.sensible_efficiency == (0 if residential else .3)
        assert model.extract_temperature_basis == "current_air"
        assert model.coefficient_evidence.purpose == purpose
        assert model.sensible_efficiency != cfg.zones[zid].heat_recovery_efficiency
        assert z.passive_balanced_heat_recovery is None
        assert z.ventilation_supply_profile is None
        service = compiled["services"]["zones"][zid]
        assert all(h.airflow_m3_h == service["outdoor_flow_m3_h"][(i-744) % 8760] + service["infiltration_flow_m3_h"]
                   for i, h in enumerate(z.hours))
        observed = review["observations_by_role"][role]["zones"][zid]
        assert observed["current_H_efficiency"] == (0 if residential else .3)
        assert observed["infiltration_recovered"] is False
        assert observed["fan_result_checked"] is False
        hashes.append(observed["coefficient_contract_sha256"])
    assert hashes[0] != hashes[1]


def test_sale_route_does_not_require_an_unused_requirement_operator_or_result():
    _, cfg, compiled, refs = _fresh_fixture(False, True)
    assert refs["requirement"] is None
    review = accept.evaluate(cfg, compiled, refs)
    assert review["status"] == "verified_component_for_declared_scope", review["reasons"]
    assert review["required_purposes"] == ["classification"]
    assert "reference_requirement" not in review["observations_by_role"]
    assert review["unused_requirement_reference_required"] is False


@pytest.mark.parametrize("residential", [True, False])
def test_result_phase_checks_current_operator_identity_and_independent_fan_ledger_only(residential):
    _, cfg, compiled, refs = _fresh_fixture(residential)
    # This is a source/result identity + fan-arithmetic test, not a physical thermal solve.
    review = accept.evaluate(cfg, compiled, refs, deepcopy(_synthetic_bound_results(residential)))
    assert review["status"] == "verified_component_for_declared_scope", review["reasons"]
    assert review["phase"] == "results"
    assert review["fan_results_checked"] is True
    assert review["observations_by_role"]["actual"]["actual_AHU_method_accepted_by_this_review"] is False
    assert review["whole_reference_accepted"] is False
    for role in ["reference", "reference_requirement"]:
        assert review["observations_by_role"][role]["zones"][next(iter(cfg.zones))]["fan_result_checked"] is True


@pytest.mark.parametrize("mutation", ["missing_purpose", "wrong_typology", "changed_fan_rating", "missing_nominal_source", "recovered_infiltration", "changed_climate", "changed_clock", "bool_clock", "float_clock", "bool_actual_clock", "float_warmup", "changed_iso_air_coefficient"])
def test_stale_or_incomplete_reference_input_context_cannot_be_replaced_by_cached_approval(mutation):
    _, cfg, compiled, refs = _fresh_fixture()
    zid = next(iter(cfg.zones))
    z = refs["classification"]["case"].zones[0]
    if mutation == "missing_purpose": refs.pop("requirement")
    if mutation == "wrong_typology": cfg.reference_ventilation_convention.references["classification"][zid].residential = True
    if mutation == "changed_fan_rating": cfg.reference_ventilation_convention.references["classification"][zid].fan_design.nominal_flow_m3_h = 400.
    if mutation == "missing_nominal_source": cfg.reference_ventilation_convention.references["classification"][zid].fan_design = None
    if mutation == "recovered_infiltration": z.hours[744].reference_ventilation_airflow_m3_h += compiled["services"]["zones"][zid]["infiltration_flow_m3_h"]
    if mutation == "changed_climate": z.hours[744].temperature_c += 1
    if mutation == "changed_clock": z.hours[744].hour_ending = 2
    if mutation == "bool_clock": z.hours[744].hour_ending = True
    if mutation == "float_clock": z.hours[744].hour_ending = 1.0
    if mutation == "bool_actual_clock": compiled["actual"].zones[0].hours[744].month = True
    if mutation == "float_warmup": z.warmup_hours = 744.0
    if mutation == "changed_iso_air_coefficient": compiled["actual"].zones[0].air_capacity_wh_m3k = .33
    compiled["reference_ventilation_accepted"] = True
    compiled["current_H_coefficient_source_reviewed"] = True
    review = accept.evaluate(cfg, compiled, refs)
    assert review["status"] != "verified_component_for_declared_scope", (mutation, review)


@pytest.mark.parametrize("mutation", ["thermal_hash", "physical_operator", "purpose_swap", "fan_basis", "hourly_swap_same_total", "bool_system_hour", "missing_system_hour", "wrong_carrier", "annual_total_only"])
def test_stale_results_and_equal_annual_but_wrong_hourly_ledgers_fail_closed(mutation):
    _, cfg, compiled, refs = _fresh_fixture()
    cases = deepcopy(_synthetic_bound_results())
    row = cases["reference"]
    zid = next(iter(cfg.zones))
    if mutation == "thermal_hash": row["thermal"]["input_sha256"] = "0" * 64
    if mutation == "physical_operator": row["physical_input"].zones[0].hours[744].temperature_c += 1
    if mutation == "purpose_swap": row["physical_input"] = cases["reference_requirement"]["physical_input"]
    if mutation == "fan_basis": row["systems"]["reference_ventilation_fan_audit"][zid]["source_basis"]["sha256"] = "0" * 64
    if mutation == "hourly_swap_same_total":
        hours = row["systems"]["hourly"]
        hours[0]["ventilation_kwh"], hours[1]["ventilation_kwh"] = hours[1]["ventilation_kwh"], hours[0]["ventilation_kwh"]
    if mutation == "bool_system_hour": row["systems"]["hourly"][0]["hour_of_year"] = True
    if mutation == "missing_system_hour": row["systems"]["hourly"].pop()
    if mutation == "wrong_carrier": row["systems"]["carrier_end_uses_kwh"]["gas"]["ventilation"] = 1.
    if mutation == "annual_total_only": row["systems"]["end_uses"]["ventilation"] += 1.
    review = accept.evaluate(cfg, compiled, refs, cases)
    assert review["status"] != "verified_component_for_declared_scope", (mutation, review)


def test_same_installed_fan_cannot_have_conflicting_purpose_nameplates_or_conflicting_report_G():
    _, cfg, compiled, refs = _fresh_fixture()
    zid = next(iter(cfg.zones))
    cfg.reference_ventilation_convention.references["requirement"][zid].fan_design.nominal_flow_m3_h = 180.
    review = accept.evaluate(cfg, compiled, refs)
    assert review["status"] != "verified_component_for_declared_scope"
    assert any(r["code"] == "cross_purpose_physical_fan_conflict" for r in review["reasons"])
    _, cfg, compiled, refs = _fresh_fixture()
    data = _reporting_only_document(999.).model_dump(mode="json")
    data["zone_reference_areas_m2"] = {zid: 80.}
    data["equipment_metadata"]["ventilation"] = {zid: data["equipment_metadata"]["ventilation"].pop("z")}
    cfg.document_data = DocumentData.model_validate(data)
    review = accept.evaluate(cfg, compiled, refs)
    assert review["status"] != "verified_component_for_declared_scope"
    assert any(r["code"] == "report_G_nominal_fan_conflict" for r in review["reasons"])


@pytest.mark.parametrize("residential", [True, False])
def test_scope_accepts_only_fresh_reference_rows_and_keeps_actual_mechanical_methods_separate(residential):
    from backend.penb_verification_scope import report
    _, cfg, compiled, _ = _fresh_fixture(residential)
    review = report(cfg, compiled)
    components = {r["id"]: r for r in review["components"]}
    assert components["reference_ventilation"]["status"] == "verified_component_for_declared_scope"
    assert components["reference_ventilation_fans"]["status"] == "verified_component_for_declared_scope"
    assert components["mechanical_ventilation"]["status"] != "verified_component_for_declared_scope"
    assert review["reference_ventilation_acceptance"]["fan_results_checked"] is False
    assert review["calculation_methods_accepted"] is False
    assert review["can_issue"] is False


def test_scope_sale_classification_uses_nzeb_fallback_without_inventing_requirement_context():
    from backend.penb_verification_scope import report
    _, cfg, compiled, _ = _fresh_fixture(False, True)
    review = report(cfg, compiled)
    proof = review["reference_ventilation_acceptance"]
    assert proof["status"] == "verified_component_for_declared_scope", proof["reasons"]
    assert proof["required_purposes"] == ["classification"]
    assert "reference_requirement" not in proof["observations_by_role"]


def test_natural_reference_is_not_promoted_by_the_new_mechanical_interpretation():
    doc, cfg, _, _ = _fresh_fixture()
    zid = next(iter(cfg.zones))
    cfg.zones[zid].mechanical_ventilation = False
    for facts in cfg.reference_ventilation_convention.references.values():
        facts[zid].fan_design = None
    compiled = adapter.compile_project(doc, cfg)
    refs = references_module.build_references(compiled, cfg,
        requirement_regime="nzeb_2022", requirement_applicable=True)
    proof = accept.evaluate(cfg, compiled, refs)
    assert proof["status"] == "method_evidence_missing"
    assert any(r["code"] == "natural_ventilation_outside_scope" for r in proof["reasons"])


def test_an_active_reference_cooling_branch_cannot_be_accepted_as_the_selected_H_only_method():
    _, cfg, compiled, refs = _fresh_fixture()
    z = refs["classification"]["case"].zones[0]
    z.cooling_capacity_w = 1000.
    z.hours[744].cooling_enabled = True
    proof = accept.evaluate(cfg, compiled, refs)
    assert proof["status"] != "verified_component_for_declared_scope"


def test_direct_outdoor_residential_reference_checks_ventilation_even_during_cooling():
    from backend import epb_building

    _, cfg, compiled, refs = _fresh_fixture(residential=True, cooling=True)
    cases = {}
    for role, purpose in [('actual', None), ('reference', 'classification'),
                          ('reference_requirement', 'requirement')]:
        case = refs[purpose]['case'] if purpose else compiled['actual']
        thermal = epb_building.calculate(case, include_hourly=True)
        ledger = systems.calculate(thermal, compiled['services'], cfg,
            reference=purpose is not None, reference_purpose=purpose)
        cases[role] = dict(physical_input=case, thermal=thermal, systems=ledger)
    proof = accept.evaluate(cfg, compiled, refs, cases)
    assert proof['status'] == 'verified_component_for_declared_scope', proof['reasons']
    assert proof['scope'] == accept.RESIDENTIAL_HC_SCOPE
    for role in ('reference', 'reference_requirement'):
        cooling = proof['observations_by_role'][role]['residential_cooling']
        assert cooling['hours_checked'] == 8760
        assert cooling['physical_cooling_hours'] > 0
        assert cooling['delivered_cooling_kwh'] == 0.
    cases['reference']['systems']['hourly'][0]['cooling_kwh'] = .1
    corrupted = accept.evaluate(cfg, compiled, refs, cases)
    assert corrupted['reasons'][0]['code'] == 'residential_cooling_hourly_boundary'

