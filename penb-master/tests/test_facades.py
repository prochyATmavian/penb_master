"""Area-only geometry, reference and output regressions. No Codex or specialist PDF in the solver."""

import json
from pathlib import Path

import pytest

from studio import contract, comparison as cp, facades


CASE = Path(__file__).resolve().parents[1] / "overeni" / "trebonska-672"
pytestmark = pytest.mark.skipif(
    not (CASE / "02-zdroje-odpovedi.json").is_file(),
    reason="Vyžaduje místní podklady k ověření Třeboňské.",
)


@pytest.fixture(scope="module")
def sample():
    rows = json.loads((CASE / "02-zdroje-odpovedi.json").read_text())["fields"]
    values = {k: contract.normalize(contract.INDEX[k], r["value"]) for k, r in rows.items()}
    params = json.loads((CASE / "03-vstupy-jadra.json").read_text())
    schedule = cp.Schedule.model_validate(params["schedule"])
    options = facades.calculation_options(
        schedule, params["assumptions"], {"proposed_recovery": True, "proposed_pv_kwp": 15.0}
    )
    return values, schedule, params, options


def test_repartition_of_windows_preserves_azimuth_type_and_net_wall_area(sample):
    _, schedule, _, _ = sample
    rows = list(schedule.elements)
    index = next(i for i, e in enumerate(rows) if e.kind == "window")
    e = rows.pop(index)
    rows.extend([e.model_copy(update={"area": e.area / 2})] * 2)
    assert cp.grouped_elements(reversed(rows)) == cp.grouped_elements(schedule.elements)
    totals = {f["direction"]: f for f in facades.facade_totals(rows)}
    assert totals["SE"]["window"] == pytest.approx(87.2)
    assert totals["NE"]["door"] == pytest.approx(4.2)
    assert totals["S"]["window"] == 0
    assert sum(f["window"] for f in totals.values()) == pytest.approx(259.1)
    assert sum(f["wall"] for f in totals.values()) == pytest.approx(1039.7)
    assert sum(f["gross"] for f in totals.values()) == pytest.approx(1303.0)


def test_real_annual_classification_and_balances(sample):
    values, schedule, params, options = sample
    result = facades.calculate(
        values, schedule, params["perimeter_m"], assumptions=params["assumptions"], options=options
    )
    actual = result["annual_primary_kwh"]
    assert sum(sum(row.values()) for row in result["primary_carrier_uses"].values()) == pytest.approx(
        actual
    )
    assert result["annual_delivered_kwh"] == pytest.approx(
        sum(m["delivered_kwh"] for m in result["monthly"])
    )
    assert result["annual_heating_need_kwh"] == pytest.approx(74927.95, abs=0.02)
    assert result["primary_per_m2"] == pytest.approx(127.6709, abs=0.001)
    assert result["end_uses_kwh"]["lighting"] == pytest.approx(21831.876)
    ref = result["classification_reference"]
    existing = result["existing_reference"]
    assert ref["rules"]["envelope_reduction_factor"] == 0.7
    assert existing["rules"]["envelope_reduction_factor"] == 1.0
    assert ref["annual_heating_need_kwh"] < existing["annual_heating_need_kwh"]
    assert (
        len({result["thermal_input_sha256"], ref["thermal_input_sha256"], existing["thermal_input_sha256"]})
        == 3
    )
    assert result["operating_hours"] == ref["operating_hours"] == 8760
    assert result["primary_limits"][2] < result["primary_per_m2"] <= result["primary_limits"][3]
    assert result["energy_class"] == "D"
    assert result["classifications"]["cooling"]["energy_class"] is None
    b = result["heating_balance"]
    assert (
        b["envelope_kwh"]
        + b["ventilation_kwh"]
        + b["infiltration_kwh"]
        - b["solar_useful_kwh"]
        - b["people_useful_kwh"]
        - b["technology_useful_kwh"]
    ) == pytest.approx(result["annual_heating_need_kwh"])
    assert result["recommended"]["annual_primary_kwh"] < actual
    assert (
        result["recommended"]["classification_reference_kwh"]
        != ref["primary"]["nonrenewable_primary_reference_kwh"]
    )
    assert result["recommended"]["fan_energy_kwh"] > 0
    assert result["recommended"]["pv_generation_kwh"] > 0
    assert not result["issued"]


