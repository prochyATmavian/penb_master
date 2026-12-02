"""Additive reporting hooks; no new annual solver or vendor operation."""
import importlib.util
from pathlib import Path
import sys

from backend import epb_building, penb_assessment, penb_cooling_source
from backend import penb_verification_scope as scope
from test_penb_seasonal_gas_acceptance import bound_case


def before_scope():
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-remaining-methods-2026-10-28/integration/cooling-before001/penb_verification_scope.py'
    name='backend._reviewed_scope_before_cooling_hooks'
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module


def test_schema_exposes_public_cooling_intake_without_an_approval_switch():
    contract=penb_assessment.schema()['cooling_verification']
    assert contract==penb_cooling_source.contract()
    assert contract['input_key']=='cooling' and not contract['public_approval_override']
    assert not contract['annual_solve'] and not contract['can_issue']


def test_unused_cooling_preserves_the_entire_prior_scope_and_positive_gas_proof(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('Inactive cooling must not run an intake or annual solver.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_cooling_source,'evaluate',forbidden)
    cfg,compiled,thermal,systems=bound_case()
    cases=dict(actual=dict(thermal=thermal,systems=systems),reference={})
    previous=before_scope().report(cfg,compiled,system_cases=cases)
    current=scope.report(cfg,compiled,system_cases=cases)
    assert previous==current
    assert 'cooling_acceptance' not in current
    assert 'cooling_services_composition' not in current
    assert next(r for r in current['components'] if r['id']=='systems_actual_heating')['status']=='verified_component_for_declared_scope'
