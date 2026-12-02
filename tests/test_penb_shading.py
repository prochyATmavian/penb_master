"""Source rule boundary transitions and independent reference/actual optics."""
import pytest
from backend import penb_shading as shading, penb_assessment_calc as calc
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


def test_manual_hysteresis_uses_strict_inequalities_and_retains_previous_state():
    # Hand-audited sequence from table B.24, including both threshold ties.
    r=shading.manual_factors([0,200,300,301,300,250,200,199,250,301])
    assert r['factors']==[1,1,1,.2,.2,.2,.2,1,1,.2]
    assert r['final_closed'] and r['threshold_equality']=='retain_previous_state'
    assert shading.manual_factors([250],initial_closed=True)['factors']==[.2]
    assert shading.manual_factors([250],initial_closed=False)['factors']==[1]


@pytest.mark.parametrize('series',[[],[-1],[float('nan')],[float('inf')]])
def test_invalid_or_signed_radiation_is_not_clipped(series):
    with pytest.raises(ValueError):shading.manual_factors(series)


def test_reference_blinds_affect_only_eligible_windows_and_not_opaque_sun():
    doc=demo_document('reference-blinds');cfg=candidate(doc)
    compiled=compile_project(doc,cfg);actual_before=compiled['actual'].model_dump(mode='json')
    reference,_=calc.reference(compiled,cfg)
    entries={e['id']:e for e in compiled['envelope']}
    changed=0
    for az,rz in zip(compiled['actual'].zones,reference.zones):
        for a,r in zip(az.surfaces,rz.surfaces):
            e=entries[a.id]
            if r.solar_plane.endswith('__reference_manual_blind'):
                changed+=1
                assert e['construction_kind']=='window'
                assert a.solar_plane!=r.solar_plane
                for h,actual_h in zip(rz.hours,az.hours):
                    base=actual_h.irradiation_w_m2[a.solar_plane]
                    value=h.irradiation_w_m2[r.solar_plane]
                    assert value in [base,base*.2]
                    assert h.irradiation_w_m2[a.solar_plane]==base
            else:assert r.solar_plane==a.solar_plane
    assert changed>0 and compiled['reference_shading_audit']
    assert compiled['actual'].model_dump(mode='json')==actual_before
    assert any(x['closed_hours']>0 for x in compiled['reference_shading_audit'])
    cfg.reference_blind_control='legacy_uncontrolled'
    old,_=calc.reference(compiled,cfg)
    assert all(not s.solar_plane.endswith('__reference_manual_blind') for z in old.zones for s in z.surfaces)