def test_different_heat_supplier_changes_class_without_rewriting_reference(sample):
    values, schedule, params, _ = sample
    values = dict(values)
    values["heating.network"] = "Účinná soustava s více než 80 % OZE, faktor 0,1."
    schedule = schedule.model_copy(update={"carrier": "district_renewable_over_80"})
    z, services, cfg, _, physical = cp.build_case(
        values, schedule, params["perimeter_m"], group_facades=True
    )
    _, ledger = cp.solve(z, services, cfg)
    ref, book = facades.run_reference(
        z,
        services,
        cfg,
        values["purpose.date"],
        physical,
        params["assumptions"],
        facades.calculation_options(schedule, params["assumptions"], {}),
        "classification",
    )
    primary = ref["primary"]["nonrenewable_primary_reference_kwh"]
    assert ledger["annual_nonrenewable_primary_kwh"] / primary < 0.8
    assert (
        facades.penb_normative.classify(
            "nonrenewable_primary", ledger["annual_nonrenewable_primary_kwh"], primary
        )["energy_class"]
        == "A"
    )
    assert ref["annual_delivered_kwh"] == book["annual_delivered_kwh"]
    assert primary / values["reference_area.area"] == pytest.approx(73.99809, abs=0.0001)


def test_references_and_explicit_water_dimensions(sample):
    values, schedule, params, _ = sample
    assert facades.supported(values)
    assert not facades.supported(dict(values, **{"purpose.state": "proposed"}))
    assert not facades.supported(dict(values, **{"cooling.present": "yes"}))
    o = facades.calculation_options(
        schedule, params["assumptions"], {"storage_l": 800, "pipe_length_m": 64.2}
    )
    assert (o["reference_storage_l"], o["reference_pipe_length_m"]) == (800, 64.2)
    assert o["recovery"] == o["pv_kwp"] == 0


def test_hourly_lighting_uses_area_once_and_distinguishes_daylight_from_control(sample):
    _, schedule, _, _ = sample
    schedule = schedule.model_copy(update=dict(lit_area=1, illuminance_lx=75, light_type_factor=1,
        light_control_factor=1, light_maintenance_factor=1, light_daylight_factor=0.8))
    profile = [dict(illuminance_lx=150, lighting_usage=u) for u in (0.25, 0.75, 0)]
    weather = [dict(illuminance_lx=lux) for lux in (0, 10000, 0)]
    def run(basis, daylight, lux):
        return cp.facade_lighting(schedule.model_copy(update={"illuminance_lx": lux}), profile,
                                  weather, {"lighting_w_m2_lx": 1}, basis, daylight)

    nominal = run("lit_area_target", None, 150)
    assert nominal == pytest.approx([0.0375, 0.1125 * 0.8, 0])
    assert run("zone_average", None, 75) == pytest.approx(nominal)
    assert run("zone_average", 2, 75) == pytest.approx([0.0375, 0, 0])
    assert run("zone_average", 0, 75) == pytest.approx([0.0375, 0.1125, 0])


def test_documented_air_volume_and_water_losses_reach_physical_solver(sample):
    values, schedule, params, _ = sample
    supplied = dict(net_floor_area_m2=1300, air_volume_m3=3600, storage_l=800,
                    storage_loss_wh_l_day=4, pipe_length_m=60, pipe_loss_wh_m_day=100)
    opts = facades.calculation_options(schedule, params["assumptions"], supplied)
    # A full dimensioned water system can also be evaluated without aggregate efficiency.
    schedule = schedule.model_copy(update={"dhw_distribution_pct": None})
    z, services, config, _, _ = cp.build_case(values, schedule, params["perimeter_m"],
                                                group_facades=True, options=opts)
    assert z.floor_area_m2 == 1300
    assert z.hours[744].airflow_m3_h == pytest.approx(3600 * (0.3 + 0.1))
    _, book = cp.solve(z, services, config)
    useful = schedule.water_m3_year * (55 - 10) * 4180 / 3600
    losses = 365 * (800 * 4 + 60 * 100) / 1000
    assert book["end_uses"]["dhw"] == pytest.approx((useful + losses) / 0.98)
    assert cp.water_losses(dict(storage_l=800, pipe_length_m=60)) is None
    with pytest.raises(ValueError, match="účinnost rozvodu TV"):
        cp.build_case(values, schedule, params["perimeter_m"], group_facades=True)


