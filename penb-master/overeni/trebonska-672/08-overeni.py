"""Reproduce the drawing takeoff and sensitivity checks from archived inputs.

Run with PYTHONPATH=. and the project's Python from the workspace root.
"""
import hashlib
import itertools
import json
from pathlib import Path

from studio import comparison as cp, facades, room_areas

CASE = Path(__file__).parent
ORIGINALS = next(CASE.parents[1].glob("test*/BD*/PD"))


def model(inputs, schedule, assumptions, options):
    z, services, config, _, physical = cp.build_case(
        inputs["resolved"], schedule, inputs["perimeter_m"],
        assumptions=assumptions, options=options, group_facades=True,
    )
    thermal, actual = cp.solve(z, services, config)
    reference, _ = facades.run_reference(
        z, services, config, inputs["resolved"]["purpose.date"], physical,
        assumptions, options, "classification",
    )
    primary = actual["annual_nonrenewable_primary_kwh"]
    ref = reference["primary"]["nonrenewable_primary_reference_kwh"]
    area = config.energy_reference_area_m2
    grade = facades.penb_normative.classify("nonrenewable_primary", primary, ref)
    return dict(delivered_per_m2=actual["annual_delivered_kwh"] / area, primary_per_m2=primary / area,
                class_reference_per_m2=ref / area, energy_class=grade["energy_class"],
                heating_need_kwh=thermal["annual_heating_need_kwh"], services_kwh=actual["end_uses"])


def main():
    inputs = json.loads((CASE / "05-vstupy.json").read_text())
    review = room_areas.ReviewedDrawings.model_validate_json((CASE / "08-soupis-mistnosti.json").read_text())
    for page in review.pages:
        assert hashlib.sha256((ORIGINALS / page.filename).read_bytes()).hexdigest() == page.sha256
    drawings = review.checked(inputs["documents"])
    schedule = cp.Schedule.model_validate(inputs["schedule"])
    cases = []
    # Test assumptions fixed independently of the specialist's output. No class limits are reused.
    variants = [("výchozí", 0.10, 55, True)]
    variants.extend(("citlivost", leak, water, credit)
                    for leak, water, credit in itertools.product((0.05, 0.20), (50, 60), (False, True)))
    for label, leak, water, credit in variants:
        assumptions = dict(inputs["assumptions"], infiltration_ach=leak, hot_water_c=water)
        supplied = dict(inputs["explicit_supplement"], heated_storeys=review.heated_storeys)
        options = facades.calculation_options(schedule, assumptions, supplied)
        facades.apply_room_schedules(drawings, supplied, assumptions, options)
        if not credit:
            options.pop("windowed_floor_fraction")
        cases.append(dict(case=label, infiltration_ach=leak, hot_water_c=water,
                          use_windowed_rooms=credit, **model(inputs, schedule, assumptions, options)))
    (CASE / "08-citlivost.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
