"""Porovnání aktuálního jádra s původními hodinovými výstupy DEKSOFTu.

Z kořene PENB master: PYTHONPATH=. OPENBLAS_NUM_THREADS=1 \
    '../semestrální projekt/.venv/bin/python' overeni/deksoft/overit.py
"""
import gzip
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from openpyxl import load_workbook

from studio import comparison as cp, facades
from studio.engine import ENGINE

HERE = Path(__file__).resolve().parent
SITE = HERE.parent / "trebonska-672" / "08-vstupy.json"
CASE = ENGINE / "artifacts/penb-iso-closure-2026-10-30"
ARCHIVE = (CASE / "vendor-common-inputs/own-intake/e2e008/control009/data/penb-pipeline"
           / "45542fda-92ec-48f2-8bb7-67fec1cfbdee/7cbf0cca-1803-4e7e-bd33-ce1c434a0d68")
NATIVE = CASE / "root-dek"
ROLES = {"actual": ("actual", None), "reference": ("reference-classification", "classification"),
         "reference_requirement": ("reference-requirement", "requirement")}


def load(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as stream:
            return json.load(stream)
    return json.loads(path.read_text())


def subset(record, neutral, fields, label):
    # Coupled-zone archives carry additional metadata. Reject enabled physics the
    # single-zone API cannot express, including per-hour changes of setpoints/gains.
    extra = {k: v for k, v in record.items() if k not in fields}
    if extra != neutral:
        raise ValueError(f"{label}: nepodporované rozšíření {extra}")
    return {k: v for k, v in record.items() if k in fields}


def single_zone(building, reference):
    if len(building["zones"]) != 1 or any(building[k] for k in (
        "partitions", "internal_masses", "air_links", "thermal_links", "external_unconditioned",
        "directed_airflow",
    )):
        raise ValueError("Kontrolní případ vyžaduje jedinou nezávislou zónu.")
    raw = building["zones"][0]
    recovery = raw["reference_ventilation_recovery"]
    if recovery is not None and (not reference or recovery["sensible_efficiency"] != 0):
        raise ValueError("Nenulové zpětné získávání tepla nelze vypustit z tepelné bilance.")
    z = subset(raw, dict(id="Z1", unconditioned=False, pressure_infiltration=None,
               ventilation_heat_recovery=None, reference_ventilation_recovery=recovery),
               cp.epb_research.Zone.model_fields, "zóna")
    if z["cooling_capacity_w"] != 0:
        raise ValueError("V tomto případu je chlazení vypnuté.")
    z["surfaces"] = [subset(s, dict(buffer_id=None, ground_role=None, monthly_boundary_c=None,
                                    boundary_basis=None), cp.epb_research.Surface.model_fields, "plocha")
                     for s in z["surfaces"]]
    hour_type = cp.epb_research.HourlyZone.model_fields["hours"].annotation.__args__[0]
    z["hours"] = [subset(h, dict(heating_enabled=True, cooling_enabled=False, wind_speed_m_s=None,
        internal_convective_fraction=None, mechanical_airflow_m3_h=0.,
        reference_ventilation_airflow_m3_h=h["airflow_m3_h"] if reference else 0.),
        hour_type.model_fields, "hodina") for h in z["hours"]]
    return cp.epb_research.Zone.model_validate(z)


def vendor_hours(path, solar=False):
    specs = {"Z1": {"need": "Phi_HC_ld_un_ztc_t"}, "K1": {"heat_gas": "Q_H_gen", "water_gas": "Q_W_gen"},
             "Z1-L1": {"lighting": "Qel_item"}}
    if solar:
        specs["Z1"]["solar"] = "Phi_sol_ztc_t"
    out = {}
    book = load_workbook(path, data_only=True, read_only=True)
    try:
        for sheet, columns in specs.items():
            rows = iter(book[sheet].values)
            next(rows)
            names = next(rows)
            next(rows)
            indexes = {key: names.index(value) for key, value in columns.items()}
            out.update({key: [] for key in columns})
            for i, row in enumerate(rows, 1):
                if row[0] != i:
                    raise ValueError(f"{path.name} {sheet}: chybná hodinová řada")
                for key, col in indexes.items():
                    value = row[col]
                    if not isinstance(value, (int, float)) or not math.isfinite(value):
                        raise ValueError(f"{sheet}, řádek {i+3}, {key}: nečíselná hodnota")
                    out[key].append(value)
    finally:
        book.close()
    if any(len(series) != 8760 for series in out.values()):
        raise ValueError("Export musí obsahovat celý rok.")
    return {k: np.asarray(v) / 1000 for k, v in out.items()}  # Wh in each one-hour step -> kWh


def pair(own, vendor):
    return dict(master=float(own), deksoft=float(vendor), difference=float(own - vendor),
                percent=float((own / vendor - 1) * 100) if vendor else None)


def role_case(zone, services, cfg, purpose, capacity, vendor):
    zone = zone.model_copy(update={"air_capacity_wh_m3k": capacity})
    thermal, book = cp.solve(zone, services, cfg, reference_purpose=purpose)
    hourly = np.array([max(h["power_w"], 0) / 1000 for h in thermal["hourly"]])
    months = np.array([h.month for h in zone.hours[zone.warmup_hours:]])
    assert len(months) == len(hourly) == 8760
    diff = hourly - vendor["need"]
    fuel = book["carrier_end_uses_kwh"]["gas"]
    sums = dict(need=thermal["annual_heating_need_kwh"], heat_gas=fuel["heating"],
                water_gas=fuel["dhw"], lighting=book["end_uses"]["lighting"])
    if "solar" in vendor:
        sums["solar"] = thermal["annual_balance"]["transmitted_solar_kwh"]
    results = dict(annual_kwh={k: pair(v, vendor[k].sum()) for k, v in sums.items()},
        heating_hourly_w=dict(count=len(diff), max_abs=float(np.max(np.abs(diff))*1000),
                              rms=float(np.sqrt(np.mean(diff**2))*1000)),
        heat_monthly_kwh=[pair(hourly[months == m].sum(), vendor["need"][months == m].sum())
                          for m in range(1, 13)],
        physical_input_sha256=thermal["input_sha256"], solver_sha256=thermal["implementation_sha256"])
    return results, book


def reference_primary(book, need, cfg):
    return facades.penb_czech.reference_primary(facades.penb_czech.ReferencePrimary(
        purpose="classification", requirement_regime=cfg.requirement_reference_regime,
        zones=[dict(id="Z1", residential=True, reference_area_m2=cfg.energy_reference_area_m2,
                    reference_heating_need_kwh=need)],
        reference_delivered_by_end_use_kwh=book["reference_primary_accounting_kwh"],
    ))["nonrenewable_primary_reference_kwh"]


def indicators(roles, books, cfg, xml):
    area = cfg.energy_reference_area_m2
    assert area == float(xml.findtext("energetickyVztaznaPlochaBudovy"))
    actual, ref = books["actual"], books["reference"]
    ref_primary = reference_primary(ref, roles["reference"]["annual_kwh"]["need"]["master"], cfg)
    primary = actual["annual_nonrenewable_primary_kwh"]
    grade = facades.penb_normative.classify("nonrenewable_primary", primary, ref_primary)["energy_class"]
    items = {"delivered": (actual["annual_delivered_kwh"], "celkovaDodanaEnergie"),
             "primary": (primary, "neobnovitelnaPrimarniEnergie"),
             "reference_delivered": (ref["annual_delivered_kwh"], "celkovaDodanaEnergieRef"),
             "reference_primary": (ref_primary, "neobnovitelnaPrimarniEnergieRef")}
    return dict(per_m2={k: pair(v / area, float(xml.findtext(tag))) for k, (v, tag) in items.items()},
                energy_class=dict(master=grade, deksoft=xml.find("neobnovitelnaPrimarniEnergie").attrib["zatrideni"]))


def window_control(capacities, source_paths):
    root = ENGINE / "artifacts/penb-solar-bridge-2026-10-28"
    data = root / "engine001/artifacts/full001/data"
    archive = (data / "penb-assessments/2767daeb-1b8d-4156-a80c-93421b552394"
               / "f9046bbc-b53a-4d40-8d98-7d3c84081479")
    facts = (data / "evidence/2767daeb-1b8d-4156-a80c-93421b552394"
             / "d5f5e4f8-999e-4be2-916f-a469cfdd9ca4/source-specification.txt")
    text = facts.read_text()
    spec = json.loads(text[text.index("\n{"):])["solar"]
    geo, opt = spec["geometry"]["window"], spec["optics"]
    series = cp.penb_solar.mpo_perez(cp.penb_climate.hourly(), {"window": dict(
        azimuth_deg=geo["azimuth_north_clockwise_deg"], tilt_deg=geo["tilt_deg"])},
        albedo=spec["solar"]["ground_reflectivity"])["planes"]["window"]
    cfg = cp.Assessment.model_validate(load(archive / "configuration.json"))
    services = load(archive / "services.json.gz")
    source_paths.extend((facts, archive / "configuration.json", archive / "services.json.gz"))
    protocol = root / "deksoft/baseline300/protokol-penb-1008672.txt"
    source_paths.extend((protocol, root / "deksoft/baseline300/protokol-zastineni-referencni-1008672.txt"))
    matches = re.findall(r"kWh/m2\.rok\nBudova jako celek\n([\d,]+)\n([\d,]+)\n(?:NE|ANO)", protocol.read_text())
    delivered_values, primary_values = matches
    printed = [float(v[0].replace(",", ".")) for v in (delivered_values, primary_values)]
    result = {}
    for role, name, purpose in [("actual", "hodnocena_budova", None),
                                ("reference", "referencni_budova_klasifikace", "classification")]:
        physical = archive / (role + "-physical-input.json.gz")
        workbook = root / "deksoft/baseline300" / f"data_{name}_1008672.xlsx"
        source_paths.extend((physical, workbook))
        zone = single_zone(load(physical), reference=bool(purpose))
        window, = (s for s in zone.surfaces if s.kind == "window")
        assert all(s.solar_absorptance == 0 for s in zone.surfaces)
        assert abs(window.area_m2 - geo["width_m"] * geo["height_m"]) < 1e-10
        g = opt["reference_glass_g"] if purpose else opt["normal_incidence_glass_g"]
        transmittance = (g * opt["incidence_correction"] * opt["glazing_fraction"]
                         * spec["shading"]["combined_fixed_obstacle_factor"])
        assert abs(window.window_solar_transmittance - transmittance) < 1e-12
        # Independently recreate the solar boundary from the climate file as the facade
        # workflow does. Include December warm-up when operating the reference blind.
        incident = list(series[-zone.warmup_hours:]) + list(series)
        if purpose:
            factors = facades.penb_shading.manual_factors(incident)["factors"]
            incident = [v * f for v, f in zip(incident, factors, strict=True)]
        hours = [h.model_copy(update={"irradiation_w_m2": {**h.irradiation_w_m2, window.solar_plane: v}})
                 for h, v in zip(zone.hours, incident, strict=True)]
        zone = zone.model_copy(update={"hours": hours})
        vendor = vendor_hours(workbook, solar=True)
        solar_input = np.array(incident[zone.warmup_hours:]) * window.area_m2 * transmittance
        result[role] = dict(solar_max_hourly_difference_w=float(np.max(abs(solar_input - 1000*vendor["solar"]))))
        for mode, capacity in capacities.items():
            result[role][mode], book = role_case(zone, services, cfg, purpose, capacity, vendor)
            if role == "actual":
                result[role][mode]["per_m2_printed_2_decimals"] = {
                    "delivered": pair(book["annual_delivered_kwh"] / cfg.energy_reference_area_m2, printed[0]),
                    "primary": pair(book["annual_nonrenewable_primary_kwh"] / cfg.energy_reference_area_m2, printed[1])}
        if purpose:
            unshaded = np.asarray(series) * window.area_m2 * transmittance
            lit = np.asarray(series) > 1
            ratios, counts = np.unique(np.round(1000 * vendor["solar"][lit] / unshaded[lit], 6), return_counts=True)
            result[role]["observed_relative_to_open_window"] = [
                dict(ratio=float(ratio), hours=int(n)) for ratio, n in zip(ratios, counts, strict=True)]
            result[role]["master_closed_ratio"] = min(factors)
    return result


def main():
    inputs = load(SITE)
    z, services, cfg, _, schedule = cp.build_case(inputs["resolved"], cp.Schedule.model_validate(inputs["schedule"]),
        inputs["perimeter_m"], assumptions=inputs["assumptions"], options=inputs["options"], group_facades=True)
    # First value comes from the live building adapter; second from an independently archived air balance.
    air_plan = CASE / "root-comparison/air-substitution002/plan.json"
    capacities = {"master_facades": z.air_capacity_wh_m3k, "same_air": load(air_plan)["diagnostic_capacity"]}
    site = {}
    system_check = {}
    for mode, capacity in capacities.items():
        local = z.model_copy(update={"air_capacity_wh_m3k": capacity})
        th, book = cp.solve(local, services, cfg)
        if mode == "master_facades":
            # Section E of certificate 734178.0 gives 92.8 MWh; only for the separate
            # downstream test. The district system here has constant efficiencies.
            scale = 92800 / th["annual_heating_need_kwh"]
            measured = {"hourly": [{"zones": {"Z1": dict(h, power_w=h["power_w"] * scale)}}
                                   for h in th["hourly"]]}
            downstream = cp.penb_systems.calculate(measured, services, cfg)
            system_check = dict(input_useful_heating_kwh=92800, printed_delivered_heating_MWh=124,
                                master_delivered_heating_MWh=downstream["end_uses"]["heating"]/1000,
                                clock="Own hourly distribution scaled to printed annual need; downstream comparison only")
        reference, _ = facades.run_reference(local, services, cfg, inputs["resolved"]["purpose.date"], schedule,
                                              inputs["assumptions"], inputs["options"], "classification")
        rp = reference["primary"]["nonrenewable_primary_reference_kwh"]
        site[mode] = dict(heat_need_kwh=th["annual_heating_need_kwh"],
            delivered_per_m2=book["annual_delivered_kwh"]/cfg.energy_reference_area_m2,
            primary_per_m2=book["annual_nonrenewable_primary_kwh"]/cfg.energy_reference_area_m2,
            energy_class=facades.penb_normative.classify("nonrenewable_primary", book["annual_nonrenewable_primary_kwh"], rp)["energy_class"])
    cfg = cp.Assessment.model_validate(load(ARCHIVE / "configuration.json"))
    services = load(ARCHIVE / "services.json.gz")
    xml = ET.parse(NATIVE / "enex.xml").getroot()
    results = {mode: {} for mode in capacities}
    books = {mode: {} for mode in capacities}
    source_paths = [SITE, air_plan, CASE / "vendor-common-inputs/own-intake/authored-source004.txt",
                    NATIVE / "enex.xml", *NATIVE.glob("*-calculated.dkp"), ARCHIVE / "configuration.json",
                    ARCHIVE / "services.json.gz", CASE / "vendor-common-inputs/predeclared-comparison-policy.json"]
    for role, (native, purpose) in ROLES.items():
        path = ARCHIVE / (role + "-physical-input.json.gz")
        workbook = NATIVE / (native + ".xlsx")
        source_paths.extend((path, workbook))
        zone = single_zone(load(path), reference=bool(purpose))
        vendor = vendor_hours(workbook)
        for mode, capacity in capacities.items():
            results[mode][role], books[mode][role] = role_case(zone, services, cfg, purpose, capacity, vendor)
    for mode in capacities:
        results[mode]["indicators"] = indicators(results[mode], books[mode], cfg, xml)
    windows = window_control(capacities, source_paths)
    source_paths.append(next(SITE.parents[2].glob("test*/PENB*/*.pdf")))
    report = dict(trebonska_heating_system_at_printed_need=system_check, window_control=windows, case="SC1D0_COMMON_P023_SITE300_20261030", air_capacity_Wh_m3K=capacities,
        sources={str(p.relative_to(ENGINE) if p.is_relative_to(ENGINE) else p.relative_to(HERE.parent.parent)):
                 hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths},
        facade_implementation_sha256=facades.IMPLEMENTATION_SHA, controlled=results, trebonska_sensitivity=site)
    (HERE / "vysledky.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
