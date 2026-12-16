"""Source priorities, legal triggers and room boundaries without a model or private files."""
import pytest
from fastapi.testclient import TestClient
from studio import building, contract, facades, guidance as g, manual_evidence, model_extract, plan_rooms, records, server
from studio.engine import store
from test_workflow import isolate
from test_building import example, cached


def fixture():
    ex, response = example()
    for p in ex["pages"]:
        p["filename"] = "Dům.pdf"
    ex["pages"][0]["room_schedules"]=[dict(storey=1,rooms=[
        dict(label="Kuchyň",area_m2=12.5,use="windowed"), dict(label="Garáž",area_m2=25,use="other")])]
    return ex, cached(ex,response)


def test_rules_recompute_and_preserve_explicit_answers(monkeypatch):
    ex,cache=fixture()
    monkeypatch.setattr(g,"today",lambda: "2026-12-16")
    answers={g.DATE:"2020-03-01","cooling.present":"yes","dhw.kind":"central","renewables.pv":"no"}
    effective,manual,form=building.apply(ex,cache,"proposed",answers)
    v=form["resolved"]
    assert v[g.DATE]=="2026-12-16" and answers[g.DATE]=="2020-03-01"
    assert v[g.EXEMPT]==g.NO_CLAIM and v["dhw.hot_c"]==55
    assert "fotovoltaiku" in v[g.MEASURES] and "izolací rozvodů" in v[g.MEASURES]
    assert v["cooling.eer"]==3 and "stíněním" in v[g.MEASURES]
    assert manual_evidence.seed(effective,v)[0]["bridge_delta_u"]==0.05
    snap=dict(effective,answers=manual,resolved=v)
    g.finalize(snap)
    assert g.BRIDGE not in snap["answers"] and snap["estimates"][g.BRIDGE]["value"]==v[g.BRIDGE]
    assert not ex.get("building")
    changed=building.apply(ex,cache,"proposed",{g.BRIDGE:"ΔU = 0,07","cooling.present":"no","renewables.pv":"yes"})[2]
    assert "cooling.eer" not in changed["resolved"] and "fotovoltaiku" not in changed["resolved"][g.MEASURES]
    assert g.BRIDGE not in changed["building"]["automatic"]


def test_source_scope_and_conflicting_delta():
    ex,cache=fixture()
    def read(value,state):
        return dict(key="bridge_delta_u",state=state,value=value,locator="TZ")
    ex["pages"][0]["calculation_values"]=[read(.08,"existing"),read(.04,"proposed")]
    v=building.apply(ex,cache,"proposed",{})[2]
    assert v["building"]["automatic"][g.BRIDGE]["delta"]==.04
    ex["pages"][0]["calculation_values"].append(read(.07,"proposed"))
    v=building.apply(ex,cache,"proposed",{})[2]
    assert g.BRIDGE not in v["resolved"]
    assert next(q for q in v["questions"] if q["key"]==g.BRIDGE)["guidance"]


def test_intake_choices_respect_state_conflicts_and_closed_branches():
    ex,cache=fixture()
    ex["intake_choices"]=g.choices(dict(id="test",studio_intake_picks=dict(state="Navrhovaný stav",
        reason="Prodej", extent="Celá budova", cooling="Bez chlazení", ventilation="Nucené větrání s rekuperací")))
    def result(state="proposed", **kw):
        return building.apply(ex,cache,state,kw)[2]
    assert result()["resolved"]["cooling.present"]=="no"
    assert result()["resolved"]["ventilation.recovery"]=="yes"
    assert "ventilation.recovery" not in result(**{"ventilation.kind":"natural"})["building"]["automatic"]
    assert "cooling.present" not in result("existing_actual")["resolved"]
    ex["facts"]["cooling.present"]=[dict(quality="partial",value="yes",locator="test",page=1,asset_id="test")]
    assert "cooling.present" not in result()["resolved"]


@pytest.mark.parametrize("extra",[
    {"reference_area.area":27,"purpose.scope":"whole_building"},
    {"identity.heritage":"building"},
    {"identity.period":"1938","purpose.reason":"sale"},
    {"zones.uses":"Kostel pro bohoslužby"},
    {"profiles.operation":"Sezónní rodinná rekreace"},
    {"profiles.operation":"Průmyslová výrobní hala"},
])
def test_certificate_duty_never_stops_a_requested_assessment(extra):
    ex,cache=fixture()
    ex["facts"][g.EXEMPT]=[dict(value="Možná výjimka",quality="conflict",asset_id="test",page=1,locator="Poznámka")]
    answers={**extra, contract.ESTIMATES:[g.EXEMPT]}
    for f in (contract.form(ex["facts"],answers),building.apply(ex,cache,"proposed",answers)[2]):
        assert f["resolved"][g.EXEMPT]==g.NO_CLAIM
        assert g.EXEMPT not in f["estimate_keys"]
        assert g.EXEMPT not in {q["key"] for q in f["questions"]+f["known"]}
        assert all(f["resolved"][k]==v for k,v in extra.items())
    assert g.EXEMPT not in answers


