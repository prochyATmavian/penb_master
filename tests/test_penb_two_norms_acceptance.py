"""Independent scalar contracts for the two newly supplied standards.

These tests exercise current public production functions without running an
annual solver. The selected scalar convention follows the directly read
ČSN730540-4 H.1/H.2 and ISO13789§9.2 characterization route. The original
annual ground inputs remain separate from scalar characterization.
"""
import copy
import hashlib
import json
import math
from pathlib import Path

import pytest

from backend import (
    epb_building,
    epb_research,
    penb_assessment_calc as calc,
    penb_ground_basement,
    penb_hourly,
    penb_project_adapter,
    penb_reference_calculation,
)
from backend.models import Document
from backend.penb_assessment_models import Assessment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "artifacts/penb-ground-final-2026-10-26/fixture002"


def _digest(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _heated_ground_closed_form(g, conductivity):
    """Independent ISO13370 steady terms; no production ground helper used."""
    area, perimeter, depth = g.area_m2, g.exposed_perimeter_m, g.basement_depth_m
    width = 2 * area / perimeter
    df = g.wall_thickness_m + conductivity * (
        g.interior_surface_resistance_m2k_w
        + g.floor_resistance_m2k_w
        + g.exterior_surface_resistance_m2k_w
    )
    dw = conductivity * (
        g.wall_interior_surface_resistance_m2k_w
        + g.wall_resistance_m2k_w
        + g.wall_exterior_surface_resistance_m2k_w
    )
    d = df + depth / 2
    uf = (
        2 * conductivity / (math.pi * width + d) * math.log1p(math.pi * width / d)
        if d < width
        else conductivity / (0.457 * width + d)
    )
    wall_df = min(df, dw)
    uw = (
        2 * conductivity / (math.pi * depth)
        * (1 + 0.5 * wall_df / (wall_df + depth)) * math.log1p(depth / dw)
        if depth
        else 3 * conductivity / (math.pi * dw)
    )
    return dict(
        floor_u=uf,
        wall_u=uw,
        floor_h=area * uf,
        wall_h=depth * perimeter * uw,
        total_h=area * uf + depth * perimeter * uw + perimeter * g.perimeter_bridge_w_mk,
    )


@pytest.fixture(autouse=True)
def forbid_annual_calculation(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Two-norm scalar acceptance must not execute an annual solver")
    for module in (epb_building, epb_research, penb_hourly):
        monkeypatch.setattr(module, "calculate", forbidden)


@pytest.fixture(scope="module")
def current_context():
    document = Document.model_validate_json((FIXTURE / "document.json").read_text())
    configuration = Assessment.model_validate_json((FIXTURE / "configuration.json").read_text())
    compiled = penb_project_adapter.compile_project(document, configuration)
    plan = calc.reference_plan(compiled, configuration)
    references = penb_reference_calculation.build_references(
        compiled, configuration,
        requirement_regime=plan["requirement_regime"],
        requirement_applicable=plan["requirement_applicable"],
        selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts,
    )
    return configuration, compiled, references


def _selected(current_context, purpose):
    cfg, compiled, references = current_context
    if purpose == "actual":
        return cfg, compiled, compiled["actual"], None, cfg.thermal_bridge_delta_u
    ref = references[purpose]
    return cfg, compiled, ref["case"], ref["limits"], ref["audit"]["parameters"]["thermal_bridge_delta_u_w_m2k"]


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
def test_scalar_call_does_not_mutate_any_annual_physical_operand(current_context, purpose):
    cfg, compiled, case, limits, delta = _selected(current_context, purpose)
    before = (_digest(cfg), _digest(case), _digest(compiled["actual"]), _digest(compiled["envelope"]))
    result = calc.envelope_indicator(
        compiled, case, configuration=cfg,
        reference_u=limits, reference_bridge_delta_u=delta,
    )
    after = (_digest(cfg), _digest(case), _digest(compiled["actual"]), _digest(compiled["envelope"]))
    assert before == after
    assert len(case.zones[0].hours) == 9504
    assert case.zones[0].ground.ground_conductivity_w_mk == 1.5
    assert result["can_issue"] is False


@pytest.mark.parametrize("conductivity", [1.0, 1.5, 2.0])
def test_basement_steady_h_is_additive_once_for_declared_conductivity(current_context, conductivity):
    cfg, _, _ = current_context
    raw = cfg.ground_basements["Z1"].model_dump(mode="json")
    raw["ground_conductivity_w_mk"] = conductivity
    # Recalculate a derived auxiliary only in a local test copy; the actual
    # annual model's penetration depth and other physical operands stay intact.
    raw["periodic_penetration_depth_m"] = None
    ground = penb_ground_basement.Basement.model_validate(raw)
    before = _digest(cfg)
    expected = _heated_ground_closed_form(ground, conductivity)
    observed = penb_ground_basement.calculate(ground)
    assert observed["basement_floor_u_w_m2k"] == pytest.approx(expected["floor_u"], rel=0, abs=1e-13)
    assert observed["basement_wall_u_w_m2k"] == pytest.approx(expected["wall_u"], rel=0, abs=1e-13)
    assert observed["steady_coefficient_w_k"] == pytest.approx(expected["total_h"], rel=0, abs=1e-11)
    assert observed["heated_effective_u_w_m2k"] * (ground.area_m2 + ground.basement_depth_m * ground.exposed_perimeter_m) == pytest.approx(expected["total_h"], rel=0, abs=1e-11)
    assert _digest(cfg) == before


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
def test_scalar_bridge_is_added_once_over_included_envelope_area(current_context, purpose):
    cfg, compiled, case, limits, delta = _selected(current_context, purpose)
    result = calc.envelope_indicator(compiled, case, configuration=cfg, reference_u=limits, reference_bridge_delta_u=delta)
    rows = result["elements"]
    area = math.fsum(row["area_m2"] for row in rows if row["included_in_area"])
    h_conduction = math.fsum(row["htr_w_k"] for row in rows)
    assert result["area_m2"] == pytest.approx(area, rel=0, abs=1e-11)
    assert result["thermal_bridges_w_k"] == pytest.approx(area * delta, rel=0, abs=1e-12)
    assert result["htr_w_k"] == pytest.approx(h_conduction + area * delta, rel=0, abs=1e-11)
    assert result["mean_u_w_m2k"] == pytest.approx((h_conduction + area * delta) / area, rel=0, abs=1e-13)


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
def test_reference_design_minimum_is_floor_only_and_has_no_annual_side_effect(current_context, purpose):
    cfg, compiled, case, limits, delta = _selected(current_context, purpose)
    before = _digest(case)
    result = calc.envelope_indicator(compiled, case, configuration=cfg, reference_u=limits, reference_bridge_delta_u=delta)
    physical = {s.id: s for z in case.zones for s in z.surfaces}
    for row in result["elements"]:
        expected = 0.0
        if limits is not None and row["boundary"] == "Ground" and physical[row["id"]].ground_role == "floor":
            ti = cfg.envelope_design.zone_temperatures_c[row["zone_id"]]
            expected = row["area_m2"] * limits[row["id"]] * (ti - 5) / (ti - cfg.envelope_design.outdoor_temperature_c)
        assert row["minimum_reference_ground_h_w_k"] == pytest.approx(expected, rel=0, abs=1e-11)
        assert row["htr_w_k"] == pytest.approx(max(row["area_m2"] * row["u_assessed_w_m2k"] * row["reduction_b"], expected), rel=0, abs=1e-11)
    assert _digest(case) == before


def test_current_other_building_adiabatic_mapping_excludes_contact_area_and_bridge(current_context):
    """Supported adjacent-building mapping only, not a new general Ha solver."""
    cfg, original, _ = current_context
    compiled = copy.deepcopy(original)
    case = compiled["actual"]
    row = next(e for e in compiled["envelope"] if e["boundary"] == "Outdoors" and e["construction_kind"] == "wall")
    surface = next(s for s in case.zones[0].surfaces if s.id == row["id"])
    row["boundary"] = "Adiabatic"
    surface.boundary = "adiabatic"
    surface.hce_w_m2k = surface.hre_w_m2k = 0.0
    surface.sky_view = surface.solar_absorptance = 0.0
    result = calc.envelope_indicator(compiled, case, configuration=cfg)
    contact = next(e for e in result["elements"] if e["id"] == row["id"])
    assert contact["htr_w_k"] == 0.0
    assert contact["included_in_area"] is False
    expected_area = math.fsum(e["area_m2"] for e in original["envelope"]) - row["area_m2"]
    assert result["area_m2"] == pytest.approx(expected_area, rel=0, abs=1e-11)
    assert result["thermal_bridges_w_k"] == pytest.approx(expected_area * cfg.thermal_bridge_delta_u, rel=0, abs=1e-12)
    assert result["can_issue"] is False


def test_scalar_steady_result_does_not_take_annual_monthly_temperature_as_design(current_context):
    cfg, original, _ = current_context
    compiled = copy.deepcopy(original)
    case = compiled["actual"]
    before = calc.envelope_indicator(compiled, case, configuration=cfg)
    ground = case.zones[0].ground
    ground.external_mean_c += 7.0
    ground.external_amplitude_k += 2.0
    ground.monthly_external_temperatures_c = [t + 7.0 for t in ground.monthly_external_temperatures_c]
    ground.monthly_internal_temperatures_c = [t - 1.0 for t in ground.monthly_internal_temperatures_c]
    after = calc.envelope_indicator(compiled, case, configuration=cfg)
    # Fresh source hashes must describe the changed annual input, but those
    # annual temperatures are not scalar design-temperature operands.
    for key in ["htr_w_k", "htr_constructions_w_k", "area_m2", "mean_u_w_m2k", "thermal_bridges_w_k", "design_conditions"]:
        assert before[key] == after[key]
    assert [r["u_assessed_w_m2k"] for r in before["elements"]] == [r["u_assessed_w_m2k"] for r in after["elements"]]
    assert cfg.envelope_design.zone_temperatures_c["Z1"] == 20.0
    assert cfg.envelope_design.outdoor_temperature_c == -15.0


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
def test_standardized_scalar_matches_independent_lambda2_formula_for_each_purpose(current_context, purpose):
    cfg, compiled, case, limits, delta = _selected(current_context, purpose)
    zone = case.zones[0]
    expected = _heated_ground_closed_form(zone.ground, 2.0)
    expected_h = []
    ti = cfg.envelope_design.zone_temperatures_c[zone.id]
    te = cfg.envelope_design.outdoor_temperature_c
    area = math.fsum(row["area_m2"] for row in compiled["envelope"])
    faces = {s.id: s for s in zone.surfaces}
    for row in compiled["envelope"]:
        surface = faces[row["id"]]
        if row["boundary"] == "Ground":
            u = expected["floor_u"] if surface.ground_role == "floor" else expected["wall_u"]
        else:
            u = limits[row["id"]] if limits else cfg.constructions[row["construction"]].u_w_m2k
        minimum = (
            row["area_m2"] * limits[row["id"]] * (ti - 5) / (ti - te)
            if limits is not None and row["boundary"] == "Ground" and surface.ground_role == "floor"
            else 0.0
        )
        expected_h.append(max(row["area_m2"] * u, minimum))
    h_total = math.fsum(expected_h) + area * delta
    before = _digest(case)
    observed = calc.envelope_indicator(compiled, case, configuration=cfg, reference_u=limits, reference_bridge_delta_u=delta)
    assert observed["htr_w_k"] == pytest.approx(h_total, rel=0, abs=1e-10)
    assert observed["mean_u_w_m2k"] == pytest.approx(h_total / area, rel=0, abs=1e-12)
    assert observed["htr_w_k"] != pytest.approx(
        math.fsum(expected_h) - expected["total_h"]
        + _heated_ground_closed_form(zone.ground, 1.5)["total_h"] + area * delta,
        rel=0, abs=1e-5,
    )
    assert _digest(case) == before
    assert zone.ground.ground_conductivity_w_mk == 1.5


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
def test_legacy_scalar_entry_also_uses_characterization_but_does_not_claim_design_review(current_context, purpose):
    cfg, compiled, case, limits, _ = _selected(current_context, purpose)
    ground = case.zones[0].ground
    expected = _heated_ground_closed_form(ground, 2.0)
    hd = math.fsum(row["area_m2"] * (limits[row["id"]] if limits else cfg.constructions[row["construction"]].u_w_m2k)
        for row in compiled["envelope"] if row["boundary"] == "Outdoors")
    before = _digest(case)
    observed = calc.envelope_indicator(compiled, case, reference_u=limits)
    expected_h = expected["total_h"] + hd + case.zones[0].thermal_bridges_w_k
    assert observed["htr_w_k"] == pytest.approx(expected_h, rel=0, abs=1e-10)
    assert observed["mean_u_w_m2k"] == pytest.approx(expected_h / 257.2, rel=0, abs=1e-12)
    assert "design_conditions" not in observed
    assert _digest(case) == before
    assert ground.ground_conductivity_w_mk == 1.5


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
@pytest.mark.parametrize("role", ["floor", "wall"])
def test_characterization_element_has_lambda2_but_never_changes_supplied_annual_ground(current_context, purpose, role):
    from backend import penb_ground_characterization as characterization

    _, _, case, _, _ = _selected(current_context, purpose)
    ground = case.zones[0].ground
    before = _digest(ground)
    expected = _heated_ground_closed_form(ground, 2.0)
    observed = characterization.element(ground, role)
    assert characterization.POLICY == "ISO13789:2017-9.2-standardized-ground-Hg"
    assert observed["u_ground_w_m2k"] == pytest.approx(expected[role + "_u"], rel=0, abs=1e-12)
    audit = observed["characterization_audit"]
    assert audit["policy"] == characterization.POLICY
    assert audit["purpose"] == "standardized_transmission_coefficient_for_Uem"
    assert audit["annual_ground_conductivity_w_mk"] == 1.5
    assert audit["characterization_ground_conductivity_w_mk"] == 2.0
    assert audit["annual_input_before_sha256"] == audit["annual_input_after_sha256"]
    assert len(audit["annual_input_before_sha256"]) == 64
    assert audit["physical_annual_input_changed"] is False
    assert audit["source_clauses"]
    assert _digest(ground) == before
    assert ground.ground_conductivity_w_mk == 1.5


def test_characterization_unknown_ground_and_basement_role_fail_closed(current_context):
    from backend import penb_ground_characterization as characterization

    cfg, _, _ = current_context
    before = _digest(cfg.ground_basements["Z1"])
    with pytest.raises((ValueError, TypeError)):
        characterization.element(None)
    with pytest.raises((ValueError, TypeError)):
        characterization.element({"approved": True, "u_ground_w_m2k": 0.1})
    with pytest.raises((ValueError, TypeError)):
        characterization.element(cfg.ground_basements["Z1"], "whole-wall-by-guess")
    assert _digest(cfg.ground_basements["Z1"]) == before


def test_uniform_slab_characterization_changes_only_local_steady_conductivity(current_context):
    from backend import epb_ground, penb_ground_characterization as characterization

    cfg, _, _ = current_context
    original = cfg.ground_basements["Z1"].model_dump(mode="json")
    raw = {k: v for k, v in original.items() if k in epb_ground.ISOSlab.model_fields}
    raw["method"] = "ISO-13370:2017-slab-no-edge-insulation"
    slab = epb_ground.ISOSlab.model_validate(raw)
    before = _digest(slab)
    lam = 2.0
    width = 2 * slab.area_m2 / slab.exposed_perimeter_m
    df = slab.wall_thickness_m + lam * (
        slab.interior_surface_resistance_m2k_w + slab.floor_resistance_m2k_w
        + slab.exterior_surface_resistance_m2k_w
    )
    expected_u = (
        2 * lam / (math.pi * width + df) * math.log1p(math.pi * width / df)
        if df < width
        else lam / (0.457 * width + df)
    )
    observed = characterization.element(slab)
    assert observed["u_ground_w_m2k"] == pytest.approx(expected_u, rel=0, abs=1e-12)
    assert observed["characterization_audit"]["annual_ground_conductivity_w_mk"] == 1.5
    assert observed["characterization_audit"]["characterization_ground_conductivity_w_mk"] == 2.0
    assert _digest(slab) == before


@pytest.mark.parametrize("central_area", [0.0, 40.0])
def test_allocated_scalar_retains_whole_slab_perimeter_and_sums_h_once(current_context, central_area, monkeypatch):
    from backend import epb_ground, penb_ground_allocation as allocation, penb_ground_characterization as characterization

    cfg, _, _ = current_context
    original = cfg.ground_basements["Z1"].model_dump(mode="json")
    raw = {k: v for k, v in original.items() if k in epb_ground.ISOSlab.model_fields}
    raw["method"] = "ISO-13370:2017-slab-no-edge-insulation"
    slab = epb_ground.ISOSlab.model_validate(raw)
    edge_area = slab.area_m2 - central_area
    rooms = {"edgeA": dict(area_m2=edge_area / 2, region="perimeter"), "edgeB": dict(area_m2=edge_area / 2, region="perimeter")}
    if central_area:
        rooms["central"] = dict(area_m2=central_area, region="central")
    whole = allocation.Allocation(method="ISO-13370:2017-slab-annex-E", source_basis=slab.source_basis, slab=slab, rooms=rooms)
    before = _digest(whole)
    lam = 2.0
    characteristic = 2 * slab.area_m2 / slab.exposed_perimeter_m
    df = slab.wall_thickness_m + lam * (slab.interior_surface_resistance_m2k_w + slab.floor_resistance_m2k_w + slab.exterior_surface_resistance_m2k_w)
    whole_u = (2 * lam / (math.pi * characteristic + df) * math.log1p(math.pi * characteristic / df)
        if df < characteristic else lam / (0.457 * characteristic + df))
    edge_width = edge_area / slab.exposed_perimeter_m
    share = edge_area / (central_area * (edge_width + df) / (characteristic / 2 + df) + edge_area)

    def no_periodic_or_virtual_interface(*_args, **_kwargs):
        raise AssertionError("Steady characterization must not consume the slab's periodic/virtual-layer result")
    monkeypatch.setattr(epb_ground, "calculate", no_periodic_or_virtual_interface)
    monkeypatch.setattr(allocation, "calculate", no_periodic_or_virtual_interface)
    h_rows = []
    for name, room in whole.rooms.items():
        model = allocation.AllocatedSlab(method="ISO-13370:2017-slab-annex-E-room", allocation=whole, assembly_id="independent-scalar-test", zone_id=name)
        expected_h = slab.area_m2 * whole_u * (share * room.area_m2 / edge_area if room.region == "perimeter" else (1 - share) * room.area_m2 / central_area)
        observed = characterization.element(model)
        assert observed["area_m2"] == room.area_m2
        assert observed["u_ground_w_m2k"] * room.area_m2 == pytest.approx(expected_h, rel=0, abs=1e-11)
        assert observed["characterization_audit"]["annual_ground_conductivity_w_mk"] == 1.5
        h_rows.append(observed["u_ground_w_m2k"] * room.area_m2)
    assert math.fsum(h_rows) == pytest.approx(slab.area_m2 * whole_u, rel=0, abs=1e-11)
    assert _digest(whole) == before


@pytest.mark.parametrize("edge_conductivity", [2.0, 2.5, 0.04])
def test_characterization_rechecks_annexD_domain_after_changing_only_local_soil(current_context, edge_conductivity):
    from backend import epb_ground, penb_ground_characterization as characterization

    cfg, _, _ = current_context
    original = cfg.ground_basements["Z1"].model_dump(mode="json")
    raw = {k: v for k, v in original.items() if k in epb_ground.ISOSlab.model_fields}
    raw.update(method="ISO-13370:2017-slab-annex-D-edge-insulation",
        ground_conductivity_w_mk=3.0, periodic_penetration_depth_m=None,
        edge_insulation=[dict(source_basis=raw["source_basis"], orientation="horizontal",
            horizontal_location="internal", thickness_m=0.05,
            conductivity_w_mk=edge_conductivity, width_or_depth_m=1.0,
            small_compared_to_building_width_confirmed=True,
            junction_psi_already_includes_this_insulation=False)])
    # The original annual model is valid: every tested edge lambda is <3.
    # A local lambda2 characterization must re-check that narrower domain.
    slab = epb_ground.ISOSlab.model_validate(raw)
    before = _digest(slab)
    if edge_conductivity >= 2.0:
        with pytest.raises(ValueError):
            characterization.element(slab)
    else:
        lam = 2.0
        width = 2 * slab.area_m2 / slab.exposed_perimeter_m
        df = slab.wall_thickness_m + lam * (slab.interior_surface_resistance_m2k_w + slab.floor_resistance_m2k_w + slab.exterior_surface_resistance_m2k_w)
        u0 = (2 * lam / (math.pi * width + df) * math.log1p(math.pi * width / df)
            if df < width else lam / (0.457 * width + df))
        extra_d = lam * (0.05 / edge_conductivity - 0.05 / lam)
        psi = -lam / math.pi * (math.log1p(1.0 / df) - math.log1p(1.0 / (df + extra_d)))
        expected_u = u0 + slab.exposed_perimeter_m * psi / slab.area_m2
        observed = characterization.element(slab)
        assert observed["u_ground_w_m2k"] == pytest.approx(expected_u, rel=0, abs=1e-12)
        assert observed["characterization_audit"]["annual_ground_conductivity_w_mk"] == 3.0
        assert observed["characterization_audit"]["characterization_ground_conductivity_w_mk"] == 2.0
    assert _digest(slab) == before
    assert slab.ground_conductivity_w_mk == 3.0


@pytest.mark.parametrize("annual_conductivity", [1.0, 3.0])
def test_characterization_is_fixed_by_purpose_not_by_declared_annual_lambda(current_context, annual_conductivity):
    from backend import penb_ground_characterization as characterization

    cfg, _, _ = current_context
    raw = cfg.ground_basements["Z1"].model_dump(mode="json")
    raw.update(ground_conductivity_w_mk=annual_conductivity, periodic_penetration_depth_m=None)
    ground = penb_ground_basement.Basement.model_validate(raw)
    before = _digest(ground)
    expected = _heated_ground_closed_form(ground, 2.0)
    for role in ["floor", "wall"]:
        observed = characterization.element(ground, role)
        assert observed["u_ground_w_m2k"] == pytest.approx(expected[role + "_u"], rel=0, abs=1e-12)
        assert observed["characterization_audit"]["annual_ground_conductivity_w_mk"] == annual_conductivity
        assert observed["characterization_audit"]["characterization_ground_conductivity_w_mk"] == 2.0
    assert _digest(ground) == before


@pytest.mark.parametrize("purpose", ["actual", "classification", "requirement"])
def test_soil_inclusive_U_at_b1_equals_construction_U_with_one_equivalent_b(current_context, purpose):
    cfg, compiled, case, limits, delta = _selected(current_context, purpose)
    g = case.zones[0].ground
    expected = _heated_ground_closed_form(g, 2.0)
    # H.2.2e for a common design temperature: physical U excludes soil,
    # and one ground reduction produces Lsj. Note6 then sets b1 if Us is used.
    construction_floor_u = 1 / (g.floor_resistance_m2k_w + g.interior_surface_resistance_m2k_w + (g.floor_u_exterior_surface_resistance_m2k_w or 0.0))
    construction_wall_u = 1 / (g.wall_resistance_m2k_w + g.wall_interior_surface_resistance_m2k_w + (g.wall_u_exterior_surface_resistance_m2k_w or 0.0))
    construction_au = g.area_m2 * construction_floor_u + g.basement_depth_m * g.exposed_perimeter_m * construction_wall_u
    equivalent_b = expected["total_h"] / construction_au
    observed = calc.envelope_indicator(compiled, case, configuration=cfg, reference_u=limits, reference_bridge_delta_u=delta)
    ground_rows = [r for r in observed["elements"] if r["boundary"] == "Ground"]
    soil_inclusive_h = math.fsum(r["area_m2"] * r["u_assessed_w_m2k"] * r["reduction_b"] for r in ground_rows)
    assert all(r["reduction_b"] == 1.0 for r in ground_rows)
    assert construction_au * equivalent_b == pytest.approx(expected["total_h"], rel=0, abs=1e-11)
    assert soil_inclusive_h == pytest.approx(construction_au * equivalent_b, rel=0, abs=1e-10)
    assert soil_inclusive_h != pytest.approx(expected["total_h"] * equivalent_b, rel=0, abs=1e-5)
