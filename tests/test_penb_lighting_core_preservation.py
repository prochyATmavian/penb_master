"""Frozen old-source equivalence; no new method or whole PENB acceptance."""
import ast,hashlib,importlib.util,sys
from pathlib import Path
import pytest
from backend import penb_lighting as current,penb_lighting_core_preservation as proof
from test_penb_lighting_supplied_factors import operands

BASE=Path(__file__).resolve().parents[1]/'artifacts/penb-h1-implementation-2026-10-30/runtime001/backend/penb_lighting.py'


@pytest.fixture(scope='module')
def old():
    assert hashlib.sha256(BASE.read_bytes()).hexdigest()==proof.BASELINE_SHA256
    spec=importlib.util.spec_from_file_location('backend._reviewed_legacy_lighting',BASE)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    return module


def test_exact_inverse_and_all_unmodified_numerical_functions(old):
    assert proof.review()['matched']
    before=ast.parse(BASE.read_text());after=ast.parse(Path(current.__file__).read_text())
    for name in ('calculate','occupancy_factor'):
        a=next(n for n in before.body if isinstance(n,ast.FunctionDef)and n.name==name)
        b=next(n for n in after.body if isinstance(n,ast.FunctionDef)and n.name==name)
        assert ast.dump(a,include_attributes=False)==ast.dump(b,include_attributes=False)


@pytest.mark.parametrize('before,after',[
    ('maintenance_correction=.8/p.maintenance_factor','maintenance_correction=.79/p.maintenance_factor'),
    ('if c.auxiliary_calendar is not None:','if True:'),
    ('return (7-10*control)*(absence-1)','return (6-10*control)*(absence-1)')])
def test_unreviewed_equation_or_opt_in_guard_change_is_rejected(before,after):
    source=Path(current.__file__).read_text();assert before in source
    assert not proof.review(source.replace(before,after))['matched']


@pytest.mark.parametrize('reference',[False,True])
@pytest.mark.parametrize('maintenance',[.8,.9])
@pytest.mark.parametrize('method',['source_factors','legacy_lux'])
def test_all_eight_8760_legacy_paths_match_frozen_original_except_current_file_fingerprint(old,operands,reference,maintenance,method):
    spec,profile,weather=operands;raw=spec.model_dump(mode='json')
    raw['parameters']['maintenance_factor']=maintenance
    if method=='legacy_lux':
        raw['parameters']['daylight_method']='explicit_indoor_lux_shortfall'
        raw.update(daylight_factors=None,reference_daylight_factors=None,unshaded_daylight_factor_percent=1.5,shading_multiplier=.7)
    first=old.project(old.ProjectLighting.model_validate(raw),profile,weather,80.,.8,reference=reference,residential=True)
    second=current.project(current.ProjectLighting.model_validate(raw),profile,weather,80.,.8,reference=reference,residential=True)
    first.pop('implementation_sha256');second.pop('implementation_sha256')
    assert first==second
