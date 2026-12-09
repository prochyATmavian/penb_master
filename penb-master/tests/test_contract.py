import pytest
from studio import contract


def observation(value, quality="complete"):
    return {
        "value": value,
        "quality": quality,
        "asset_id": "podklad",
        "filename": "list.pdf",
        "page": 1,
        "locator": "tabulka",
    }


def test_missing_partial_conflict_and_branches():
    facts = {
        "identity.address": [observation("Město 1"), observation("Město 2")],
        "zones.flats": [observation(4), observation(4)],
        "opaque.walls": [observation("30 cm"), observation("40 cm")],
        "geometry.volume": [observation(200, "partial")],
        "cooling.present": [observation("no")],
    }
    answers = {"identity.address": "Město 2", "cooling.details": "Stará skrytá odpověď"}
    f = contract.form(facts, answers)
    unknown = {q["key"] for q in f["questions"]}
    assert {"opaque.walls", "geometry.volume"} <= unknown
    assert "identity.address" not in unknown
    assert "zones.flats" not in unknown
    assert "cooling.details" not in f["resolved"]
    assert f["resolved"]["identity.address"] == "Město 2"
    address = next(k for k in f["known"] if k["key"] == "identity.address")
    assert address["value"] == "Město 2" and len(address["sources"]) == 2
    assert f["remaining"] == len(f["questions"])
    assert contract.form(facts, answers) == f
    changed = contract.form(facts, {"cooling.present": "yes"})
    assert "cooling.details" in {q["key"] for q in changed["questions"]}


def test_partial_duplicate_does_not_hide_complete_evidence():
    facts = {
        "zones.flats": [observation(35, "partial"), observation(35)],
        "geometry.volume": [observation(200), observation(200, "conflict")],
    }
    form = contract.form(facts, {})
    assert form["resolved"]["zones.flats"] == 35
    assert "geometry.volume" in {q["key"] for q in form["questions"]}


@pytest.mark.parametrize(
    "key, value",
    [
        ("zones.flats", 1.5),
        ("geometry.volume", "nan"),
        ("purpose.date", "2026-02-31"),
        ("cooling.present", "maybe"),
        ("geometry.north", 360),
        ("opaque.walls", "nevím"),
    ],
)
def test_bad_answer_cannot_complete_field(key, value):
    with pytest.raises(ValueError):
        contract.normalize(contract.INDEX[key], value)
