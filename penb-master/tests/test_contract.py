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


def test_followup_tree_is_ordered_and_hides_every_disabled_subtree():
    from studio import branches
    seen = set()
    for f in contract.FIELDS:
        if f["when"]:
            gate, choices = f["when"]
            assert gate in seen
            assert set(choices) <= contract.INDEX[gate]["choices"].keys()
        assert f["key"] not in seen
        seen.add(f["key"])
    assert contract.FOLLOWUPS <= set(branches.TARGETS)
    values = {"renewables.layout":"single","renewables.pv":"yes","renewables.battery":"yes","renewables.battery_kwh":8,
              "dhw.kind":"central","dhw.tank":"yes","dhw.storage_l":500,
              "ventilation.kind":"mechanical","ventilation.recovery":"yes","ventilation.recovery_pct":86,
              "heating.kind":"gas","heating.efficiency":92,"cooling.present":"yes","cooling.eer":3.4}
    state = contract.form({},values)
    assert values.items() <= state["resolved"].items()
    q = {x["key"] for x in state["questions"]}
    assert {"renewables.battery_kw","renewables.tilt","renewables.pv_kwp","ventilation.sfp"} <= q
    values.update({"renewables.pv":"no","dhw.kind":"none","ventilation.kind":"natural","heating.kind":"pump","cooling.present":"no"})
    state = contract.form({},values)
    assert not set(state["resolved"]) & contract.FOLLOWUPS
    assert {q["key"] for q in state["questions"]} & contract.FOLLOWUPS == {"heating.cop"}


def test_pv_storage_and_ventilation_reach_real_operands():
    from studio import branches, manual_evidence, tzb
    from backend.penb_assessment_models import Photovoltaic
    values = {"renewables.layout":"single","renewables.pv":"yes","renewables.pv_kwp":8,"renewables.battery":"yes",
              "renewables.inverter_kw":7,"renewables.tilt":25,"renewables.azimuth":130,
              "renewables.performance_pct":83,"renewables.battery_kwh":8,"renewables.battery_kw":3.5,
              "renewables.charge_pct":96,"renewables.discharge_pct":93,
              "ventilation.kind":"mechanical","ventilation.recovery":"yes","ventilation.recovery_pct":82,
              "ventilation.sfp":620,"dhw.kind":"central","dhw.tank":"no","dhw.hot_c":56,
              "heating.kind":"gas","heating.efficiency":93,"cooling.present":"yes","cooling.eer":3.3}
    raw={g:{} for g in ("heating","dhw","cooling","renewables")}
    zone={"mechanical_ventilation":True}
    raw["zones"]={"calculation":{"zones":{"A":zone,"B":{"mechanical_ventilation":False}}}}
    paths=branches.native_values(raw,contract.form({},values)["resolved"])
    pv=Photovoltaic.model_validate(raw["renewables"]["calculation"]["pv"])
    manual,_=manual_evidence.seed({"pages":[]},values)
    assert pv==tzb.photovoltaic(manual)
    assert pv.charge_efficiency==.96 and pv.battery_power_kw==3.5 and pv.battery_kwh==8
    assert zone["heat_recovery_efficiency"]==.82 and zone["fan_sfp_ws_m3"]==620
    assert paths["ventilation.sfp"]==["/group/zones/calculation/zones/A/fan_sfp_ws_m3"]
    assert raw["heating"]["calculation"]["heating"]["performance"]==.93
    assert raw["dhw"]["calculation"]["hot_water"]==dict(storage_l=0,hot_c=56)
    assert raw["cooling"]["calculation"]["cooling_eer"]==3.3
    values["renewables.battery"]="no"
    branches.native_values(raw,contract.form({},values)["resolved"])
    assert raw["renewables"]["calculation"]["pv"]["battery_kwh"]==0
    assert "charge_efficiency" not in raw["renewables"]["calculation"]["pv"]


