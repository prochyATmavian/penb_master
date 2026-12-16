"""One-zone PENB calculation from net facade areas, with an independent classification reference."""

import hashlib
import math
from . import guidance, plan_rooms
from pathlib import Path
from typing import Literal

from .engine import native, penb  # loads the configured calculation kernel

from backend import (
    epb_research,
    penb_assessment_calc,
    penb_climate,
    penb_czech,
    penb_normative,
    penb_profiles,
    penb_reference_calculation,
    penb_shading,
    penb_solar,
)
from backend.penb_assessment_models import Photovoltaic
from pydantic import Field

from . import comparison as cp
from . import branches, records, room_areas, parts

METHOD = "PENB master 2.0"
# Capture the version actually loaded by this server process.
IMPLEMENTATION_SHA = penb.digest(
    {
        name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("facades.py", "comparison.py", "facade_report.py", "room_areas.py", "guidance.py", "plan_rooms.py", "parts.py", "manual.py", "tzb.py")
    }
)
DECREE = "https://www.e-sbirka.cz/sb/2020/264"
NORM_2011 = "https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=89012"
NORM_2025 = "https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=520674"
# Ordinary vertical elements, flat roof and slab, zone at 20 °C. Both editions agree for these types.
UN = guidance.UN


def supported(values, *, manual=False):
    return (
        cp.supported(values, heat_sources=cp.SIMPLE_HEAT,manual=manual)
        and values.get("purpose.state") == "existing_actual"
        and values.get("purpose.reason") in {"voluntary", "sale", "rent"}
        and "2024-09-01" <= str(values.get("purpose.date", "")) <= guidance.today()
    )


def facade_totals(elements):
    """Preserve constructions and azimuths. Net wall area already excludes the openings."""
    rows = []
    for direction in list(cp.ORIENTATIONS)[:-1]:
        grouped = {
            kind: math.fsum(e.area for e in elements if e.kind == kind and e.orientation == direction)
            for kind in ("wall", "window", "door")
        }
        if any(grouped.values()):
            rows.append(dict(direction=direction, **grouped, gross=math.fsum(grouped.values())))
    return rows


def calculation_options(schedule, assumptions, supplied):
    options = dict(
        design_outdoor_c=-15.0,
        fan_sfp_each=600.0,
        pv_tilt_deg=30.0,
        pv_azimuth_deg=180.0,
        pv_performance_ratio=0.82,
    )
    if "pipe_loss_operation" in supplied:
        options["pipe_loss_operation"] = supplied["pipe_loss_operation"]
    options["pv_kwp"] = supplied.get("proposed_pv_kwp", 0.0)
    options["recovery"] = 0.75 if supplied.get("proposed_recovery") else 0.0
    for key in ("net_floor_area_m2", "air_volume_m3", "illuminance_basis", "daylight_percent"):
        if supplied.get(key) is not None:
            options[key] = supplied[key]
    # Replace the aggregate efficiency only if the physical losses are complete.
    # An explicit zero volume/length means the respective component is absent.
    losses = cp.water_losses(supplied)
    if losses:
        options["actual_dhw_losses"] = losses
    options["reference_storage_l"] = supplied.get("storage_l", 0.0)
    if "pipe_length_m" in supplied:
        options["reference_pipe_length_m"] = supplied["pipe_length_m"]
        options["reference_dhw_basis"] = (
            "Délka potrubí podle uzavřené odpovědi. Objem zásobníku je doložený nebo modelován průtokovým ohřevem."
        )
    else:
        # Keep the equivalent total distribution loss consistent with the adopted water temperatures;
        # remove the independent storage term before inferring equivalent piping.
        useful = (
            schedule.water_m3_year
            * (assumptions["hot_water_c"] - assumptions["cold_water_c"])
            * 4180
            / 3600
        )
        storage = options["reference_storage_l"]
        tank_loss = 365 * storage * (0.007 if storage <= 400 else 0.005)
        options["reference_pipe_length_m"] = max(
            0.0, useful * (100 / schedule.dhw_distribution_pct - 1) - tank_loss
        ) / (0.150 * 365)
        options["reference_dhw_basis"] = (
            "Ekvivalentní délka podle souhrnné ztráty distribuce TV po odečtu modelované ztráty zásobníku."
        )
    return options


