#!/usr/bin/env python3
"""Isolate initialization in the published 940 test without changing its fixture."""

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_hourly, penb_hourly_verifier, penb_iso_tests

JANUARY_04_HOUR_ENDING_06 = 3 * 24 + 5


def compare(baseline, variant):
    metrics = ("power_w", "air_temperature_c", "radiant_temperature_c", "operative_temperature_c")
    if len(baseline["hourly"]) != 8760 or len(variant["hourly"]) != 8760:
        raise ValueError("The initialization comparison requires two complete years.")
    rows = list(zip(baseline["hourly"], variant["hourly"], strict=True))
    previous, current = rows[JANUARY_04_HOUR_ENDING_06]
    return {
        "maximum_hourly_difference": {
            key: max(abs(a[key] - b[key]) for a, b in rows) for key in metrics
        },
        "january_04_hour_ending_06_power_difference_w": current["power_w"] - previous["power_w"],
        "annual_heating_difference_kwh": variant["annual_heating_need_kwh"] - baseline["annual_heating_need_kwh"],
        "annual_cooling_difference_kwh": variant["annual_cooling_need_kwh"] - baseline["annual_cooling_need_kwh"],
    }


def run():
    manifest = json.loads((penb_iso_tests.DATA / "source.json").read_text())
    source = next(case for case in manifest["cases"] if case["id"] == "940")
    path = penb_iso_tests.DATA / source["input_file"]
    fingerprint = penb_iso_tests.sha(path)
    if fingerprint != source["input_sha256"]:
        raise ValueError("The current 940 test input differs from its source manifest.")
    raw = json.loads(gzip.decompress(path.read_bytes()))
    baseline = penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(raw))
    independent_baseline = penb_hourly_verifier.solve(raw)
    scenarios = []
    for temperature_c in (0., 40.):
        # Diagnostic perturbation only. Climate, boundary conditions, controls
        # and the entire 744-hour preconditioning sequence remain identical.
        inputs = dict(raw, initial_temperature_c=temperature_c)
        variant = penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(inputs))
        independent = penb_hourly_verifier.solve(inputs)
        scenarios.append({
            "initial_temperature_c": temperature_c,
            "production_against_baseline": compare(baseline, variant),
            "independent_against_baseline": compare(independent_baseline, independent),
            "independent_against_production": compare(variant, independent),
        })
    if penb_iso_tests.sha(path) != fingerprint:
        raise ValueError("The source fixture changed during the diagnostic.")
    return {
        "case": "940",
        "source_input": str(path.relative_to(ROOT)),
        "source_sha256": fingerprint,
        "original_initial_temperature_c": raw["initial_temperature_c"],
        "warmup_hours": raw["warmup_hours"],
        "evaluated_hours_per_run": 8760,
        "baseline_january_04_hour_ending_06_power_w": baseline["hourly"][JANUARY_04_HOUR_ENDING_06]["power_w"],
        "baseline_annual_heating_kwh": baseline["annual_heating_need_kwh"],
        "baseline_annual_cooling_kwh": baseline["annual_cooling_need_kwh"],
        "scenarios": scenarios,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
