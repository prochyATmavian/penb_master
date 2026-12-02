"""Separate lighting controls conserve floor, electricity and heat per hour."""
from copy import deepcopy
import pytest
from backend import penb_lighting_regions as reg,penb_daylight_geometry as geo,penb_lighting,penb_declared_profiles,penb_climate
from backend.models import Document,Room
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from penb_examples import candidate
from test_penb_lighting import parameters,BASIS


def document():return Document(id='lighting-regions',name='SYNTHETIC',rooms=[Room(id='z',name='z',height=3.,polygon=[(0,0),(8,0),(8,10),(0,10)])])
def regions():
    out=[]
    for ident,x0,x1,power,source,fc,d in [('west',0.,4.,.02,1.2,.9,0.),('east',4.,8.,.04,1.5,.8,1.)]:
        spec=penb_lighting.ProjectLighting(parameters=parameters().model_copy(update=dict(specific_power_w_m2_lx=power,
            light_source_factor=source,constant_illuminance_factor=fc,maintenance_factor=.8)),
            daylight_basis=BASIS,unshaded_daylight_factor_percent=d,shading_multiplier=1.,
            absence_method='constant',constant_absence_factor=0.)
        out.append(reg.Region(id=ident,source_basis=BASIS,floor_elevation_m=0.,
            polygon_xy_m=[(x0,0.),(x1,0.),(x1,10.),(x0,10.)],lighting=spec))
    return out


def test_component_sum_preserves_nonlinear_controls_and_separate_reference_lamps():
    d=document();c=candidate(d);c.zones['z'].lighting_regions=regions();before=d.model_dump_json()
    compiled=compile_project(d,c);profile=penb_declared_profiles.resolve(c.zones['z']);weather=penb_climate.hourly()
    actual=compiled['services']['zones']['z']['lighting_kwh'];reference=compiled['services']['zones']['z']['reference_lighting_kwh']
    for i,(h,w)in enumerate(zip(profile['hours'],weather)):
        e=(h['illuminance_lx']or 0)*(h['lighting_usage']or 0)
        fd=max(0.,1-w['illuminance_lx']*.01/e)if e else 0.
        assert actual[i]==pytest.approx((40*.02*e*1.2*.9+40*.04*e*1.5*.8*fd)/1000.,abs=1e-12)
        assert reference[i]==pytest.approx(40*.032*e*1.7*(1+fd)/1000.,abs=1e-12)
        assert compiled['actual'].zones[0].hours[i+744].internal_gains_w>=actual[i]*800.
    assert len(compiled['actual'].zones)==1 and not compiled['actual'].partitions
    assert len(compiled['geometry_audit']['lighting_control_regions']['regions'])==2
    assert not compiled['lighting_audit']['z']['actual']['thermal_zoning_changed']
    assert d.model_dump_json()==before


@pytest.mark.parametrize('bad',['overlap','gap','outside','wrong_floor','duplicate_id','both_routes'])
def test_source_layout_rejects_overlap_gaps_unknown_floor_and_duplicate_systems(bad):
    d=document();raw=candidate(d).model_dump(mode='json');rr=[x.model_dump(mode='json')for x in regions()]
    if bad=='overlap':rr[1]['polygon_xy_m'][0][0]=3.;rr[1]['polygon_xy_m'][3][0]=3.
    elif bad=='gap':rr[1]['polygon_xy_m'][0][0]=5.;rr[1]['polygon_xy_m'][3][0]=5.
    elif bad=='outside':rr[1]['polygon_xy_m'][1][0]=9.
    elif bad=='wrong_floor':rr[1]['floor_elevation_m']=1.
    elif bad=='duplicate_id':rr[1]['id']='west'
    else:raw['zones']['z']['lighting_hourly']=rr[0]['lighting']
    raw['zones']['z']['lighting_regions']=rr
    with pytest.raises(ValueError):compile_project(d,Assessment.model_validate(raw))


@pytest.mark.parametrize('occupant_decides',[False,True])
def test_report_aggregation_reproduces_original_correlated_hourly_book_not_mean_FD(occupant_decides,tmp_path,monkeypatch):
    from hashlib import sha256
    from backend import store

    d=document();c=candidate(d);c.zones['z'].lighting_regions=regions()
    if occupant_decides:
        payload=b'{"z":{"lighting_selection":"occupant"}}'
        basis=BASIS.model_copy(update={'sha256':sha256(payload).hexdigest()})
        c.zones['z'].lighting_user_decision_basis=basis
        d.evidence=[dict(id='decision',filename='decision.json',kind='document',sha256=basis.sha256)]
        original=tmp_path/'evidence'/d.id/'decision'/'decision.json'
        original.parent.mkdir(parents=True)
        original.write_bytes(payload)
        monkeypatch.setattr(store,'DATA',tmp_path)
    compiled=compile_project(d,c)
    service=compiled['services']['zones']['z'];row=reg.reporting_factors(c.zones['z'],service)
    profile=penb_declared_profiles.resolve(c.zones['z'])
    rated=80*.032 if occupant_decides else 40*.02+40*.04
    baseline=sum((h['illuminance_lx']or 0)*(h['lighting_usage']or 0)for h in profile['hours'])*rated
    if occupant_decides:
        assert service['lighting_kwh']==service['reference_lighting_kwh']
        assert row['Fsource']==pytest.approx(1.7)
    assert baseline*row['Fsource']*row['FC']*row['FO']*row['FD']/1000.==pytest.approx(sum(service['lighting_kwh']),rel=1e-12)
    assert row['original_hourly_service_reproduced'] and not row['calculation_methods_accepted']
    altered=deepcopy(service);altered['lighting_kwh'][9]+=.01
    with pytest.raises(ValueError,match='original current service'):reg.reporting_factors(c.zones['z'],altered)


def test_protocol_records_actual_region_parameters_and_ignores_old_constants():
    from backend.penb_protocol_acceptance import lighting_rows
    d=document();c=candidate(d);c.zones['z'].lighting_regions=regions()
    rows=lighting_rows(dict(configuration=c.model_dump(mode='json')))
    assert rows[0]['active_choice']=='source_control_regions'
    assert rows[0]['daylight_factor']is None and rows[0]['source_factor']is None
    assert [r['parameters']['specific_power_w_m2_lx']for r in rows[0]['control_regions']]==[.02,.04]