def reference_case(zone, services, config, schedule, a, options, purpose):
    """Build fresh reference thermal inputs before either reference energy or class is calculated."""
    parameters = penb_reference_calculation.reference_parameters(
        purpose=purpose, requirement_regime="existing_or_changed"
    )
    fr = parameters["envelope_reduction_factor"]
    facade = facade_totals(schedule.elements)
    glazing_ratio = sum(r["window"] for r in facade) / sum(r["gross"] for r in facade)
    u = [fr * min(UN[e.kind], UN["window"] + 0.4 - glazing_ratio) for e in schedule.elements]
    surfaces = []
    ground = zone.ground
    shade_planes = set()
    details = options.get("surface_inputs") or [{} for _ in schedule.elements]
    for s, e, target, detail in zip(zone.surfaces, schedule.elements, u, details, strict=True):
        base = e.kind == "ground"
        r = 1 / target - 1 / (s.hci_w_m2k + s.hri_w_m2k)
        if not base:
            r -= 1 / (s.hce_w_m2k + s.hre_w_m2k)
        changes = dict(resistance_m2k_w=r)
        if base:
            ground = ground.model_copy(update={"floor_resistance_m2k_w": r})
        if e.kind == "window":
            # The reference uses the same opening geometry and surroundings,
            # but its own glass and blind. Do not copy the installed blind.
            raw, geom = cp.plane(e, detail)
            changes["solar_plane"] = raw
            changes["window_solar_transmittance"] = (
                0.5 * detail.get("glazed_fraction", a["glazed_fraction"]) * a["incidence_factor"]
                * detail.get("fixed_shading", a["fixed_shading"])
            )
            if penb_shading.reference_orientation(**geom)["eligible"]:
                changes["solar_plane"] = "clona_" + raw
                shade_planes.add(raw)
        surfaces.append(s.model_copy(update=changes))
    service = services["zones"]["Z1"]
    ref_lighting = service.get("reference_lighting_kwh") or [
        q
        * 0.032
        * 1.7
        / (
            a["lighting_w_m2_lx"]
            * schedule.light_type_factor
            * schedule.light_control_factor
            * schedule.light_maintenance_factor
        )
        for q in service["lighting_kwh"]
    ]
    shades = {
        d: penb_shading.manual_factors([h.irradiation_w_m2[d] for h in zone.hours])["factors"]
        for d in shade_planes
    }
    hours = []
    for i, h in enumerate(zone.hours):
        n = (i - 744) % 8760
        irr = dict(h.irradiation_w_m2)
        for d, factors in shades.items():
            irr["clona_" + d] = irr[d] * factors[i]
        gains = (
            h.internal_gains_w
            + (ref_lighting[n] * 0.8 - service["lighting_kwh"][n] * a["lighting_gain_fraction"]) * 1000
        )
        # No recovery on the residential reference. Never restore infiltration twice.
        airflow=h.airflow_m3_h
        if options.get("vent_recovery"):
            airflow=service["mechanical_flow_m3_h"][n]+options["air_volume_m3"]*a["infiltration_ach"]
        hours.append(h.model_copy(update=dict(internal_gains_w=gains, irradiation_w_m2=irr,airflow_m3_h=airflow)))
    ref = zone.model_copy(
        update=dict(
            surfaces=surfaces,
            hours=hours,
            ground=ground,
            air_furniture_capacity_j_m2k=165000.0,
            thermal_bridges_w_k=parameters["thermal_bridge_delta_u_w_m2k"] * schedule.envelope_area,
        )
    )
    water = config.hot_water.model_copy(
        update=dict(
            pipe_length_m=options["reference_pipe_length_m"], storage_l=options["reference_storage_l"]
        )
    )
    ref_service=dict(service,reference_lighting_kwh=ref_lighting)
    if "useful_dhw_l" in ref_service:
        ref_service["dhw_l"]=ref_service.pop("useful_dhw_l")
    ref_use=config.zones["Z1"].model_copy(update={"heat_recovery_efficiency":0.0})
    return (
        ref,
        dict(services, zones={"Z1": ref_service},pv_irradiation_w_m2=[0.0]*8760),
        config.model_copy(update={"hot_water": water,"zones":{"Z1":ref_use},"pv":Photovoltaic(),"heating_supply":None}),
        u,
        parameters,
    )


def mean_u(schedule, u, ground_h, bridge, *, reference, outdoor):
    terms = []
    for e, value in zip(schedule.elements, u, strict=True):
        h = e.area * value
        if e.kind == "ground":
            h = max(ground_h, h * 15 / (20 - outdoor)) if reference else ground_h
        terms.append(h)
    return math.fsum(terms) / math.fsum(e.area for e in schedule.elements) + bridge


