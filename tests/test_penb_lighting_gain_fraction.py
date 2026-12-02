"""Source-declared lighting split, independent mixing and real compilation.

Synthetic arithmetic operands are not vendor targets or new Czech defaults.
The existing solver already supports per-hour internal convective fractions.
"""
import copy
from fractions import Fraction
import json

import numpy as np
import pytest

from backend import penb_internal_gains as mix,penb_reference_calculation as refs
from backend import penb_assessment_calc as calc
from backend.models import demo_document
from backend.penb_assessment_models import Assessment,ZoneUse
from backend.penb_normative import Basis
from backend.penb_project_adapter import compile_project
from penb_examples import candidate

BASIS=dict(title='Synthetic declared lighting radiant50 percent input',edition='2026 implementation test',
    sha256='a'*64,locator='Selected input declaration only; no normative default or vendor output target')


@pytest.mark.parametrize('total,light,factor,expected',[
    (200.,100.,.5,Fraction(9,20)), # PE100, light100: C40+50=90
    (100.,100.,.5,Fraction(1,2)), # lighting alone
    (100.,0.,.5,Fraction(2,5)),   # people/equipment alone
    (0.,0.,.5,Fraction(0)),      # zero denominator explicitly represented
    (100.,100.,0.,Fraction(0)),  # fully radiant lighting
    (100.,100.,1.,Fraction(1)),  # fully convective lighting
])
def test_independent_component_mix_limits(total,light,factor,expected):
    assert mix.lighting_fraction(total,light,factor)==pytest.approx(float(expected),abs=1e-15)


@pytest.mark.parametrize('changes',[
    dict(lighting_convective_fraction=.5),
    dict(reference_lighting_convective_fraction=.5,lighting_gain_fraction_basis=BASIS),
    dict(reference_lighting_gain_fraction_basis=BASIS),
])
def test_actual_evidence_cannot_fill_missing_reference_or_value(changes):
    with pytest.raises(ValueError,match='podklad|podíl|podílu'):
        ZoneUse(profile_id='Adm1',**changes)


@pytest.mark.parametrize('value',[-.1,1.1,float('nan')])
def test_fraction_domain_is_not_clamped(value):
    with pytest.raises(ValueError):
        ZoneUse(profile_id='Adm1',lighting_convective_fraction=value,lighting_gain_fraction_basis=BASIS)


def test_zero_recovery_and_legacy_path_preserve_existing_hourly_value():
    assert mix.lighting_fraction(200,100,.4) is None
    assert mix.lighting_fraction(0,0,.4) is None
    assert mix.with_recoverable(200,None,100) is None
    assert mix.with_recoverable(200,.45,0)==.45
    assert mix.with_recoverable(0,0,100)==.4
    assert mix.with_recoverable(200,.45,100)==pytest.approx(float(Fraction(13,30)))


@pytest.fixture(scope='module')
def compiled_cases():
    doc=demo_document('explicit-lighting-fraction')
    cfg=candidate(doc);cfg.include_sensitivity=False;cfg.include_gain_attribution=False
    legacy=compile_project(doc,cfg)
    declared=cfg.model_copy(deep=True)
    for use in declared.zones.values():
        use.lighting_convective_fraction=.5;use.lighting_gain_fraction_basis=Basis(**BASIS)
    changed=compile_project(doc,declared)
    return doc,cfg,legacy,declared,changed


def test_project_legacy_hours_and_gain_amounts_are_unchanged(compiled_cases):
    _,cfg,legacy,declared,changed=compiled_cases
    # Only distribution changes; annual electricity and total sensible heat
    # remain exactly the existing calculation (including heat fraction once).
    assert changed['services']==legacy['services']
    for old,new in zip(legacy['actual'].zones,changed['actual'].zones):
        assert all(h.internal_convective_fraction is None for h in old.hours)
        assert old.internal_convective_fraction==new.internal_convective_fraction==.4
        for a,b in zip(old.hours,new.hours):
            assert a.internal_gains_w==b.internal_gains_w
            assert a.model_dump(exclude={'internal_convective_fraction'})==b.model_dump(exclude={'internal_convective_fraction'})
    restored=Assessment.model_validate_json(cfg.model_dump_json())
    assert all(u.lighting_convective_fraction==.4 and u.reference_lighting_convective_fraction is None for u in restored.zones.values())
    assert all(u.lighting_convective_fraction==.5 for u in declared.zones.values())


