"""Build the read-only example offline. No private files, project IDs or agent calls.

Run with PYTHONPATH=. and the usual REBUILD_ROOT. Technical quantities are
transcribed from the reviewed example. All prose and identifiers are new.
"""
import json
from pathlib import Path
from studio import comparison, contract, facades, facade_report, server

TARGET = Path(__file__).resolve().parents[1] / "studio" / "demo_data"
ANSWERS = {
    "identity.address": "Bytový dům A · anonymizovaná ukázka",
    "identity.parcel": "Katastrální území a číslo parcely jsou v ukázce skryté.",
    "identity.period": "Dům byl dokončen po roce 2000. Posuzuje se stávající stav.",
    "identity.heritage": "none",
    "purpose.reason": "voluntary", "purpose.state": "existing_actual",
    "purpose.public_authority": "no", "purpose.public_access": "no",
    "purpose.date": "2025-01-01", "purpose.scope": "whole_building",
    "purpose.exemptions": "Pro tento bytový dům se neuplatňuje výjimka.",
    "purpose.project": "no",
    "geometry.plans": "Tři vytápěná nadzemní podlaží, dvě křídla, plochá střecha a podlaha na zemině. Dům nemá sklep.",
    "geometry.north": 347, "geometry.volume": 5439.9, "reference_area.area": 1783.7,
    "zones.uses": "Jedna vytápěná obytná zóna. Vnitřní návrhová teplota je 20 °C.",
    "zones.flats": 36,
    "zones.areas": "Všechna tři podlaží patří do jedné zóny. Energeticky vztažná plocha je 1 783,7 m².",
    "opaque.walls": "Keramické zdivo s vnějším zateplením. Dvě skladby stěn mají U 0,278 a 0,328 W/(m²·K). Čisté výměry první skladby v m² jsou JV 206,5, V 75,1, SV 102,7, S 86,4, SZ 63,7, Z 168,7 a JZ 76,4. U druhé skladby jsou JV 5,1, V 58,6, SV 35,1, S 20,1, SZ 88,3, JZ 32,9 a J 20,1.",
    "opaque.top": "Plochá zateplená střecha o ploše 597,7 m². U je 0,218 W/(m²·K).",
    "opaque.base": "Podlaha na zemině o ploše 597,7 m². U je 0,449 W/(m²·K).",
    "openings.inventory": "Okna celkem 259,1 m², vstupní dveře na severovýchodě 4,2 m². Plochy oken v m² podle fasád jsou JV 87,2, V 22,0, SV 38,8, S 9,0, SZ 17,5, Z 69,5 a JZ 15,1.",
    "openings.types": "Plastová okna s dvojskly. Na JV, V a SV je U 1,10 W/(m²·K), jinde 1,30 W/(m²·K). U dveří je 1,50 W/(m²·K).",
    "bridges.details": "Souhrnná přirážka na tepelné vazby je 0,05 W/(m²·K).",
    "boundaries.contacts": "Stěny, střecha a výplně sousedí s venkovním vzduchem. Podlaha je v kontaktu se zeminou. Plocha obálky činí 2 498,3 m².",
    "shading.details": "Křídla domu se částečně stíní. Ve výpočtu se používá souhrnný faktor pevného stínění 0,85.",
    "profiles.operation": "Celoroční provoz podle obytného profilu Obyt1.",
    "heating.kind": "district",
    "heating.equipment": "Dálkové teplo pokrývá celý dům. Účinnost výroby je 98 %, rozvodu 87 % a sdílení 88 %.",
    "heating.network": "Ostatní soustava zásobování tepelnou energií. Jeden zdroj pro vytápění i teplou vodu. Faktor neobnovitelné primární energie je 1,3.",
    "cooling.present": "no", "ventilation.kind": "natural", "humidity.present": "no",
    "dhw.kind": "central",
    "dhw.details": "Centrální ohřev z dálkového tepla. Roční potřeba teplé vody je 689,85 m³. Účinnost výroby je 98 % a rozvodu 92,6 %.",
    "lighting.details": "Osvětlená plocha je 1 426,92 m². Průměrná osvětlenost zóny je 41 lx. Činitel typu osvětlení je 1,7, ostatní činitele jsou 1,0.",
    "renewables.pv": "no", "renewables.other": "no",
    "alternatives.options": "Využití ploché střechy pro výrobu elektřiny a snížení ztrát větráním.",
    "alternatives.measures": "Navržena je fotovoltaika o výkonu 15 kWp a řízené větrání se zpětným získáváním tepla.",
}