def run_reference(base, services, config, when, schedule, a, options, purpose):
    ref, inputs, cfg, u, rules = reference_case(base, services, config, schedule, a, options, purpose)
    therm, book = cp.solve(ref, inputs, cfg, reference_purpose=purpose)
    area = config.energy_reference_area_m2
    primary = penb_czech.reference_primary(
        penb_czech.ReferencePrimary(
            purpose=purpose,
            requirement_regime="existing_or_changed",
            zones=[
                dict(
                    id="Z1",
                    residential=True,
                    reference_area_m2=area,
                    reference_heating_need_kwh=therm["annual_heating_need_kwh"],
                )
            ],
            reference_delivered_by_end_use_kwh=book["reference_primary_accounting_kwh"],
        )
    )
    audit = dict(
        purpose=purpose,
        rules=rules,
        standard="ČSN 73 0540-2:2011/Z1" if when < "2025-09-01" else "ČSN 73 0540-2:2025",
        standard_url=NORM_2011 if when < "2025-09-01" else NORM_2025,
        thermal_input_sha256=therm["input_sha256"],
        operating_hours=therm["hours_calculated"],
        energy_balance_residual_w=therm["maximum_whole_zone_balance_error_w"],
        mean_u=mean_u(
            schedule,
            u,
            therm["ground"]["steady_coefficient_w_k"],
            rules["thermal_bridge_delta_u_w_m2k"],
            reference=True,
            outdoor=options["design_outdoor_c"],
        ),
        u=u,
        primary=primary,
        annual_delivered_kwh=book["annual_delivered_kwh"],
        delivered_by_use=book["end_uses"],
        annual_heating_need_kwh=therm["annual_heating_need_kwh"],
    )
    return audit, book


def section_e(zone, baseline, a, air_volume):
    """Replay consecutive additions of gains. The disclosed order defines their interaction allocation."""
    profile = penb_profiles.expand("Obyt1")["hours"]
    opaque = [
        s.model_copy(update={"window_solar_transmittance": 0.0}) if s.window_solar_transmittance else s
        for s in zone.surfaces
    ]
    periods = [zone, zone.model_copy(update={"surfaces": opaque})]
    with_people = [
        h.model_copy(
            update={
                "internal_gains_w": zone.floor_area_m2
                * (profile[(i - 744) % 8760]["people_sensible_w_m2"] or 0.0)
            }
        )
        for i, h in enumerate(zone.hours)
    ]
    periods.extend(
        [
            zone.model_copy(update={"hours": with_people, "surfaces": opaque}),
            zone.model_copy(
                update={
                    "hours": [h.model_copy(update={"internal_gains_w": 0.0}) for h in zone.hours],
                    "surfaces": opaque,
                }
            ),
        ]
    )
    loads = [baseline["annual_heating_need_kwh"]]
    for i, case in enumerate(periods[1:], 1):
        output = epb_research.calculate(case, include_hourly=i == 3)
        loads.append(output["annual_heating_need_kwh"])
    infiltration = air_volume * a["infiltration_ach"]
    vent = leak = 0.0
    for h, row in zip(zone.hours[744:], output["hourly"], strict=True):
        if row["power_w"] > 0:
            dt = zone.air_capacity_wh_m3k * (row["air_temperature_c"] - h.temperature_c) / 1000
            vent += (h.airflow_m3_h - infiltration) * dt
            leak += infiltration * dt
    return dict(
        heating_kwh=loads[0],
        envelope_kwh=loads[3] - vent - leak,
        ventilation_kwh=vent,
        infiltration_kwh=leak,
        solar_useful_kwh=loads[1] - loads[0],
        technology_useful_kwh=loads[2] - loads[1],
        people_useful_kwh=loads[3] - loads[2],
        method="Hodinová bilance bez zisků. Přírůstkové zisky se přidávají v pořadí lidé, osvětlení a spotřebiče, slunce skrz sklo. Obálka zahrnuje akumulaci a povrchovou radiační výměnu.",
    )


def envelope_case(zone, schedule):
    """Isolate an envelope change. Keep geometry, optics, systems and the reference unchanged."""
    ranked=guidance.ranking([e.model_dump() for e in schedule.elements])
    if not ranked:
        return zone, {}
    surfaces=[]
    ground=zone.ground
    for surface,e in zip(zone.surfaces,schedule.elements,strict=True):
        if e.kind in ranked and e.u>UN[e.kind]:
            resistance=surface.resistance_m2k_w + 1/UN[e.kind] - 1/e.u
            surface=surface.model_copy(update={"resistance_m2k_w":resistance})
            if e.kind=="ground":
                ground=ground.model_copy(update={"floor_resistance_m2k_w":resistance})
        surfaces.append(surface)
    return zone.model_copy(update={"surfaces":surfaces,"ground":ground}), {k:UN[k] for k in ranked}


