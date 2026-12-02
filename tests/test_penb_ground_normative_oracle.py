"""Additional mathematical discriminators; not new ISO7.2 annual test cases.

No competing whole/face F.2 interpretation is made normative by these tests.
"""
import copy
import gzip
import importlib.util
import json
import math
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location("ground_normative_oracle",ROOT/"scripts/audit_penb_ground_normative_oracle.py")
oracle=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(oracle)
EPS=math.ulp(1.)


@pytest.fixture(scope="module")
def raw():
    path=next((ROOT/"artifacts/penb-ground-final-2026-10-26/full004/data/penb-assessments").glob("*/*/actual-physical-input.json.gz"))
    return json.loads(gzip.decompress(path.read_bytes()))["zones"][0]["ground"]


@pytest.fixture(autouse=True)
def forbid_annual(monkeypatch):
    from backend import epb_building,epb_research,penb_hourly
    def forbidden(*args,**kwargs):
        raise AssertionError("These source-pending discriminators must never execute an annual solver")
    for module in (epb_building,epb_research,penb_hourly):
        monkeypatch.setattr(module,"calculate",forbidden)


def close(a,b):
    return abs(a-b)<=512*EPS*max(1.,abs(a),abs(b))


def test_independent_static_oracle_matches_saved_physical_basement_not_vendor_Q(raw):
    from backend.penb_ground_basement import Basement,calculate
    expected=oracle.closed_basement(raw)
    actual=calculate(Basement.model_validate(raw))
    assert close(expected["whole_H_w_k"],actual["heated_steady_coefficient_w_k"])
    assert close(expected["whole_Ueff_w_m2k"],actual["heated_effective_u_w_m2k"])
    assert close(expected["roles"]["floor"]["U_w_m2k"],actual["basement_floor_u_w_m2k"])
    assert close(expected["roles"]["wall"]["U_w_m2k"],actual["basement_wall_u_w_m2k"])
    for a,b in zip(expected["whole_monthly_C4_W"],actual["monthly"]):
        assert close(a,b["heat_flow_w"])
    assert expected["F2_mapping_normatively_selected"] is None


def test_whole_Af_and_combined_area_F2_denominators_are_not_interchangeable(raw):
    result=oracle.closed_basement(raw)
    ratio=result["Acombined_m2"]/result["Af_m2"]
    assert ratio==1.675
    for i in range(12):
        ti=raw["monthly_internal_temperatures_c"][i]
        af=ti-result["whole_F2_if_A_is_Af_c"][i]
        combined=ti-result["common_boundary_if_denominator_is_whole_H_c"][i]
        assert close(af,ratio*combined)
        assert not close(af,combined)


def test_single_floor_port_whole_F2_is_algebraically_closed_without_a_second_wall_path(raw):
    result=oracle.closed_basement(raw)
    port_h=result["Af_m2"]*result["whole_Ueff_w_m2k"]
    for i,(ti,tv) in enumerate(zip(raw["monthly_internal_temperatures_c"],result["whole_F2_if_A_is_Af_c"])):
        assert close(port_h*(ti-tv),result["whole_monthly_C4_W"][i])
    # A virtual boundary need not be a measured soil or outdoor temperature;
    # choosing this port's physical mass mapping still requires source review.
    assert result["F2_mapping_normatively_selected"] is None


def test_H_weighted_face_boundaries_equal_common_boundary_but_not_each_other(raw):
    result=oracle.closed_basement(raw);f,w=result["roles"]["floor"],result["roles"]["wall"]
    distinct=0
    for i in range(12):
        weighted=(f["H_w_k"]*f["per_face_F2_temperature_c"][i]+w["H_w_k"]*w["per_face_F2_temperature_c"][i])/result["whole_H_w_k"]
        assert close(weighted,result["common_boundary_if_denominator_is_whole_H_c"][i])
        distinct+=not close(f["per_face_F2_temperature_c"][i],w["per_face_F2_temperature_c"][i])
    assert distinct>0  # Additivity does not establish a single common boundary.


