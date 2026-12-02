"""The same API processes an independent synthetic building, not just Vranov."""
from copy import deepcopy

import numpy as np
from PIL import Image
import pytest

from photo_survey.contract import validate_recipe
from photo_survey.evidence import ingest_photos,write_json
from photo_survey.geometry import project
from photo_survey.replay import export_replay,verify_replay
from photo_survey.survey import evaluate


def synthetic_case(tmp_path):
    source=tmp_path/"synthetic.png"
    Image.new("RGB",(1000,1000),"#a0a0a0").save(source)
    case=tmp_path/"independent-case";manifest=ingest_photos([source],case,1000)
    camera=dict(camera_model="SIMPLE_PINHOLE",width=1000,height=1000,camera_params=[1000,500,500])
    def image(points):
        return project(camera,[[x,y,10.] for x,y in points]).tolist()
    boundary=image([[-2,-2.5],[2,-2.5],[2,2.5],[-2,2.5]])
    opening=image([[-.5,-1],[.5,-1],[.5,1],[-.5,1]])
    view=dict(id="facade",photo_id="synthetic",surface_id="wall",source_sha256=manifest["photos"][0]["original_sha256"],
        camera=camera,horizontal_guides=[boundary[:2],boundary[3:1:-1]],
        vertical_guides=[[boundary[0],boundary[3]],[boundary[1],boundary[2]]],boundary=boundary,
        openings=[dict(id="one-window",kind="window",polygon=opening)],
        segments=dict(window_width=opening[:2],facade_width=boundary[:2]),complete_inventory=True)
    recipe=dict(schema_version=1,views=[view],scale_scenarios=[
        dict(id="one",label="1 m reference",anchors=[dict(id="reference",view="facade",segment="window_width",length_m=1,source="analytical ground truth")]),
        dict(id="double",label="2 m reference",anchors=[dict(id="reference",view="facade",segment="window_width",length_m=2,source="deliberate alternative scale")])])
    write_json(case/"recipe.json",recipe)
    return case,recipe


def test_entire_workflow_scales_lengths_and_areas_differently(tmp_path):
    case,_=synthetic_case(tmp_path)
    r=evaluate(case)
    first,second=[s["views"]["facade"] for s in r["scenarios"]]
    assert first["segments_m"]["facade_width"]==pytest.approx(4)
    assert first["areas"]["gross_area"]==pytest.approx(20)
    assert first["areas"]["opaque_area"]==pytest.approx(18)
    assert second["areas"]["gross_area"]==pytest.approx(80)
    assert first["areas"]["window_to_wall_ratio"]==second["areas"]["window_to_wall_ratio"]
    assert evaluate(case)==r


def test_offline_replay_of_another_building(tmp_path):
    case,_=synthetic_case(tmp_path);evaluate(case)
    archive=tmp_path/"case-replay.zip"
    exported=export_replay(case,archive)
    assert exported["files"]>10
    assert verify_replay(archive)["full_json_identical"]


def test_contract_rejects_bad_coordinates_and_broken_links(tmp_path):
    _,recipe=synthetic_case(tmp_path)
    bad=deepcopy(recipe);bad["views"][0]["boundary"][0][0]=1.5
    with pytest.raises(ValueError,match="Invalid recipe"):
        validate_recipe(bad)
    bad=deepcopy(recipe);bad["scale_scenarios"][0]["anchors"][0]["segment"]="missing"
    with pytest.raises(ValueError,match="Unknown measured segment"):
        validate_recipe(bad)