def improved_case(zone, services, config, options, a, *, envelope=None):
    recovery = options["recovery"]
    pv = options["pv_kwp"]
    if not recovery and not pv and not envelope:
        return None
    leak = options["air_volume_m3"] * a["infiltration_ach"]
    hours=zone.hours
    service = dict(services["zones"]["Z1"])
    if recovery:
        flow=service["mechanical_flow_m3_h"] if service["fan_count"] else [max(0,h.airflow_m3_h-leak) for h in hours[744:]]
        hours=[h.model_copy(update={"airflow_m3_h":leak+(1-recovery)*flow[(i-744)%8760]}) for i,h in enumerate(hours)]
        service.update(mechanical_flow_m3_h=flow,fan_count=2,fan_sfp_ws_m3=options["fan_sfp_each"])
    inputs = dict(services, zones={"Z1": service})
    if pv:
        inputs["pv_irradiation_w_m2"] = penb_solar.mpo_perez(
            penb_climate.hourly(),
            {"pv": dict(azimuth_deg=options["pv_azimuth_deg"]%360, tilt_deg=options["pv_tilt_deg"])},
            albedo=a["albedo"],
        )["planes"]["pv"]
        config = config.model_copy(
            update={
                "pv": Photovoltaic(
                    capacity_kwp=pv,
                    inverter_kw=pv,
                    performance_ratio=options["pv_performance_ratio"],
                    tilt_deg=options["pv_tilt_deg"],
                    azimuth_deg=options["pv_azimuth_deg"]%360,
                )
            }
        )
    thermal, book = cp.solve(zone.model_copy(update={"hours": hours}), inputs, config)
    return dict(
        annual_cooling_need_kwh=thermal["annual_cooling_need_kwh"],
        annual_heating_need_kwh=thermal["annual_heating_need_kwh"],
        annual_delivered_kwh=book["annual_delivered_kwh"],
        annual_primary_kwh=book["annual_nonrenewable_primary_kwh"],
        pv_generation_kwh=sum(h["pv_kwh"] for h in book["hourly"]),
        fan_energy_kwh=book["end_uses"]["ventilation"],
        thermal_input_sha256=thermal["input_sha256"],
    ), inputs


def prepare_case(values, schedule, perimeter, *, assumptions=None, options=None, manual=False):
    if not supported(values,manual=manual):
        raise ValueError("Souhrnný režim vyžaduje dokončený obytný dům v rozsahu posouzení.")
    a = assumptions or cp.ASSUMPTIONS
    opts = dict(options or calculation_options(schedule, a, {}))
    if not manual:
        opts.update(branches.installed_pv(values))
    opts.setdefault("illuminance_basis", cp.legacy_illuminance_basis(values))
    opts.setdefault("air_volume_basis", "documented" if "air_volume_m3" in opts else "area_times_height")
    opts.setdefault("floor_area_basis", "documented" if "net_floor_area_m2" in opts else "lit_area")
    opts.setdefault("net_floor_area_m2", parts.lighting_total(schedule,opts))
    opts.setdefault("air_volume_m3", opts["net_floor_area_m2"] * a["clear_height_m"])
    return a, opts, cp.build_case(
        values, schedule, perimeter, assumptions=a, group_facades=True, options=opts, manual=manual
    )