@pytest.mark.parametrize("perturbation",[-10.,-1.,1.,10.])
def test_aggregate_checks_admit_alternative_face_F2_with_identical_whole_invariants(raw,perturbation):
    result=oracle.closed_basement(raw);witness=oracle.allocation_ambiguity(result,perturbation)
    floor,wall=result["roles"]["floor"],result["roles"]["wall"]
    for qf,qw in zip(floor["monthly_C4_W"],wall["monthly_C4_W"]):
        assert close((qf+perturbation)+(qw-perturbation),qf+qw)
    assert witness["whole_C4_change_W"]==witness["whole_H_change_W_K"]==witness["capacity_change_J_K"]==0
    assert witness["floor_F2_temperature_change_K"]!=0
    assert witness["wall_F2_temperature_change_K"]!=0
    assert not witness["perturbation_is_proposed_production_input"]


@pytest.mark.parametrize("margin,active",[(1e-5,False),(0.,False),(-1e-5,True)])
def test_scalar_reference_floor_boundary_is_explicit_at_both_sides_of_threshold(margin,active):
    # Explicit decimal source value at the exact threshold; computing this as
    # chained binary64 .315*15/35 instead yields .13499999999999998.
    threshold=.135
    observed=oracle.floor_minimum(80.,threshold+margin,.315,20.,-15.)
    assert observed["active"] is active
    assert observed["buried_wall_minimum_W_K"]==0
    assert not observed["hourly_transformation_proven_by_scalar"]
    assert close(observed["minimum_floor_H_W_K"],10.8)


def test_actual_BGFINAL_reference_is_inactive_but_large_same_physical_type_can_activate(raw):
    ref=copy.deepcopy(raw)
    ref["floor_resistance_m2k_w"]=1/.315-.17
    ref["wall_resistance_m2k_w"]=1/.315-.13
    small=oracle.closed_basement(ref)
    assert not oracle.floor_minimum(80.,small["roles"]["floor"]["U_w_m2k"],.315,20.,-15.)["active"]
    ref.update(area_m2=8000.,exposed_perimeter_m=360.)
    large=oracle.closed_basement(ref)
    assert oracle.floor_minimum(8000.,large["roles"]["floor"]["U_w_m2k"],.315,20.,-15.)["active"]


@pytest.mark.parametrize("field",["area_m2","exposed_perimeter_m","basement_depth_m","ground_conductivity_w_mk","ground_volumetric_capacity_j_m3k"])
def test_nonfinite_source_operands_do_not_produce_an_oracle_result(raw,field):
    damaged=copy.deepcopy(raw);damaged[field]=float("nan")
    with pytest.raises(ValueError):oracle.closed_basement(damaged)


def test_incomplete_month_calendar_is_not_substituted_or_interpolated(raw):
    damaged=copy.deepcopy(raw);damaged["monthly_external_temperatures_c"].pop()
    with pytest.raises(ValueError):oracle.closed_basement(damaged)


def test_oracle_inspection_never_mutates_source_data(raw):
    before=copy.deepcopy(raw);oracle.closed_basement(raw)
    assert before==raw


def test_new_availability_or_complete_reading_label_does_not_approve_implementation(monkeypatch):
    from backend import penb_standards_review as registry
    new=copy.deepcopy(registry.REVIEWS)
    new["TEST-NEW-PAID"]={"pages":52,"scope":"complete_text","locators":["test-only access observation"],"findings":[]}
    monkeypatch.setattr(registry,"REVIEWS",new)
    row=registry.review("TEST-NEW-PAID")
    assert row["full_text_available_online"]
    assert not row["complete_text_reviewed"]
    assert not row["complete_czech_choices_verified"]
    assert not row["implementation_validated"]
    assert registry.summary()["full_standard_implementations_verified"]==0
    assert not registry.summary()["complete_applicable_set_verified"]


def test_selected_ground_review_remains_distinct_from_complete_normative_implementation():
    from backend import penb_standards_review as registry
    row=registry.review("508211")
    assert row["scope"]=="selected_clauses"
    assert not row["implementation_validated"]
    assert not row["complete_czech_choices_verified"]