# The example contains aggregates only. Source scans and photographic evidence
# are deliberately absent even from the build inputs.
FLOORS = [(1, 54, 485.32, 256.62), (2, 55, 480.95, 286.90), (3, 55, 480.95, 286.90)]
SURFACES = [
    ("wall", .278, {"SE": 206.5, "E": 75.1, "NE": 102.7, "N": 86.4, "NW": 63.7, "W": 168.7, "SW": 76.4}),
    ("wall", .328, {"SE": 5.1, "E": 58.6, "NE": 35.1, "N": 20.1, "NW": 88.3, "SW": 32.9, "S": 20.1}),
    ("window", 1.10, {"SE": 87.2, "E": 22.0, "NE": 38.8}),
    ("window", 1.30, {"N": 9.0, "NW": 17.5, "W": 69.5, "SW": 15.1}),
    ("door", 1.50, {"NE": 4.2}), ("roof", .218, {"horizontal": 597.7}), ("ground", .449, {"horizontal": 597.7}),
]


def build():
    form = contract.form({}, ANSWERS)
    assert not form["remaining"] and form["resolved"].keys() == ANSWERS.keys()
    values = form["resolved"]
    schedule = comparison.Schedule(
        elements=[dict(kind=k, u=u, orientation=d, area=a) for k, u, row in SURFACES for d, a in row.items()],
        envelope_area=2498.3, bridge_delta_u=.05, heating_generation_pct=98,
        heating_distribution_pct=87, heating_emission_pct=88, dhw_generation_pct=98, dhw_distribution_pct=92.6,
        water_m3_year=689.85, lit_area=1426.92, illuminance_lx=41, light_type_factor=1.7,
        light_control_factor=1, light_maintenance_factor=1, light_daylight_factor=1, carrier="district_other", issues=[],
    )
    assumptions = dict(comparison.ASSUMPTIONS, clear_height_m=2.62)
    supplied = dict(heated_storeys=[1, 2, 3], illuminance_basis="zone_average",
                    proposed_pv_kwp=15, proposed_recovery=True)
    options = facades.calculation_options(schedule, assumptions, supplied)
    floors = [dict(storey=i, rooms=n, net_m2=a, windowed_m2=b, sources=[f"Půdorys {i}. NP"]) for i, n, a, b in FLOORS]
    net = round(sum(f["net_m2"] for f in floors), 2)
    fraction = sum(f["windowed_m2"] for f in floors) / net
    takeoff = dict(floors=floors, net_floor_area_m2=net, windowed_floor_fraction=fraction,
                   clear_height_m=2.62, height_sources=["Řez budovou"])
    options.update(room_takeoff=takeoff, net_floor_area_m2=net, windowed_floor_fraction=fraction)
    perimeter = 143.68749393543408
    result = facades.calculate(values, schedule, perimeter, assumptions=assumptions, options=options)
    # Rebuilding after an engine change requires an explicit review of the example.
    expected = (8760, "D", 89.64, 123.76)
    actual = (result["operating_hours"], result["energy_class"], round(result["delivered_per_m2"], 2),
              round(result["primary_per_m2"], 2))
    if actual != expected:
        raise ValueError(f"Zkontrolujte výsledek vzorového výpočtu {actual}")
    TARGET.mkdir(exist_ok=True)
    facade_report.create(TARGET / "penb.pdf", values, result, sources=[
        "souhrn výměr podlaží", "řez budovou", "výkaz konstrukcí", "doplněné odpovědi zpracovatele"])
    questions = []
    for q in form["questions"]:
        value = q["answer"]
        if q["choices"]:
            value = q["choices"][value]
        elif q["kind"] == "date":
            value = "1. 1. 2025 (ukázkové datum)"
        questions.append(dict(group=q["group_label"], label=q["label"], value=value, unit=q.get("unit")))
    inputs = dict(resolved=values, schedule=schedule.model_dump(), perimeter_m=perimeter,
                  assumptions=assumptions, options=options, explicit_supplement=supplied)
    project = dict(questions=questions, floors=floors, schedule=inputs["schedule"], area=result["area"],
                   net=net, volume=values["geometry.volume"], height=assumptions["clear_height_m"],
                   flats=values["zones.flats"], hours=result["operating_hours"], facades=result["facades"],
                   rows=server.classified_rows(result, None), grade=result["energy_class"],
                   climate=options["design_outdoor_c"], assumptions=assumptions)
    for name, data in [("project", project), ("vstupy", inputs), ("vypocet", result)]:
        (TARGET / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print("Hotovo", actual, len(questions), "odpovědí")


if __name__ == "__main__":
    build()