def calculate(
    values, schedule, perimeter, *, assumptions=None, options=None, progress=lambda message: None, manual=False,
    auto_measures=False
):
    progress("Počítám hodnocenou budovu z výměr jednotlivých fasád.")
    a, opts, (z, services, cfg, source_sha, schedule) = prepare_case(
        values, schedule, perimeter, assumptions=assumptions, options=options, manual=manual
    )
    thermal, actual = cp.solve(z, services, cfg)
    actual_u = mean_u(
        schedule,
        [e.u for e in schedule.elements],
        thermal["ground"]["steady_coefficient_w_k"],
        schedule.bridge_delta_u,
        reference=False,
        outdoor=opts["design_outdoor_c"],
    )
    progress("Počítám klasifikační referenci a hranice tříd A–G.")
    ref, book = run_reference(z, services, cfg, values["purpose.date"], schedule, a, opts, "classification")
    area = cfg.energy_reference_area_m2
    primary_reference = ref["primary"]["nonrenewable_primary_reference_kwh"]
    classes = penb_assessment_calc.classification(
        actual,
        book,
        area,
        reference_primary=primary_reference,
        mean_u_actual=actual_u,
        mean_u_reference=ref["mean_u"],
    )
    progress("Počítám referenci pro dokončenou budovu a variantu úsporných opatření.")
    existing, _ = run_reference(z, services, cfg, values["purpose.date"], schedule, a, opts, "requirement")
    scenario, targets = z, {}
    assess_package=auto_measures and not (classes["delivered"]["energy_class"]==classes["nonrenewable_primary"]["energy_class"]=="A")
    if assess_package:
        scenario, targets = envelope_case(z, schedule)
    improved = improved_case(scenario, services, cfg, opts, a, envelope=targets)
    if (assess_package and values.get("ventilation.kind")=="natural"
            and not opts["recovery"] and not opts["pv_kwp"]):
        # Compare with the same indicative balanced ventilation package already used by the manual tool.
        # Recalculate the fan load and the classification reference if this package is retained.
        alternative = dict(opts, recovery=0.75)
        candidate = improved_case(scenario, services, cfg, alternative, a, envelope=targets)
        baseline = actual["annual_nonrenewable_primary_kwh"]
        if candidate[0]["annual_primary_kwh"] < min(baseline, improved[0]["annual_primary_kwh"] if improved else baseline):
            improved = candidate
            improved[0]["model_recovery"]=alternative["recovery"]
    variant = None
    if improved:
        variant, improved_inputs = improved
        if targets:
            variant["envelope_targets"]=targets
        variant_reference = ref
        if opts["recovery"] or variant.get("model_recovery"):
            # Residential reference recovery is zero. Keep the original thermal airflow;
            # the changed reference system has two mechanical fans at the prescribed SFP.
            variant_reference, _ = run_reference(
                z, improved_inputs, cfg, values["purpose.date"], schedule, a, opts, "classification"
            )
        variant["classification_reference_kwh"] = variant_reference["primary"][
            "nonrenewable_primary_reference_kwh"
        ]
        variant["energy_class"] = penb_normative.classify(
            "nonrenewable_primary", variant["annual_primary_kwh"], variant["classification_reference_kwh"]
        )["energy_class"]
    progress("Ověřuji využitelné tepelné zisky a ztráty v hodinovém modelu.")
    balance = section_e(z, thermal, a, opts["air_volume_m3"])
    return dict(
        method=METHOD,
        model_sha256=IMPLEMENTATION_SHA,
        status="classified_unsigned_draft",
        legal_basis=DECREE,
        issued=False,
        area=area,
        perimeter_m=perimeter,
        assumptions=a,
        options=opts,
        scenario_sha256=source_sha,
        climate_sha256=penb_climate.EXPECTED_SHA256,
        profile_sha256=penb_profiles.PROFILE_SHA,
        physics_sha256=thermal["implementation_sha256"],
        thermal_input_sha256=thermal["input_sha256"],
        operating_hours=thermal["hours_calculated"],
        annual_cooling_need_kwh=thermal["annual_cooling_need_kwh"],
        annual_heating_need_kwh=thermal["annual_heating_need_kwh"],
        annual_delivered_kwh=actual["annual_delivered_kwh"],
        annual_primary_kwh=actual["annual_nonrenewable_primary_kwh"],
        delivered_per_m2=classes["delivered"]["actual"],
        primary_per_m2=classes["nonrenewable_primary"]["actual"],
        mean_u=actual_u,
        classifications=classes,
        energy_class=classes["nonrenewable_primary"]["energy_class"],
        classification_reference=ref,
        primary_limits=[
            f * primary_reference / area for f in penb_normative.CZ_CLASS_LIMITS["nonrenewable_primary"]
        ],
        existing_reference=existing,
        end_uses_kwh=actual["end_uses"],
        heating_sources=(actual.get("heating_source_dispatch") or {}).get("sources",[]),
        electricity_balance_kwh={k:math.fsum(h[k] for h in actual["hourly"]) for k in
            ("pv_kwh","onsite_regulated_kwh","grid_regulated_kwh","battery_charge_kwh","battery_discharge_kwh","battery_loss_kwh","export_kwh")},
        carriers_kwh=actual["carriers"],
        carrier_factors=actual["carrier_factors"],
        carrier_uses=actual["carrier_end_uses_kwh"],
        primary_carrier_uses=actual["primary_carrier_end_uses_kwh"],
        monthly=actual["monthly"],
        heating_balance=balance,
        useful_dhw_kwh=schedule.water_m3_year * (a["hot_water_c"] - a["cold_water_c"]) * 4180 / 3600,
        service_input_kwh=actual["reference_primary_accounting_kwh"],
        energy_balance_residual_w=thermal["maximum_whole_zone_balance_error_w"],
        recommended=variant,
        elements=schedule.model_dump(),
        facades=facade_totals(schedule.elements),
    )