def test_project_actual_hourly_mixture_matches_independent_components(compiled_cases):
    _,_,_,_,changed=compiled_cases
    for zone in changed['actual'].zones:
        service=changed['services']['zones'][zone.id]
        for index,h in enumerate(zone.hours):
            n=(index-744)%8760
            light=service['lighting_kwh'][n]*1000*service['lighting_heat_fraction']
            other=h.internal_gains_w-light
            expected=(.4*other+.5*light)/h.internal_gains_w if h.internal_gains_w else 0.
            assert h.internal_convective_fraction==pytest.approx(expected,abs=1e-15)
        audit=changed['internal_gain_fraction_audit'][zone.id]
        assert audit['lighting_gain_fraction_basis']==BASIS
        assert audit['annual_base_convective_heat_kwh']+audit['annual_base_radiant_heat_kwh']==pytest.approx(audit['annual_base_heat_kwh'])
        assert audit['reference_lighting_recomputed'] is False


def test_reference_default_clears_actual_split_and_replaces_lighting(compiled_cases):
    _,cfg,legacy,declared,changed=compiled_cases
    before=changed['actual'].model_dump_json()
    a=refs.build_references(changed,declared,requirement_regime='existing_or_changed')
    old=refs.build_references(legacy,cfg,requirement_regime='existing_or_changed')
    for purpose,row in a.items():
        for z,oldz in zip(row['case'].zones,old[purpose]['case'].zones):
            assert [h.model_dump() for h in z.hours]==[h.model_dump() for h in oldz.hours]
            assert all(h.internal_convective_fraction is None for h in z.hours)
            audit=row['audit']['reference_internal_gain_fraction_audit'][z.id]
            assert audit['lighting_convective_fraction']==.4
            assert audit['lighting_gain_fraction_basis'] is None
            assert audit['reference_lighting_recomputed']
    assert changed['actual'].model_dump_json()==before


def test_reference_explicit_split_uses_own_heat_series_and_basis(compiled_cases):
    _,_,_,declared,changed=compiled_cases
    cfg=declared.model_copy(deep=True)
    for u in cfg.zones.values():
        u.reference_lighting_convective_fraction=.5
        u.reference_lighting_gain_fraction_basis=Basis(**BASIS)
    cfg=Assessment.model_validate_json(cfg.model_dump_json())
    row=refs.build_reference(changed,cfg)
    for zone in row['case'].zones:
        service=changed['services']['zones'][zone.id]
        for index,h in enumerate(zone.hours):
            n=(index-744)%8760
            pe=service['base_internal_gains_w'][n]-service['lighting_kwh'][n]*1000*service['lighting_heat_fraction']
            light=service['reference_lighting_kwh'][n]*1000*.8
            expected=(.4*pe+.5*light)/(pe+light) if pe+light else 0.
            assert h.internal_convective_fraction==pytest.approx(expected,abs=1e-15)
        audit=row['audit']['reference_internal_gain_fraction_audit'][zone.id]
        assert audit['lighting_gain_fraction_basis']==BASIS
        assert audit['hourly_override_used']


def test_compact_audit_can_be_reproduced_from_existing_arrays():
    # 125Wh electric*.8=100Wh heat, not a second light-energy correction.
    source=Basis(**BASIS)
    a=mix.audit([200.,0.],[.125,0.],lighting_heat_fraction=.8,
        lighting_convective_fraction=.5,source_basis=source)
    assert a['annual_lighting_heat_kwh']==.1
    assert a['annual_base_convective_heat_kwh']==.09
    assert a['annual_base_radiant_heat_kwh']==pytest.approx(.11)
    assert a['zero_base_gain_hours']==1 and a['effective_fraction_min']==0
    assert not any(isinstance(v,list) for v in a.values())
    assert not a['full_normative_validation']