def test_estimated_gate_closes_children_without_overwriting_data(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from studio import estimates, records
    monkeypatch.setattr(records,"DATA",tmp_path)
    doc=SimpleNamespace(id="test")
    facts={"renewables.pv_kwp":[observation(7.5)]}
    answers={contract.ESTIMATES:["renewables.pv"],"heating.kind":"none","dhw.kind":"none"}
    for q in contract.form(facts,answers)["questions"]:
        if q.get("estimate"): continue
        answers[q["key"]] = ("no" if q.get("choices") and "no" in q["choices"] else
            next(iter(q["choices"])) if q["choices"] else
            "2026-11-02" if q["kind"]=="date" else 1 if q["unit"] else "Zadala osoba.")
    state=contract.form(facts,answers)
    assert not state["remaining"]
    assert "renewables.pv_kwp" not in state["resolved"]
    snap=dict(answers=state["resolved"],resolved=state["resolved"],facts=facts,pages=[],estimate_keys=state["estimate_keys"])
    def call(job,prompt,schema,images,sources):
        assert "renewables.battery_kwh" in prompt
        return dict(estimates=[dict(key="renewables."+k,value=v,reason="Testovací zdůvodněný odhad.") for k,v in {
            "pv":"yes","layout":"single","inverter_kw":"7","tilt":"30","azimuth":"180","battery":"no","pv_details":"Bez přetoků",
            "battery_kwh":"90"}.items()])
    out=estimates.complete(doc,snap,{},call)
    assert out["resolved"]["renewables.pv_kwp"]==7.5 and "renewables.pv_kwp" not in out["estimates"]
    assert "renewables.battery_kwh" not in out["resolved"]
    assert out["estimates"]["renewables.performance_pct"]["value"]==82
    assert "renewables.pv" not in out["answers"]
    assert estimates.complete(doc,snap,{},None)==out


def test_variants_keep_claims_separate_from_combined_review():
    from studio import variants
    key="identity.parcel"
    def page(text,id):
        return dict(observation(text),asset_id=id)
    ex={"facts":{key:[observation("Sloučená interpretace z několika zdrojů.","partial")]},
        "raw_facts":{key:[
            page("Katastrální území Horní Lhota, stavební parcela č. 22/4, okolní zahrada 20/3.","a"),
            page("Katastrální území Horní Lhota. Dům č.p. 458 na parc. č. st. 22/4.","b"),
            page("Katastrální území Dolní Lhota. Stavební parcela č. 22/4.","c")]}}
    q=dict(contract.INDEX[key])
    variants.add_choices(q,ex)
    assert q["disputed"] and len(q["variants"])==2
    first=q["variants"][0]
    assert first["value"]=="Horní Lhota, stavební parcela č. 22/4"
    assert [r["asset_id"] for r in first["refs"]]==["a","b"]
    assert variants.selected_sources(ex,{key:first["value"]})[key]==[
        dict(asset_id="a",page=1),dict(asset_id="b",page=1)]
    assert not variants.selected_sources(ex,{key:"Vlastní údaj"})
    assert not variants.parcel("Novákova 26, Brno. Sousední zahrada 20/3.")
    assert not variants.parcel("Katastrální území Horní Lhota, sousední stavební parcela č. 15.")
    assert variants.options(q, dict(ex, raw_facts={})) == []
    assert not variants.parcel("Stavební parcela č. 11, stavební parcela č. 13. Katastrální území Dolní Lhota.")
    q=dict(contract.INDEX["heating.kind"])
    variants.add_choices(q,{"facts":{"heating.kind":[page("gas","a"),page("solid","b"),page("gas","d")]}})
    assert len(q["variants"])==2 and q["disputed"]
    walls=dict(contract.INDEX["opaque.walls"])
    variants.add_choices(walls,{"facts":{"opaque.walls":[page("Sever 40 cm","a"),page("Jih 30 cm","b")]}})
    assert not walls["disputed"] and len(walls["variants"])==2