class Supplement(cp.StrictModel):
    # Null has a precise meaning: the value is absent from the source answers.
    perimeter_m: float | None = Field(gt=0)
    glazing_g: float | None = Field(gt=0, le=1)
    glazed_fraction: float | None = Field(gt=0, le=1)
    fixed_shading: float | None = Field(gt=0, le=1)
    infiltration_ach: float | None = Field(ge=0, le=10)
    clear_height_m: float | None = Field(gt=0, le=20)
    heating_auxiliary_w: float | None = Field(ge=0)
    hot_water_c: float | None = Field(ge=10, le=90)
    cold_water_c: float | None = Field(ge=0, le=30)
    pipe_length_m: float | None = Field(ge=0, le=10000)
    storage_l: float | None = Field(ge=0, le=100000)
    storage_loss_wh_l_day: float | None = Field(ge=0, le=50)
    pipe_loss_wh_m_day: float | None = Field(ge=0, le=2000)
    net_floor_area_m2: float | None = Field(gt=0, le=1e5)
    heated_storeys: list[int] | None = Field(max_length=220)
    air_volume_m3: float | None = Field(gt=0, le=1e7)
    daylight_percent: float | None = Field(ge=0, le=100)
    illuminance_basis: Literal["zone_average", "lit_area_target"]
    proposed_pv_kwp: float | None = Field(gt=0, le=1e5)
    proposed_recovery: bool


class FacadeSchedule(cp.Schedule):
    supplement: Supplement


EXTRA_FIELDS = {
    "net_floor_area_m2": ("zones.areas", "geometry.plans"),
    "air_volume_m3": ("zones.areas", "geometry.plans", "boundaries.contacts"),
    "daylight_percent": ("lighting.details",),
    "storage_loss_wh_l_day": ("dhw.details",),
    "pipe_loss_wh_m_day": ("dhw.details",),
    "perimeter_m": ("boundaries.contacts", "geometry.plans"),
    "glazing_g": ("openings.types",),
    "glazed_fraction": ("openings.types",),
    "fixed_shading": ("shading.details",),
    "infiltration_ach": ("ventilation.kind", "profiles.operation", "boundaries.contacts"),
    "clear_height_m": ("geometry.plans", "zones.areas"),
    "heating_auxiliary_w": ("heating.equipment",),
    "hot_water_c": ("dhw.details",),
    "cold_water_c": ("dhw.details",),
    "pipe_length_m": ("dhw.details",),
    "storage_l": ("dhw.details",),
    "proposed_pv_kwp": ("alternatives.measures",),
}


