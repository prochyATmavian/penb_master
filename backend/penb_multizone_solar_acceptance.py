"""Source-bound two-zone C5 solar inputs and annual result ledgers.

The existing uncoupled adiabatic-midplane thermal operator is retained.
Fresh source, whole-project reference, optical, clock, zone and signed
room-port checks cover this component; unrelated methods stay separate.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
from numbers import Real
import sys

from . import epb_building, penb_climate, penb_multizone_reporting, penb_zone_coupling
from . import penb_reference_calculation, penb_solar_acceptance as scalar
from .penb_assessment_calc import reference_plan
from .penb_assessment_models import Assessment, GlazingOptics, ReferenceGlazingOptics
from .penb_hourly import MONTH_HOURS
from .penb_solar_iso import SolarInput

METHOD = "source_bound_two_zone_uncoupled_C5_solar_ports_v1"
SCOPE = "two_zone_adiabatic_midplane_C5_inputs_and_solar_report_binding"
YEAR, WARMUP = 8760, 744
ROLE = {"classification": "reference", "requirement": "reference_requirement"}


class Rejected(ValueError):
    def __init__(self, code, detail, *, method=False):
        super().__init__(detail)
        self.code, self.detail, self.method = code, detail, method


def need(condition, code, detail, *, method=False):
    if not condition:
        raise Rejected(code, detail, method=method)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def real(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def close(actual, expected):
    return real(actual) and math.isclose(actual, expected, rel_tol=2e-12, abs_tol=1e-8)


def series(value, label, *, signed=True):
    need(isinstance(value, (list, tuple)) and len(value) == YEAR and
         all(real(v) and (signed or v >= 0) for v in value),
         "invalid_zone_series", label)
    return [float(v) for v in value]


def kernel_hash(case):
    # Kernel identity differs from the canonical reference thermal_input_sha256.
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


@dataclass
class Context:
    configuration: Assessment
    compiled: dict
    references: dict
    cases: dict
    entries: dict
    zone_ids: set
    multizone_observation: dict
    global_reference_geometry: dict


def review_current_sources(context, *, source_document):
    """Use the reviewed source contract, never a supplied approval object."""
    from . import penb_multizone_solar_sources
    review = penb_multizone_solar_sources.review(context, source_document=source_document)
    return {**review, "reason": "; ".join(review.get("reasons", [])) or
        "Current reviewed two-zone source and numerical revision matched."}


def build_context(configuration, compiled, *, source_document):
    """One original project; one global reference pair, before any zone view."""
    need(type(configuration) is Assessment, "typed_configuration", "Validated Assessment required.")
    cfg = Assessment.model_validate(configuration.model_dump(mode="python"))
    need(compiled.get("configuration_sha256") == digest(cfg.model_dump(mode="json")),
         "stale_compiled_configuration", "Configuration digest differs.")
    actual = scalar._building(compiled["actual"])
    ids = {z.id for z in actual.zones}
    need(len(actual.zones) == len(ids) == 2 and set(cfg.zones) == ids,
         "two_zone_scope", "First module covers exactly two source-bound zones.", method=True)
    need(cfg.zone_coupling == actual.partition_coupling == "uncoupled_iso52016",
         "wrong_partition_operator", "Keep source-selected adiabatic-midplane route.", method=True)
    need(cfg.solar_evidence is not None and
         cfg.solar_evidence.method == "cz264_annex5_c5_simplified",
         "multizone_C5_route_required", "Literal Eq69/detailed route has no acceptance here.", method=True)
    need(not cfg.element_shading and 0 <= cfg.fixed_shading_factor <= .75 and
         cfg.solar_evidence.fixed_shading_factor.value == cfg.fixed_shading_factor,
         "C5_source_or_duplicate_geometry", "Combined fixed factor must be sourced once.")
    need(all(getattr(cfg, name) is None for name in
         ("internal_mass_inventories_by_role", "ground_property_packages_by_role")),
         "optional_source_extension_outside_scope", "First source preservation requires literal None.", method=True)
    need(actual.partitions and all(p.kind == "opaque" for p in actual.partitions),
         "solid_partition_scope", "Physical opaque shared partition required.", method=True)
    # Do not compile reduced documents or zone-specific reference configurations.
    plan = reference_plan(compiled, cfg)
    references = penb_reference_calculation.build_references(compiled, cfg,
        requirement_regime=plan["requirement_regime"] or "nzeb_2022",
        requirement_applicable=plan["requirement_applicable"],
        selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    cases = {"actual": actual}
    for purpose in ["classification"] + (["requirement"] if plan["requirement_applicable"] else []):
        item = references[purpose]
        case = scalar._building(item["case"])
        need(item["purpose"] == purpose and item["thermal_input_sha256"] ==
             digest(case.model_dump(mode="json")), "reference_role_source", purpose)
        cases[ROLE[purpose]] = case
    entries = {}
    for entry in compiled["envelope"]:
        key = (entry["zone_id"], entry["id"])
        need(key not in entries, "duplicate_surface_owner", str(key))
        entries[key] = entry
    source_geometry = {(p.id, p.zone_a, p.zone_b, p.kind, p.area_m2) for p in actual.partitions}
    for role, case in cases.items():
        need({z.id for z in case.zones} == ids and len(case.zones) == 2,
             "reference_zone_identity", role)
        need(case.partition_coupling == "uncoupled_iso52016" and
             {(p.id, p.zone_a, p.zone_b, p.kind, p.area_m2) for p in case.partitions} == source_geometry,
             "reference_partition_geometry", role)
        need(not case.air_links and not case.thermal_links and not case.directed_airflow and
             not case.external_unconditioned and not case.internal_masses,
             "unsupported_transport", role, method=True)
        need({(z.id, s.id) for z in case.zones for s in z.surfaces} == set(entries),
             "surface_owner_set", role)
        for z in case.zones:
            need(all(s.boundary in ("outdoors", "adiabatic") for s in z.surfaces),
                 "outdoor_partition_cut_boundaries_only", role + "/" + z.id, method=True)
            need(not z.unconditioned and z.cooling_capacity_w == 0 and
                 not any(h.cooling_enabled for h in z.hours) and not cfg.zones[z.id].cooling_enabled,
                 "H_only_scope", role + "/" + z.id, method=True)
            need(z.active_ahu_supply is None and z.ground_source_packages is None and
                 z.ground is None and z.solar_convective_fraction == .1,
                 "unsupported_zone_port", role + "/" + z.id, method=True)
    # Fresh computation, not compiled['multizone_acceptance'] or a saved artifact.
    observation = penb_multizone_reporting.observe(cfg, compiled,
        source_document=source_document, references=references)
    operator_ok = penb_multizone_reporting.operator_verified(observation)
    physical_ok = penb_multizone_reporting.physical_capacity_verified(observation)
    role_physical = {"actual": observation.get("actual", {})}
    role_physical.update({p: v.get("operator", {}) for p, v in observation.get("references", {}).items()})
    role_diagnostics = {p: dict(
        physical=row.get("physical_partition_bookkeeping_verified"),
        standard=row.get("capacity_observation", {}).get("standard_class_scope"),
        reasons=row.get("reasons"),
        capacity_reasons=row.get("capacity_observation", {}).get("reasons"))
        for p, row in role_physical.items()}
    need(operator_ok and physical_ok and observation.get("selected_zone_delineation_criteria_verified") is True,
         "current_uncoupled_partition_proof", "Current source/partition ownership proof required: " +
         json.dumps(dict(operator_ok=operator_ok, physical_ok=physical_ok,
             roles=role_diagnostics, zoning=observation.get("selected_zone_delineation_criteria_verified"),
             reasons=observation.get("reasons"), reference_reasons=observation.get("reference_reasons")),
             ensure_ascii=False), method=True)
    vertical = [e for e in compiled["envelope"] if e["boundary"] == "Outdoors" and 60 <= e["tilt_deg"] <= 120]
    facade = math.fsum(e["area_m2"] for e in vertical)
    windows = math.fsum(e["area_m2"] for e in vertical if e["construction_kind"] == "window")
    geometry = dict(facade_area_m2=facade, vertical_window_area_m2=windows,
        global_WWR=windows / facade if facade else 0.,
        reference_case_digests={r: digest(c.model_dump(mode="json")) for r, c in cases.items()},
        source_partition_geometry_sha256=digest(sorted(source_geometry)))
    return Context(cfg, compiled, references, cases, entries, ids, observation, geometry)


def observe_climate(context):
    """Reuse pinned independent scalar equations; no solver or reduced project."""
    cfg = context.configuration
    need(cfg.solar_perez is not None, "missing_explicit_solar_source", "MPO source contract required.")
    source = SolarInput.model_validate(cfg.solar_perez.model_dump(mode="python"))
    raw = cfg.solar_perez.model_dump(mode="python")
    need(source.epsilon_coefficient == 1.014 and
         cfg.solar_transposition == "perez_mpo_midpoint_research" and
         (source.latitude_deg, source.longitude_deg, source.utc_offset_hours) == (49.74, 15.34, 1.) and
         not isinstance(source.ground_reflectivity, list) and source.ground_reflectivity == .2,
         "climate_operator_scope", "First source-bound MPO/K1.014/albedo.2 route only.", method=True)
    need(source.day_of_year == [i // 24 + 1 for i in range(YEAR)] and
         source.hour_ending == [i % 24 + 1 for i in range(YEAR)] and
         all(type(v) is int for key in ("day_of_year", "hour_ending") for v in raw[key]),
         "solar_source_clock", "Strict canonical nonleap integer clock required.")
    planes = context.compiled["plane_definitions"]
    need({k: v.model_dump(mode="json") for k, v in source.planes.items()} == planes,
         "solar_declared_planes_context", "Keep whole-project plane definitions including raw PV.")
    climate = penb_climate.hourly()
    need(context.compiled["solar"].get("climate_sha256") == penb_climate.EXPECTED_SHA256,
         "solar_climate_identity", "Immutable MPO source mismatch.")
    result = {key: [] for key in planes}
    for n, row in enumerate(climate):
        geometry = scalar._geometry(n // 24 + 1, n % 24 + 1, 49.74, 15.34, 1.)
        dhi, dni = source.diffuse_horizontal_w_m2[n], source.direct_normal_w_m2[n]
        sine = math.sin(math.radians(geometry[3]))
        need(real(dhi) and real(dni) and dhi == row["diffuse_horizontal_w_m2"] and 0 <= dni <= 3000 and
             not (sine <= 0 and row["beam_horizontal_w_m2"] > 0) and
             close(dni * sine, row["beam_horizontal_w_m2"]) and (sine > 0 or dni == 0) and
             close(row["global_horizontal_w_m2"], dhi + row["beam_horizontal_w_m2"]),
             "solar_full_year_BR_identity", str(n + 1))
        for key, plane in planes.items():
            value = scalar._plane_irradiance(n // 24 + 1, geometry, dhi, dni, .2,
                plane["azimuth_deg"], plane["tilt_deg"])
            need(real(value) and 0 <= value <= 3000, "solar_plane_domain", key, method=True)
            result[key].append(value)
    return climate, result


def observe_zone_ports(context, role, climate, planes):
    cfg, case = context.configuration, context.cases[role]
    ref = ReferenceGlazingOptics.model_validate(cfg.reference_glazing_optics.model_dump(mode="python"))
    need(ref.solar_factor_basis == "normal_incidence" and ref.incidence_correction_factor == .9 and
         cfg.reference_blind_control == "iso52016_manual",
         "reference_optics_convention", "Independent normal gR.5/Fw.9/manual source required.", method=True)
    ledgers = {}
    for zone in case.zones:
        transmitted, absorbed = [0.] * YEAR, [0.] * YEAR
        surfaces, observations = {}, []
        for surface in zone.surfaces:
            e = context.entries[zone.id, surface.id]
            need(surface.area_m2 == e["area_m2"], "solar_area_context", role + "/" + surface.id)
            if surface.boundary != "outdoors":
                need(surface.solar_absorptance == surface.window_solar_transmittance == 0,
                     "nonoutdoor_solar_port", surface.id, method=True)
                surfaces[surface.id] = 0.
                continue
            plane = f"a{e['azimuth_deg']:g}t{e['tilt_deg']:g}"
            need(plane in planes and context.compiled["plane_definitions"][plane] ==
                 dict(azimuth_deg=e["azimuth_deg"], tilt_deg=e["tilt_deg"]),
                 "solar_plane_geometry", role + "/" + surface.id)
            radiation = planes[plane]
            kind, construction = e["construction_kind"], cfg.constructions[e["construction"]]
            factors, expected_plane = [1.] * (WARMUP + YEAR), plane
            g, alpha = 0., construction.absorptance
            if kind == "window":
                optics = GlazingOptics.model_validate(construction.glazing_optics.model_dump(mode="python"))
                glass = (optics.glass_solar_transmittance * (optics.incidence_correction_factor or 1.)) if role == "actual" else .5 * .9
                g = glass * optics.glazing_fraction * cfg.fixed_shading_factor
                alpha = 0.
                if role != "actual" and scalar._eligible(e["azimuth_deg"], e["tilt_deg"]):
                    # C5 is embedded in g. The HEAT plane remains raw before active blind.
                    control = [x * cfg.fixed_shading_factor for x in radiation]
                    full = control[-WARMUP:] + control
                    factors = scalar._manual(full)
                    need(factors[WARMUP:] == scalar._manual(full, True)[WARMUP:],
                         "reference_initial_state_dependency", role + "/" + surface.id, method=True)
                    expected_plane += "__reference_manual_blind"
            else:
                need(kind != "door" or construction.glazing_optics is None and alpha == 0,
                     "unsupported_door_solar_mapping", surface.id, method=True)
                evidence = cfg.solar_evidence.opaque_absorptance_by_construction.get(e["construction"])
                need(evidence is not None and evidence.value == alpha,
                     "missing_opaque_absorptance_source", surface.id)
            need(surface.kind == ("window" if kind in ("window", "door") else "opaque") and
                 close(surface.window_solar_transmittance, g) and surface.solar_absorptance == alpha and
                 surface.solar_plane == expected_plane, "solar_optical_once_only", role + "/" + surface.id)
            exterior = []
            for n, hour in enumerate(zone.hours):
                i = (n - WARMUP) % YEAR
                need(hour.temperature_c == climate[i]["temperature_c"] and
                     close(hour.irradiation_w_m2.get(plane), radiation[i]) and
                     close(hour.irradiation_w_m2.get(expected_plane), radiation[i] * factors[n]),
                     "solar_zone_hourly_source_binding", role + "/" + zone.id + "/" + str(n + 1))
                if n >= WARMUP:
                    transmitted[i] += surface.area_m2 * g * radiation[i] * factors[n]
                    value = surface.area_m2 * alpha * radiation[i]
                    absorbed[i] += value
                    exterior.append(value)
            surfaces[surface.id] = math.fsum(exterior) / 1000
            observations.append(dict(surface_id=surface.id, zone_id=zone.id, source_ids=e["source_ids"],
                area_m2=surface.area_m2, plane=expected_plane, effective_g=g, alpha=alpha,
                selected_obstacle_operator="cz264_C5_aggregate_total_irradiance",
                fixed_factor_applied_once_in_g=(kind == "window"),
                controller="after_fixed_before_active", active_blind_hours=sum(f < 1 for f in factors[WARMUP:])))
        ledgers[zone.id] = dict(transmitted_w=transmitted, absorbed_w=absorbed,
            surface_annual_absorption_kwh=surfaces, surfaces=observations)
    return ledgers


def observe_B7_room_sources(context, role, row):
    """Owner/ambient/signed port only; not storage/PV physics acceptance."""
    cfg = context.configuration
    need(cfg.heating.recoverable_distribution_fraction == 0 and cfg.hot_water.recoverable_loss_fraction == 0 and
         cfg.heating_supply is None and not cfg.heating_circuits and
         cfg.dedicated_dhw_supply is None and cfg.dhw_distribution is None,
         "unreviewed_extra_room_source", "First B7 composition has zero other recoveries.", method=True)
    returned = row["systems"].get("recoverable_zone_kwh")
    need(isinstance(returned, dict) and set(returned) == context.zone_ids,
         "room_source_zone_set", role)
    returned = {z: series(v, role + "/returned/" + z) for z, v in returned.items()}
    record = row["systems"].get("photovoltaic_thermal_store")
    if role != "actual" or cfg.pv.thermal_preheater is None:
        need(role != "actual" or cfg.shared_heating_dhw_supply is None,
             "shared_actual_store_required", "Shared actual requires the selected store source leaf.", method=True)
        need(record is None and all(all(v == 0 for v in values) for values in returned.values()),
             "reference_store_or_unowned_recovery", role)
        return returned
    spec = cfg.pv.thermal_preheater
    need(spec.zone_id in context.zone_ids and spec.electricity_to_heat_efficiency == 1 and
         spec.store.recoverable_fraction == 1 and isinstance(record, dict),
         "missing_signed_store_owner", role)
    need(record.get("specification") == spec.model_dump(mode="json") and
         record.get("source_input_sha256") == digest(record["input"]),
         "store_room_source_identity", role)
    hours = record.get("hourly")
    need(isinstance(hours, list) and len(hours) == YEAR, "store_room_clock", role)
    ambient = series(record["input"].get("ambient_c"), "store ambient")
    for i, item in enumerate(hours):
        need(type(item.get("hour_of_year")) is int and item["hour_of_year"] == i + 1,
             "store_room_clock", str(i + 1))
        received = item.get("recoverable_to_room_kwh")
        loss = item.get("preheat_signed_loss_kwh")
        need(real(received) and real(loss) and
             abs(received - loss * spec.store.recoverable_fraction) <=
             256 * sys.float_info.epsilon * max(1., abs(received), abs(loss)),
             "signed_store_room_arithmetic", str(i + 1))
        need(ambient[i] == row["thermal"]["hourly"][i]["zones"][spec.zone_id]["air_temperature_c"],
             "signed_store_ambient_owner", str(i + 1))
        for zid in context.zone_ids:
            need(close(returned[zid][i], received if zid == spec.zone_id else 0.),
                 "signed_store_room_owner", zid + "/" + str(i + 1))
    if role == "actual" and cfg.shared_heating_dhw_supply is not None:
        from . import penb_multizone_solar_shared_room as shared_room
        source_leaf = shared_room.review_actual(cfg, row["thermal"], context.compiled["services"], row["systems"])
        need(source_leaf.get("verified") is True, "unreviewed_shared_room_source",
             str(source_leaf.get("reasons")), method=True)
    return returned


def check_result(context, role, row, ledgers):
    need(isinstance(row, dict), "missing_result_role", role)
    expected = context.cases[role]
    physical = scalar._building(row.get("physical_input"))
    need(digest(scalar._without_gains(physical)) == digest(scalar._without_gains(expected)),
         "stale_solar_physical_input", role)
    thermal, systems = row.get("thermal"), row.get("systems")
    need(isinstance(thermal, dict) and isinstance(systems, dict), "missing_result_context", role)
    need(thermal.get("input_sha256") == kernel_hash(physical), "stale_solar_result_identity", role)
    need(thermal.get("engine") == epb_building.VERSION and
         thermal.get("implementation_sha256") == epb_building.IMPLEMENTATION_SHA256,
         "unreviewed_result_kernel", role, method=True)
    hours = thermal.get("hourly")
    need(type(thermal.get("hours_calculated")) is int and thermal["hours_calculated"] == YEAR and
         type(thermal.get("warmup_hours")) is int and thermal["warmup_hours"] == WARMUP and
         isinstance(hours, list) and len(hours) == YEAR,
         "result_clock", role)
    for i, hour in enumerate(hours):
        need(isinstance(hour, dict) and isinstance(hour.get("zones"), dict) and
             set(hour["zones"]) == context.zone_ids and
             all(real(hour["zones"][z].get("power_w")) for z in context.zone_ids),
             "result_zone_set", role + "/" + str(i + 1))
    returned = observe_B7_room_sources(context, role, row)
    applied = row.get("applied_recoveries_kwh")
    need(isinstance(applied, dict) and set(applied) == context.zone_ids, "missing_coupled_gain_binding", role)
    applied = {z: series(v, role + "/applied/" + z) for z, v in applied.items()}
    store_owner = (context.configuration.pv.thermal_preheater.zone_id
        if role == "actual" and context.configuration.pv.thermal_preheater is not None else None)
    need(all(all(v == 0 for v in values) for z, values in applied.items() if z != store_owner),
         "unowned_applied_room_gain", role)
    error = max(abs(a - b) for z in context.zone_ids for a, b in zip(applied[z], returned[z]))
    need(error < 1e-6 and type(row.get("recoverable_loss_iterations")) is int and
         1 <= row["recoverable_loss_iterations"] <= 14 and
         close(row.get("maximum_recoverable_iteration_difference_kwh"), error),
         "unclosed_coupled_gains", role)
    actual_zones = {z.id: z for z in physical.zones}
    for base_zone in expected.zones:
        final_zone = actual_zones[base_zone.id]
        need(base_zone.internal_convective_fraction == .4, "B7_room_mix_scope", base_zone.id, method=True)
        for n, (base, final) in enumerate(zip(base_zone.hours, final_zone.hours)):
            R = 1000 * applied[base_zone.id][(n - WARMUP) % YEAR]
            B = base.internal_gains_w
            f = base.internal_convective_fraction if base.internal_convective_fraction is not None else .4
            G, C = B + R, B * f + .4 * R
            need(G >= 0 and 0 <= C <= G, "unrepresentable_signed_room_gain", role + "/" + str(n + 1))
            need(real(final.internal_gains_w) and math.isclose(final.internal_gains_w, G, rel_tol=1e-12, abs_tol=1e-9),
                 "changed_coupled_gains", role + "/" + str(n + 1))
            if R < 0 or base.internal_convective_fraction is not None:
                want = C / G if G else f
                need(close(final.internal_convective_fraction, want), "changed_gain_mixture", role + "/" + str(n + 1))
            else:
                need(final.internal_convective_fraction is None, "changed_gain_mixture", role + "/" + str(n + 1))
    reports = thermal.get("monthly_zone_balance", {}).get("zones", {})
    boundary = thermal.get("boundary_flow_audit", {})
    need(set(reports) == context.zone_ids and isinstance(boundary.get("monthly"), list) and
         len(boundary["monthly"]) == 12 and isinstance(boundary.get("surfaces"), list),
         "missing_solar_reports", role)
    surface_rows = {}
    for item in boundary["surfaces"]:
        key = item.get("zone_id"), item.get("surface_id")
        need(key not in surface_rows, "duplicate_result_surface", str(key))
        surface_rows[key] = item
    # Current kernel's boundary table includes the prepared ADIABATIC CUTS,
    # despite having zero external conductance and zero solar. Original input
    # hash remains the pre-transform whole case. This is a whole-case accepted
    # cut transform, not a zone/project geometry or reference recompilation.
    prepared, cut_audit = penb_zone_coupling.prepare(expected)
    prepared_surfaces = {(z.id, s.id): s for z in prepared.zones for s in z.surfaces}
    need(set(surface_rows) == set(prepared_surfaces) and thermal.get("coupling_audit") == cut_audit,
         "result_prepared_surface_or_partition_set", role)
    original_keys = {(z, s) for z, ledger in ledgers.items()
        for s in ledger["surface_annual_absorption_kwh"]}
    for key in set(prepared_surfaces) - original_keys:
        cut = prepared_surfaces[key]
        need(cut.boundary == "adiabatic" and cut.solar_absorptance == cut.window_solar_transmittance == 0 and
             surface_rows[key].get("boundary") == "adiabatic" and
             close(surface_rows[key].get("absorbed_solar_kwh"), 0.),
             "nonzero_cut_solar_port", role + "/" + str(key))
    for zid, ledger in ledgers.items():
        need(isinstance(reports[zid], list) and len(reports[zid]) == 12, "missing_zone_months", role + "/" + zid)
        start = 0
        for m, length in enumerate(MONTH_HOURS, 1):
            end = start + length
            item = reports[zid][m - 1]
            need(type(item.get("month")) is int and item["month"] == m and
                 close(item.get("solar_gains_kwh"), math.fsum(ledger["transmitted_w"][start:end]) / 1000),
                 "solar_zone_monthly_heat_ledger", role + "/" + zid + "/" + str(m))
            modes = {k: 0. for k in ("heating", "free", "cooling")}
            for i in range(start, end):
                power = hours[i]["zones"][zid]["power_w"]
                need(power >= -1e-7, "cooling_outside_scope", role + "/" + zid, method=True)
                modes["heating" if power > 1e-7 else "free"] += ledger["transmitted_w"][i] / 1000
            need(all(close(item.get("modes", {}).get(k, {}).get("solar_gains_kwh"), value)
                     for k, value in modes.items()), "solar_zone_mode_heat_ledger", role + "/" + zid + "/" + str(m))
            start = end
        for sid, value in ledger["surface_annual_absorption_kwh"].items():
            need(close(surface_rows[zid, sid].get("absorbed_solar_kwh"), value),
                 "solar_surface_annual_absorption", role + "/" + zid + "/" + sid)
    start = 0
    for m, length in enumerate(MONTH_HOURS, 1):
        end = start + length
        total = math.fsum(math.fsum(v["absorbed_w"][start:end]) for v in ledgers.values()) / 1000
        item = boundary["monthly"][m - 1]
        need(type(item.get("month")) is int and item["month"] == m and close(item.get("absorbed_solar_kwh"), total),
             "solar_global_monthly_absorption", role + "/" + str(m))
        start = end
    transmitted = math.fsum(math.fsum(v["transmitted_w"]) for v in ledgers.values()) / 1000
    absorbed = math.fsum(math.fsum(v["absorbed_w"]) for v in ledgers.values()) / 1000
    need(close(thermal.get("annual_balance", {}).get("transmitted_solar_kwh"), transmitted) and
         close(boundary.get("annual", {}).get("absorbed_solar_kwh"), absorbed),
         "solar_global_annual_ledger", role)
    return dict(physical_input_sha256=thermal["input_sha256"], zones_checked=sorted(context.zone_ids),
        transmitted_solar_kwh=transmitted, exterior_absorbed_solar_kwh=absorbed,
        signed_room_binding_checked=True, maximum_iteration_difference_kwh=error,
        observed_zone_monthly_opaque_absorption_checked=False,
        prepared_cut_input_sha256=kernel_hash(prepared),
        storage_state_equation_accepted=False, room_gain_source_physics_accepted=False,
        whole_room_solver_verified=False)


def evaluate(configuration, compiled, system_cases=None, *, source_document=None):
    result = dict(method=METHOD, scope=SCOPE, status="input_context_missing", reasons=[],
        phase="results" if system_cases is not None else "inputs_and_operator_only",
        observations_by_role={}, accepted_scope_sha256=None, source_contract_verified=False,
        irradiance_source_verified=False, glazing_optics_verified=False,
        reference_shading_verified=False, kernel_gain_mapping_verified=False,
        hourly_heat_inputs_verified=False, heat_results_checked=False,
        method_route="CZ264_Annex5_C5a_simplified_aggregate",
        selected_obstacle_operator="cz264_C5_aggregate_total_irradiance",
        source_choice_review=dict(
            review="artifacts/penb-solar-bridge-2026-10-28/source-review/root-primary-and-helper-review.json",
            status="bounded_C5a_source_route_current_operands_pending",
            coefficient_identity_claimed=False, accepts_full_detailed_Annex_F=False,
            accepts_heat_result=False),
        national_operator_identity_independently_established=None,
        legal_operator_choice_fully_verified=False, detailed_interface_required=False,
        Annex_F_weighted_factor_identity_established=False,
        full_ISO_detailed_obstacle_choice_verified=False,
        product_authenticity_verified=False, whole_room_solver_verified=False,
        whole_solar_method_accepted=False, whole_PENB_accepted=False, can_issue=False)
    try:
        context = build_context(configuration, compiled, source_document=source_document)
        source = review_current_sources(context, source_document=source_document)
        result["source_contract"] = source
        need(source["verified"] is True and source["independent_two_zone_numeric_witness_verified"] is True,
             "multizone_source_contract_missing", source["reason"], method=True)
        climate, planes = observe_climate(context)
        result["global_reference_geometry"] = context.global_reference_geometry
        result["required_purposes"] = [p for p in ROLE if ROLE[p] in context.cases]
        if system_cases is not None:
            need(set(system_cases) == set(context.cases), "result_role_set", "Exact live role set required.")
        for role in context.cases:
            ledger = observe_zone_ports(context, role, climate, planes)
            view = dict(zones={z: dict(surfaces=v["surfaces"],
                transmitted_w_sha256=digest(v["transmitted_w"]), absorbed_w_sha256=digest(v["absorbed_w"]),
                transmitted_solar_kwh=math.fsum(v["transmitted_w"]) / 1000,
                exterior_absorbed_solar_kwh=math.fsum(v["absorbed_w"]) / 1000)
                for z, v in ledger.items()})
            if system_cases is not None:
                view["results"] = check_result(context, role, system_cases[role], ledger)
            result["observations_by_role"][role] = view
        result.update(source_contract_verified=True, irradiance_source_verified=True,
            glazing_optics_verified=True, reference_shading_verified=True,
            kernel_gain_mapping_verified=True, hourly_heat_inputs_verified=True,
            heat_results_checked=system_cases is not None,
            legal_operator_choice_fully_verified=True,
            status="verified_component_for_declared_scope")
        result["source_choice_review"]["status"] = "verified_for_bounded_C5a_aggregate_route"
        result["accepted_scope_sha256"] = digest(dict(method=METHOD,
            configuration_sha256=context.compiled["configuration_sha256"],
            source_contract=source, phase=result["phase"], observations=result["observations_by_role"],
            global_reference_geometry=context.global_reference_geometry))
    except (Rejected, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        result["status"] = "method_evidence_missing" if getattr(exc, "method", False) else "input_context_missing"
        result["reasons"].append(dict(code=getattr(exc, "code", "invalid_current_context"), detail=str(exc)))
        result["legal_operator_choice_fully_verified"] = False
        result["heat_results_checked"] = False
        result["accepted_scope_sha256"] = None
    return result
