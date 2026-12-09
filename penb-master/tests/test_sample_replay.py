"""Frozen, real questionnaire and Codex schedule; rerun the energy kernels without a model call."""

import hashlib
import json
from pathlib import Path

import pytest
from studio import comparison, contract, evidence


CASE = Path(__file__).resolve().parents[1] / "overeni" / "trebonska-672"
pytestmark = pytest.mark.skipif(
    not (CASE / "02-zdroje-odpovedi.json").is_file() or not evidence.REFERENCE.is_file(),
    reason="Vyžaduje místní podklady k ověření Třeboňské.",
)


def load(name):
    return json.loads((CASE / name).read_text())


def test_real_sample_replays_hourly_working_calculation():
    sources = load("02-zdroje-odpovedi.json")
    assert hashlib.sha256(evidence.REFERENCE.read_bytes()).hexdigest() == sources["sha256"]
    answers = {
        k: contract.normalize(contract.INDEX[k], row["value"]) for k, row in sources["fields"].items()
    }
    prepared = load("03-vstupy-jadra.json")
    schedule = comparison.Schedule.model_validate(prepared["schedule"])
    assert len(schedule.elements) == 24
    assert sum(e.area for e in schedule.elements) == pytest.approx(2498.4)
    expected = load("07-vypocet.json")
    assert prepared["perimeter_m"] == pytest.approx(comparison.perimeter_from_answers(answers))
    result = comparison.calculate(
        answers, schedule, prepared["perimeter_m"], assumptions=prepared["assumptions"]
    )
    assert result["operating_hours"] == 8760 and result["complete"] is False
    for key in ("annual_heating_need_kwh", "annual_delivered_kwh", "annual_primary_kwh"):
        assert result[key] == pytest.approx(expected[key], abs=1e-5, rel=0)
    assert sum(result["carriers_kwh"].values()) == pytest.approx(result["annual_delivered_kwh"])
    assert sum(
        energy * result["carrier_factors"][c] for c, energy in result["carriers_kwh"].items()
    ) == pytest.approx(result["annual_primary_kwh"])
    broken = schedule.model_copy(update={"heating_generation_pct": 77.5})
    with pytest.raises(ValueError, match="heating.equipment"):
        comparison.validate(answers, broken)