def prepare(snapshot, job, call, revision):
    values = snapshot["resolved"]
    instructions = (
        "Heated_storeys je úplný seznam podlaží jediné vytápěné zóny podle uzavřených odpovědí, "
        "např. [1,2,3] pro tři vytápěná NP. Pokud není rozsah nebo příslušnost celé výměry k zóně jasná, vrať null. "
        "Illuminance_basis: zone_average pro průměr přes celou plochu po zahrnutí jejího využití; "
        "lit_area_target pro požadavek na právě osvětlené ploše. Nejasný význam uveď v issues. "
        "Daylight_percent je měřený nebo projektový činitel denní osvětlenosti D v procentech. "
        "Odliš jej od bezrozměrné závislosti soustavy na denním světle FD. "
        "Net_floor_area_m2 a air_volume_m3 jsou čistá vnitřní plocha a vnitřní objem vzduchu vytápěné zóny. "
        "Vnější vytápěný objem ani energeticky vztažnou plochu sem nepřebírej. "
        "Infiltration_ach je přirozená výměna za provozu, údaj n50 z tlakové zkoušky sem nepatří. "
        "Měrná ztráta zásobníku je ve Wh/(l·den) a potrubí ve Wh/(m·den), průměr přes celý den provozu. "
        "Při úplném doložení obou složek lze ponechat neznámou účinnost distribuce TV jako null. "
        "Rozměr 0 vyjadřuje výslovně doloženou nepřítomnost prvku. "
        "Údaje do supplement uveď jako null, pokud nejsou v odpovědích přímo číselně doloženy. "
        "Obvod je délka vnější hranice zemní desky v metrech. Do clear_height_m patří čistá výška místnosti. "
        "Glazed_fraction je podíl skla v otvoru, nikoli podíl rámu. Nepřeváděj procenta. "
        "Proposed_recovery je true jen pokud bylo navrženo přidání rekuperace vzduchu. "
        "U plynového kotle použij doložené sezónní účinnosti vztažené k výhřevnosti; jinou nebo nejistou bázi uveď v issues. U přímé elektřiny vyžaduj odporový zdroj. Obě služby musí používat stejný energonositel a zdroj. "
        "Uveď pouze navrženou FVE v kWp. Součty oken dle světových stran tvoří plnohodnotné výměry. "
        "Stěny musí být čisté po odečtu otvorů; při nejasnosti, více zónách, nejednotných optických vlastnostech nebo odlišném profilu než Obyt1 uveď problém v issues."
    )
    signature = penb.digest(snapshot)
    typed = branches.manual_values(values)
    # The schedule validator also checks that numbers were present in the submitted text.
    if typed:
        values = dict(values)
        for key, name, unit in (("heating_generation_pct", "heating.equipment", "%"),
                                 ("storage_l", "dhw.details", "l"), ("hot_water_c", "dhw.details", "°C")):
            if key in typed:
                values[name] = str(values.get(name, "")) + f"\n{key} = {typed[key]} {unit}"
        snapshot = dict(snapshot, resolved=values)
    extra_keys = sorted({k for keys in EXTRA_FIELDS.values() for k in keys})
    mapped = cp.prepare(
        snapshot,
        job,
        call,
        model=FacadeSchedule,
        extra_keys=extra_keys,
        instructions=instructions,
        heat_sources=cp.SIMPLE_HEAT,
    )
    schedule = cp.Schedule.model_validate(mapped.model_dump(exclude={"supplement"}))
    if snapshot.get("building"):
        from .building import check_schedule
        check_schedule(snapshot["building"],schedule)
    assumptions = dict(cp.ASSUMPTIONS)
    if "heating_generation_pct" in typed and schedule.heating_generation_pct != typed["heating_generation_pct"]:
        raise ValueError("Účinnost kotle neodpovídá odpovědi v dotazníku.")
    supplied = mapped.supplement.model_dump(exclude_none=True)
    if guidance.MEASURES in snapshot.get("building", {}).get("automatic", {}):
        # A suggestion is not an installed system or a specified PV capacity.
        supplied.pop("proposed_pv_kwp", None)
        supplied.pop("proposed_recovery", None)
    supplied.update({k: typed[k] for k in ("storage_l", "hot_water_c", "pipe_loss_operation") if k in typed})
    for k, value in supplied.items():
        if k not in EXTRA_FIELDS:
            continue
        literals = " ".join(str(values.get(field, "")) for field in EXTRA_FIELDS[k])
        if not any(
            math.isclose(x, value, abs_tol=1e-8) for x in cp.documented_numbers(literals)
        ):
            raise ValueError(f"Nedoložená hodnota {k} = {value}.")
        if k in assumptions:
            assumptions[k] = value
    if assumptions["hot_water_c"] <= assumptions["cold_water_c"]:
        raise ValueError("Špatné pořadí teplot teplé a studené vody.")
    options = calculation_options(schedule, assumptions, supplied)
    options.update(branches.installed_pv(values))
    apply_room_schedules(snapshot, supplied, assumptions, options)
    return dict(
        method=METHOD,
        snapshot_sha256=signature,
        revision=revision,
        schedule=schedule.model_dump(),
        perimeter_m=supplied.get("perimeter_m") or cp.perimeter_from_answers(values),
        assumptions=assumptions,
        options=options,
        explicit_supplement=supplied,
    )


def apply_room_schedules(snapshot, supplied, assumptions, options):
    pins = snapshot.get("building", {}).get("plan", {}).get("pins")
    takeoff = (plan_rooms.takeoff(snapshot) if pins else
               room_areas.from_drawings(snapshot.get("pages", []), supplied.get("heated_storeys")))
    if not takeoff:
        return
    options["room_takeoff"] = takeoff
    if pins:
        options["net_floor_area_m2"] = takeoff["net_floor_area_m2"]
    options.setdefault("net_floor_area_m2", takeoff["net_floor_area_m2"])
    if "clear_height_m" not in supplied and "clear_height_m" in takeoff:
        assumptions["clear_height_m"] = takeoff["clear_height_m"]
    # A directly specified daylight factor describes the whole assessed lighting zone.
    # A room share only informs the fallback and requires matching zone boundaries.
    if options.get("daylight_percent") is None and math.isclose(
        options["net_floor_area_m2"], takeoff["net_floor_area_m2"], abs_tol=0.1
    ):
        options["windowed_floor_fraction"] = takeoff["windowed_floor_fraction"]