@pytest.mark.parametrize(
    ("heat", "carrier", "kind"), [("gas", "gas", "boiler"), ("electric", "electricity", "resistance")]
)
def test_shared_single_source_uses_the_same_facade_geometry(sample, heat, carrier, kind):
    values, schedule, params, _ = sample
    values = dict(values, **{"heating.kind": heat})
    values.pop("heating.network")
    schedule = schedule.model_copy(update={"carrier": carrier})
    assert facades.supported(values)
    zone, services, config, _, _ = cp.build_case(
        values, schedule, params["perimeter_m"], group_facades=True
    )
    assert config.heating.kind == config.hot_water.generator.kind == kind
    assert config.heating.carrier == config.hot_water.generator.carrier == carrier
    _, book = cp.solve(zone, services, config)
    assert book["carriers"][carrier] > 0 and "district_other" not in book["carriers"]
    assert sum(book["carriers"].values()) == pytest.approx(book["annual_delivered_kwh"])


def test_published_sample_files_agree_with_the_live_run():
    import hashlib
    import fitz

    run = json.loads((CASE / "05-overeni-pruchodu.json").read_text())
    inputs = json.loads((CASE / "05-vstupy.json").read_text())
    result = json.loads((CASE / "05-vypocet.json").read_text())
    assert len(inputs["documents"]) == 21
    assert all("PENB - BD" not in file["filename"] for file in inputs["documents"])
    assert result["snapshot_sha256"] == inputs["snapshot_sha256"]
    assert run["questions_after"] == len(set(run["answered"])) == 41
    assert run["output"]["energy_class"] == result["energy_class"]
    for name, file in (
        ("penb.pdf", "05-PENB-master.pdf"),
        ("vypocet.json", "05-vypocet.json"),
        ("vstupy.json", "05-vstupy.json"),
    ):
        assert hashlib.sha256((CASE / file).read_bytes()).hexdigest() == run["download_sha256"][name]
    with fitz.open(CASE / "05-PENB-master.pdf") as pdf:
        assert f"Výsledná třída {result['energy_class']}" in pdf[0].get_text()
        assert "K Energetický specialista" in pdf[-1].get_text()
    assert result["energy_balance_residual_w"] < 1e-4

    updated = json.loads((CASE / "07-vypocet.json").read_text())
    assert updated["snapshot_sha256"] == result["snapshot_sha256"]
    assert updated["inputs_sha256"] == result["inputs_sha256"]
    assert updated["model_sha256"] != result["model_sha256"]
    with fitz.open(CASE / "07-PENB-master.pdf") as pdf:
        assert len(pdf) == 12
        assert f"Výsledná třída {updated['energy_class']}" in pdf[0].get_text()
        assert "D neznámé" in pdf[10].get_text()


def test_interview_installed_pv_charges_battery_without_manual_mode(sample):
    values, schedule, params, previous = sample
    with_pv = dict(values, **{
        "renewables.pv":"yes", "renewables.layout":"single",
        "renewables.pv_kwp":20, "renewables.inverter_kw":17,
        "renewables.tilt":30, "renewables.azimuth":180, "renewables.performance_pct":82,
        "renewables.battery":"yes","renewables.battery_kw":6, "renewables.battery_kwh":12,
        "renewables.charge_pct":95, "renewables.discharge_pct":94})
    assert not facades.supported({**with_pv, "renewables.layout":"complex"})
    result=facades.calculate(with_pv, schedule, params["perimeter_m"], assumptions=params["assumptions"])
    assert result["energy_class"] in "ABCDEFG"
    energy=result["electricity_balance_kwh"]
    assert energy["pv_kwh"] > energy["battery_charge_kwh"] > energy["battery_discharge_kwh"] > 0
    assert result["options"]["installed_pv_kwp"]==20
    assert result["options"]["pv_kwp"]==0
    print("PV scenario",result["energy_class"],{k:round(v,1) for k,v in energy.items()})


def test_v2_measures_are_a_separate_calculated_scenario(sample):
    values,schedule,params,_=sample
    options=facades.calculation_options(schedule,params["assumptions"],{})
    result=facades.calculate(values,schedule,params["perimeter_m"],assumptions=params["assumptions"],
                             options=options,auto_measures=True)
    assert result["energy_class"]=="D"
    assert result["primary_per_m2"]==pytest.approx(127.6709,abs=.001)
    package=result["recommended"]
    assert package["envelope_targets"]=={"wall":.30}
    assert package["model_recovery"]==.75 and package["fan_energy_kwh"]>0
    assert package["energy_class"]=="C"
    assert package["annual_primary_kwh"]<result["annual_primary_kwh"]
    assert not options["recovery"] and not options["pv_kwp"]
