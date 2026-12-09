import json
from copy import deepcopy
from pathlib import Path

import pytest

from studio import comparison, facades, room_areas


CASE = Path(__file__).resolve().parents[1] / "overeni" / "trebonska-672"
pytestmark = pytest.mark.skipif(
    not (CASE / "05-vstupy.json").is_file(),
    reason="Vyžaduje místní podklady k ověření Třeboňské.",
)


def test_real_room_schedules_are_complete_and_deduplicated():
    review = room_areas.ReviewedDrawings.model_validate_json((CASE / "08-soupis-mistnosti.json").read_text())
    docs = json.loads((CASE / "05-vstupy.json").read_text())["documents"]
    pages = review.checked(docs)["pages"]
    floors = room_areas.from_drawings(pages + pages, review.heated_storeys)
    assert floors["net_floor_area_m2"] == pytest.approx(1447.22)
    assert [f["rooms"] for f in floors["floors"]] == [54, 55, 55]
    assert floors["windowed_floor_fraction"] == pytest.approx(830.42 / 1447.22)
    assert floors["clear_height_m"] == 2.62
    assert room_areas.from_drawings(pages, [1, 2, 3, 4]) is None
    conflicting = deepcopy(pages[0])
    conflicting["room_schedules"][0]["rooms"][0]["area_m2"] += 1
    assert room_areas.from_drawings([*pages, conflicting], [1, 2, 3]) is None
    with pytest.raises(ValueError, match="dokument"):
        review.checked([])
    supplied = dict(heated_storeys=[1, 2, 3], clear_height_m=2.7)
    assumptions = dict(clear_height_m=2.7)
    explicit = dict(daylight_percent=0, net_floor_area_m2=1400)
    facades.apply_room_schedules(dict(pages=pages), supplied, assumptions, explicit)
    assert assumptions["clear_height_m"] == 2.7
    assert explicit["net_floor_area_m2"] == 1400 and "windowed_floor_fraction" not in explicit


def test_only_documented_windowed_area_receives_fallback_daylight_credit():
    data = json.loads((CASE / "05-vstupy.json").read_text())
    schedule = comparison.Schedule.model_validate(data["schedule"])
    profile = [dict(illuminance_lx=150, lighting_usage=1)] * 3
    weather = [dict(illuminance_lx=x) for x in (0, 4999, 5000)]
    args = (schedule, profile, weather, data["assumptions"], "lit_area_target")
    default = comparison.facade_lighting(*args, None)
    partial = comparison.facade_lighting(*args, None, 0.6)
    assert partial == pytest.approx([default[0], default[1], 0.4 * default[2]])
    assert comparison.facade_lighting(*args, 0, 0.6) == default


def test_closed_questionnaire_can_apply_extracted_tables_without_review_upload():
    data = json.loads((CASE / "05-vstupy.json").read_text())
    review = json.loads((CASE / "08-soupis-mistnosti.json").read_text())
    snapshot = dict(resolved=data["resolved"], pages=review["pages"])
    supplement = dict.fromkeys(facades.Supplement.model_fields)
    supplement.update(proposed_recovery=False, heated_storeys=[1, 2, 3], illuminance_basis="zone_average")
    answer = dict(data["schedule"], supplement=supplement)
    prepared = facades.prepare(snapshot, {}, lambda *args: answer, revision=2)
    assert prepared["options"]["net_floor_area_m2"] == pytest.approx(1447.22)
    assert prepared["assumptions"]["clear_height_m"] == 2.62
    assert prepared["options"]["windowed_floor_fraction"] == pytest.approx(830.42 / 1447.22)