def run_job(doc, snapshot, job, progress):
    folder = records.directory(doc.id)
    params = records.read(folder / "facades-prepared.json")
    if (
        not params
        or params["method"] != METHOD
        or params["revision"] != doc.revision
        or params["snapshot_sha256"] != penb.digest(snapshot)
        or penb.digest(params) != job["inputs_sha256"]
    ):
        raise ValueError("Připravený soupis fasád neodpovídá aktuálním odpovědím.")
    if job.get("reviewed_drawings"):
        reviewed = room_areas.ReviewedDrawings.model_validate(job["reviewed_drawings"]).checked(doc.evidence)
        params["reviewed_drawings"] = reviewed
        # Rebuild from sealed, explicit values so a newer review replaces all earlier derived values.
        supplied = params["explicit_supplement"]
        params["assumptions"] = dict(params["assumptions"], clear_height_m=supplied.get("clear_height_m", cp.ASSUMPTIONS["clear_height_m"]))
        params["options"] = calculation_options(cp.Schedule.model_validate(params["schedule"]), params["assumptions"], supplied)
        params["options"].update(branches.installed_pv(snapshot["resolved"]))
        apply_room_schedules(reviewed, dict(supplied, heated_storeys=reviewed["heated_storeys"]),
                             params["assumptions"], params["options"])
    if guidance.DATE in snapshot.get("building", {}).get("automatic", {}):
        day=job.get("generation_day") or guidance.today()
        snapshot=dict(snapshot, resolved=dict(snapshot["resolved"], **{guidance.DATE:day}))
    return render_job(doc, snapshot, params, job, progress)


def render_job(doc, snapshot, params, job, progress, *, manual=False):
    from . import facade_report

    folder = records.directory(doc.id)
    automatic = snapshot.get("building", {}).get("automatic", {})
    result = calculate(
        snapshot["resolved"],
        (cp.ManualSchedule if manual else cp.Schedule).model_validate(params["schedule"]),
        params["perimeter_m"],
        assumptions=params["assumptions"],
        options=params["options"],
        manual=manual,
        auto_measures=guidance.MEASURES in automatic,
        progress=lambda msg: progress(job, msg),
    )
    if automatic:
        values = snapshot["resolved"].copy()
        if guidance.MEASURES in automatic:
            values[guidance.MEASURES]=guidance.measures(values,params["schedule"]["elements"],result["classifications"])
        snapshot=dict(snapshot,resolved=values)
        result["automatic"]={k:dict(row,value=values[k]) for k,row in automatic.items()}
        result["assessment_date"]=values[guidance.DATE]
    result.update(
        snapshot_sha256=params["snapshot_sha256"],
        inputs_sha256=penb.digest(params),
        explicit_supplement=params["explicit_supplement"],
    )
    folder = folder / "facades" / job["id"]
    records.write(folder / "vypocet.json", result)
    records.write(
        folder / "vstupy.json",
        dict(
            params,
            resolved=snapshot["resolved"],
            automatic=result.get("automatic", {}),
            plan_selection=snapshot.get("building", {}).get("plan", {}).get("pins", []),
            estimates=snapshot.get("estimates", {}),
            source_inventory_sha256=snapshot["source_sha"],
            documents=[
                {"filename": item["filename"], "sha256": item["sha256"]}
                for item in doc.evidence
                if not item.get("studio_answers") and not item.get("sketch_original_id")
            ],
        ),
    )
    photo = next(
        (
            x
            for x in doc.evidence
            if x.get("studio_role") == "photo"
            and Path(x["filename"]).suffix.lower() in {".jpg", ".jpeg", ".png"}
        ),
        None,
    )
    photo_path = native.evidence_path(doc.id, photo["id"])[1] if photo else None
    filenames = [
        x["filename"]
        for x in doc.evidence
        if not x.get("sketch_original_id") and not x.get("studio_answers")
    ]
    if manual:
        filenames.insert(0, "Ruční zadání specialisty")
    facade_report.create(
        folder / "penb.pdf", snapshot["resolved"], result, photo=photo_path, sources=filenames
    )
    import fitz

    with fitz.open(folder / "penb.pdf") as pdf:
        text = "\n".join(p.get_text() for p in pdf)
        titles = (
            "A Identifikační",
            "B Celková dodaná",
            "C Primární energie",
            "D Roční průběh",
            "E Bilance tepelných",
            "F Obálka budovy",
            "G Technické systémy",
            "H Doporučená opatření",
            "I Přehled plnění",
            "J Ostatní údaje",
            "K Energetický specialista",
        )
        label = f"Výsledná třída {result['energy_class']} · {facade_report.n(result['primary_per_m2'], 2)}"
        if (
            len(pdf) < 2
            or not all(title in " ".join(text.split()) for title in titles)
            or label not in " ".join(pdf[0].get_text().split())
        ):
            raise ValueError("PDF neobsahuje všechny oddíly průkazu a vypočtenou třídu.")
    return dict(
        method=METHOD,
        snapshot_sha256=params["snapshot_sha256"],
        hashes={
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in ("penb.pdf", "vypocet.json", "vstupy.json")
        },
    )
