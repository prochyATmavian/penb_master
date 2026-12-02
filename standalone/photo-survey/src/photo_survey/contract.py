"""Versioned data contract, used equally by the CLI and Python API."""
from pathlib import Path

from jsonschema import Draft202012Validator

from .evidence import read_json


def validate_recipe(recipe):
    schema=read_json(Path(__file__).parent/"schemas/recipe.schema.json")
    errors=sorted(Draft202012Validator(schema).iter_errors(recipe),key=lambda e:str(list(e.path)))
    if errors:
        error=errors[0]
        raise ValueError("Invalid recipe at "+"/".join(map(str,error.path))+": "+error.message)
    views={v["id"]:v for v in recipe["views"]}
    if len(views)!=len(recipe["views"]):raise ValueError("Duplicate view IDs")
    scenario_ids=[s["id"] for s in recipe["scale_scenarios"]]
    if len(set(scenario_ids))!=len(scenario_ids):raise ValueError("Duplicate scenario IDs")
    def segment(view,name):
        if view not in views or name not in views[view].get("segments",{}):
            raise ValueError(f"Unknown measured segment {view}/{name}")
    for link in recipe.get("scale_links",[]):
        if link["a"]==link["b"]:raise ValueError("Scale link must connect different views")
        segment(link["a"],link["segment_a"]);segment(link["b"],link["segment_b"])
    for scenario in recipe["scale_scenarios"]:
        for anchor in scenario["anchors"]+scenario.get("checks",[]):
            segment(anchor["view"],anchor["segment"])
    return recipe