def test_previously_entered_specific_claim_survives_without_a_new_question():
    ex,cache=fixture()
    prior="Podklad k výjimce z požadavků u památky"
    for f in (contract.form({}, {g.EXEMPT:prior}),building.apply(ex,cache,"proposed",{g.EXEMPT:prior})[2]):
        assert f["resolved"][g.EXEMPT]==prior
        assert g.EXEMPT not in {q["key"] for q in f["questions"]}
        assert not g.ordinary_assessment(prior)


def pins():
    return [dict(asset_id="test",page=1,x=x,y=4500,heated=i==0,room=i,label="") for i,x in enumerate((2200,7600))]


def test_room_selection_affects_both_paths_and_preserves_gross_area():
    ex,cache=fixture()
    picked=pins()
    def model():
        return building.apply(ex,cache,"proposed",{plan_rooms.KEY:picked,"reference_area.area":73})[0]
    snap=model()
    plan=snap["building"]["plan"]
    assert plan["takeoff"]["net_floor_area_m2"]==12.5
    assert manual_evidence.seed(snap,{})[0]["net_floor_area_m2"]==12.5
    opts={"net_floor_area_m2":37.5}
    facades.apply_room_schedules(snap,{"heated_storeys":[1]}, {}, opts)
    assert opts["net_floor_area_m2"]==12.5 and opts["windowed_floor_fraction"]==1
    rooms=[dict(source_ids=["test"],source_room_id="pin-"+str(i)) for i in (1,2)]
    plan_rooms.bind(plan,rooms)
    assert [r["thermal_role"] for r in rooms]==["conditioned","unconditioned"]
    with pytest.raises(ValueError):
        plan_rooms.bind(plan,rooms[:1])
    picked.pop()
    assert model()["building"]["plan"]["takeoff"] is None
    picked[0].update(room=None,label="Kuchyň")
    assert model()["building"]["plan"]["takeoff"] is None
    picked[0].update(asset_id="cizí")
    with pytest.raises(ValueError):
        model()


def test_room_selection_http_is_versioned_and_undoable(tmp_path,monkeypatch):
    isolate(tmp_path,monkeypatch)
    with TestClient(server.app,base_url="http://127.0.0.1:8788") as c:
        pid=c.post("/studio/projects",json={"name":"Test"}).json()["id"]
        doc=store.get(pid)
        url="/studio/projects/"+pid
        folder=records.directory(pid)
        ex,reply=example()
        ex["pages"][0]["filename"]="plan.pdf"
        ex["source_sha"]=records.source_hash(doc)
        records.write(folder/"extraction.json",ex)
        records.write(model_extract.path(folder,ex),cached(ex,reply))
        job=store.new_job(pid,"studio-analysis",doc.revision)
        job.update(status="complete",finished=store.now())
        store.put_job(job)
        def post(form,code=200,**body):
            r=c.post(url+"/answers",json={"revision":doc.revision,"token":form["token"],"values":{},**body})
            assert r.status_code==code,r.text[:300]
            if code==200:
                return r.json()["form"]
        v1=c.get(url).json()["form"]
        post(v1,422,rooms=pins())
        v2=post(v1,variant="proposed")
        p=dict(pins()[0],room=None,label="Kuchyň")
        for bad in [dict(p,x=11000),dict(p,asset_id="other"),dict(p,room=100),dict(p,heated=False)]:
            post(v2,422,rooms=[bad])
        post(v2,422,values={g.DATE:"2000-01-01"})
        updated=post(v2,rooms=[p])
        assert updated["building"]["plan"]["pins"]==[p]
        assert plan_rooms.USE in {q["key"] for q in updated["known"]}
        post(v2,409,rooms=[])
        undone=c.post(url+"/undo-answer",json=dict(revision=doc.revision,token=updated["token"])).json()
        assert undone["form"]==v2


def test_blueprint_ranking_and_class_exception():
    rows=[dict(kind="wall",area=200,u=.7),dict(kind="roof",area=100,u=.35),dict(kind="window",area=12,u=1.)]
    assert list(g.ranking(rows))==["wall","roof"]
    classes={k:dict(energy_class="A") for k in ("nonrenewable_primary","delivered")}
    assert "nejsou povinná" in g.measures({},rows,classes)
    classes["delivered"]["energy_class"]="C"
    assert "nejsou povinná" not in g.measures({},rows,classes)