def test_coupled_feedback_preserves_recovery_split_and_amount(monkeypatch,compiled_cases):
    _,cfg,_,_,changed=compiled_cases
    seen=[]
    def thermal(case,**kwargs):
        seen.append(case)
        return {'controlled_stub':True}
    def systems(*args,**kwargs):
        return dict(recoverable_zone_kwh={z.id:[.1]*8760 for z in changed['actual'].zones})
    monkeypatch.setattr(calc.epb_building,'calculate',thermal)
    monkeypatch.setattr(calc.penb_systems,'calculate',systems)
    before=changed['actual'].model_dump_json()
    result=calc.coupled_systems(changed['actual'],changed['services'],cfg)
    assert len(seen)==2 and result['recoverable_loss_iterations']==2
    for base,final in zip(changed['actual'].zones,result['physical_input'].zones):
        for a,b in zip(base.hours,final.hours):
            assert b.internal_gains_w==a.internal_gains_w+100
            assert b.internal_convective_fraction*b.internal_gains_w==pytest.approx(
                a.internal_convective_fraction*a.internal_gains_w+40,abs=1e-10)
        audit=result['internal_gain_recovery_audit'][base.id]
        assert audit['annual_added_recoverable_heat_kwh']==pytest.approx(876)
        assert audit['recoverable_convective_fraction']==.4
    assert changed['actual'].model_dump_json()==before


def test_schema_exposes_independent_actual_and_reference_declarations():
    properties=Assessment.model_json_schema()['$defs']['ZoneUse']['properties']
    assert properties['lighting_convective_fraction']['default']==.4
    assert properties['reference_lighting_convective_fraction']['default'] is None
    assert 'lighting_gain_fraction_basis' in properties and 'reference_lighting_gain_fraction_basis' in properties
    raw=ZoneUse(profile_id='Adm1',lighting_convective_fraction=.5,lighting_gain_fraction_basis=BASIS,
        reference_lighting_convective_fraction=.5,reference_lighting_gain_fraction_basis=BASIS).model_dump_json()
    assert json.loads(raw)['reference_lighting_gain_fraction_basis']==BASIS


def test_room_lighting_use_controls_both_books_without_changing_ventilation(compiled_cases):
    from backend.penb_assessment_models import ConstantLightingUse

    doc, cfg, legacy, _, _ = compiled_cases
    changed = cfg.model_copy(deep=True)
    ids = list(changed.zones)
    zid = ids[0]
    calendar = [1.0, 0.25] + [0.0] * 8758
    use = changed.zones[zid]
    use.constant_lighting_use = ConstantLightingUse(
        source_basis=BASIS, design_illuminance_lx=200, hourly_usage=calendar,
        reference_maintenance_factor=1.0)
    if len(ids) > 1:
        changed.zones[ids[1]].constant_lighting_use = ConstantLightingUse(
            source_basis=BASIS, design_illuminance_lx=0)
    new = compile_project(doc, changed)['services']['zones']
    row = new[zid]
    area = row['area_m2']
    actual_kw = area * 200 * use.lighting_w_m2_lx * use.lighting_source_factor * use.lighting_daylight_factor / 1000
    ref_kw = area * 200 * .032 * (1.7*.8 if use.residential else 1.1) * .8 / 1000
    assert row['lighting_kwh'] == pytest.approx([actual_kw * t for t in calendar])
    assert row['reference_lighting_kwh'] == pytest.approx([ref_kw * t for t in calendar])
    assert row['outdoor_flow_m3_h'] == legacy['services']['zones'][zid]['outdoor_flow_m3_h']
    if len(ids) > 1:
        assert sum(new[ids[1]]['reference_lighting_kwh']) == 0
