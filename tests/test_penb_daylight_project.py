"""Native F9 source preparation; no whole-building annual thermal campaign."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
import numpy as np
from backend import penb_daylight_geometry as g,penb_daylight_project as p,penb_daylight_radiance as r
from backend.models import demo_document,Room,Opening
from backend.penb_project_adapter import compile_project
from penb_examples import candidate
from test_penb_daylight_radiance import BASIS


def document():
    d=demo_document('SYNTHETIC optical room')
    d.rooms=[Room(id='a',name='a',height=3,polygon=[(0,0),(4,0),(4,4),(0,4)],
        openings=[Opening(id='glass',wall=0,offset=1,width=2,height=1,sill=1)])]
    return d


def request(d):
    ctx=g.context(d);materials=dict(
        black=dict(kind='diffuse_opaque',rgb=[0.,0.,0.],source_basis=BASIS,optical_definition='visible_diffuse_reflectance_RGB'),
        pane=dict(kind='glass_internal_transmissivity',rgb=[.8,.8,.8],source_basis=BASIS,optical_definition='Radiance_glass_visible_internal_transmissivity_RGB'))
    bindings={s['id']:dict(material='black',source_basis=BASIS,photometric_scope='actual_opaque_face')for s in ctx['surfaces']}
    bindings.update({o['id']:dict(material='pane',source_basis=BASIS,
        photometric_scope='actual_visible_transmitting_system_including_frame_and_dirt')for s in ctx['surfaces']for o in s['openings']})
    from test_penb_lighting import parameters
    controls=dict(source_basis=BASIS,daylight_control_factors=[1.]*8760,operating_time_fractions=[1.]*8760,
        operating_time_basis=BASIS,relative_exposure_interpretation='min_actual_control_point_lux_divided_by_profile_maintained_illuminance_capped_at_one',
        relative_exposure_interpretation_basis=BASIS)
    return dict(revision=d.revision,base_configuration=candidate(d).model_dump(mode='json'),source_basis=BASIS,
        source_geometry_sha256=ctx['geometry_source_sha256'],physical_interior_geometry_completeness_basis=BASIS,
        visible_materials=materials,facade_states=dict(open=dict(source_basis=BASIS,material_bindings=bindings)),
        facade_state_by_hour=['open']*8760,facade_control_source_basis=BASIS,ground_visible_reflectivity=.2,
        ground_visible_reflectivity_basis=BASIS,net_opaque_geometry_basis=BASIS,
        zones=dict(a=dict(point=dict(id='point_a',source_basis=BASIS,point_xyz_m=[2.,2.,.8],normal='horizontal_workplane_up'),
            working_plane_height_m=.8,control=controls,parameters=parameters().model_copy(update=dict(daylight_method='declared_factors')).model_dump(mode='json'),
            absence_method='constant',constant_absence_factor=0.)),
        accuracy=dict(source_basis=BASIS,ambient_bounces=1,ambient_divisions=256,ambient_supersamples=0,per_process_timeout_seconds=30),
        reference_policy='264-2020-Annex1-2-inherit-unlisted-visible-photometry-and-control')


def test_net_geometry_subtracts_exact_glass_area_and_preserves_source():
    d=document();before=d.model_dump_json();q=p.Request.model_validate(request(d));ctx=g.context(d)
    scene,areas=g.scene(ctx,q.visible_materials,q.facade_states['open'].material_bindings,[],BASIS,BASIS)
    assert sum(a['opaque_area_m2'] for a in areas)==pytest.approx(78.) #4*12+2*16-2
    from backend.thermal_mesh import vector_area
    emitted=sum(np.linalg.norm(vector_area(np.array(f.vertices)))for f in scene.faces)
    assert emitted==pytest.approx(80.)
    assert sum(np.linalg.norm(vector_area(np.array(f.vertices)))for f in scene.faces if f.material=='pane')==pytest.approx(2.)
    assert d.model_dump_json()==before
    with pytest.raises(ValueError,match='exactly cover'):
        g.scene(ctx,q.visible_materials,{},[],BASIS,BASIS)


def test_source_contact_and_partition_survive_thermal_merge():
    from test_penb_roof_contacts import document as roof_document
    from backend import thermal_zoning,zone_editing
    d=roof_document();d.thermal_zones=[x.model_copy(deep=True)for x in d.rooms]
    d.zoning=dict(source_signature=thermal_zoning.source_signature(d),virtual_boundaries=[])
    group=dict(id='merged',name='One thermal zone',reason='SYNTHETIC',member_ids=['a','b'],
        preserve_level_parts=True,surface_export_version='piecewise-roof-cells-1')
    merged=zone_editing.compose(d,d.thermal_zones,[group]);before=merged.model_dump_json()
    c=g.context(merged)
    inside=[s for s in c['surfaces']if set(s['source_cell_ids'])=={'a','b'}]
    assert sum(s['gross_area_m2']for s in inside)==pytest.approx(11.75)
    assert set(c['source_cell_owners'].values())=={'merged'}
    assert merged.model_dump_json()==before


@pytest.mark.parametrize('point',[[0.,2.,.8],[2.,2.,3.1],[2.,2.,-.1],[5.,2.,.8]])
def test_point_must_be_strictly_in_its_actual_source_volume(point):
    with pytest.raises(ValueError,match='strictly inside'):
        g.check_point(g.context(document()),'a',r.Sensor(id='p',source_basis=BASIS,point_xyz_m=point,normal='horizontal_workplane_up'))


def test_sloping_roof_control_point_cannot_hide_in_bounding_prism():
    from test_penb_roof_contacts import document as roof_document
    d=roof_document();c=g.context(d)
    sensor=r.Sensor(id='p',source_basis=BASIS,point_xyz_m=[6.,.1,3.5],normal='horizontal_workplane_up')
    with pytest.raises(ValueError,match='actual closed roof'):
        g.check_point(c,'b',sensor)


@pytest.mark.parametrize('mutation',['stale','outside','height','undefined','unused','glazing_semantics','short_clock','wrong_method'])
def test_invalid_preparation_rejected_before_any_ray_process(monkeypatch,mutation):
    d=document();q=request(d)
    if mutation=='stale':q['source_geometry_sha256']='b'*64
    elif mutation=='outside':q['zones']['a']['point']['point_xyz_m'][0]=5.
    elif mutation=='height':q['zones']['a']['working_plane_height_m']=1.
    elif mutation=='undefined':q['facade_state_by_hour'][0]='missing'
    elif mutation=='unused':q['facade_states']['unused']=deepcopy(q['facade_states']['open'])
    elif mutation=='glazing_semantics':
        next(v for v in q['facade_states']['open']['material_bindings'].values()if v['material']=='pane')['photometric_scope']='actual_opaque_face'
    elif mutation=='short_clock':q['zones']['a']['control']['operating_time_fractions'].pop()
    else:q['zones']['a']['parameters']['daylight_method']='explicit_indoor_lux_shortfall'
    monkeypatch.setattr(r,'_run',lambda *a,**k:pytest.fail('Invalid geometry/source must fail before executing Radiance.'))
    with pytest.raises(ValueError):p.prepare(d,q)


@pytest.fixture(scope='module')
def native_year():
    # Real complete8760 common weather / actual binary. Component source
    # preparation only; no annual heating/system/PENB/vender campaign.
    d=document();q=request(d);before=d.model_dump_json()
    out=p.prepare(d,q)
    assert d.model_dump_json()==before
    return d,q,out


def test_complete_native_year_yields_own_actual_reference_and_original_energy_consumer(native_year):
    from backend.penb_assessment_models import Assessment
    from backend import penb_declared_profiles,penb_climate,penb_lighting
    d,q,out=native_year;cfg=Assessment.model_validate(out['configuration']);use=cfg.zones['a'];spec=use.lighting_hourly
    native=out['native_calculation'];profile=penb_declared_profiles.resolve(use)
    assert len(native['hourly'])==len(spec.daylight_factors.hours)==8760
    assert native['sky_method_counts']['declared_uniform_diffuse_twilight_normalized_to_source_illuminance']==14
    assert native['traced_daylight_hours']>4000
    assert spec.daylight_factors.purpose=='actual' and spec.reference_daylight_factors.purpose=='reference'
    actual=penb_lighting.project(spec,profile,penb_climate.hourly(),16.,.8)
    reference=penb_lighting.project(spec,profile,penb_climate.hourly(),16.,.8,reference=True,residential=True)
    for i,h in enumerate(profile['hours']):
        required=(h['illuminance_lx']or 0)*(h['lighting_usage']or 0)
        indoor=native['hourly'][i]['control_point_illuminance_lx']['point_a']
        maintained=h['illuminance_lx']or 0
        expected_supply=min(1.,indoor/maintained)if maintained else 0.
        assert spec.daylight_factors.hours[i].daylight_supply_factor==pytest.approx(expected_supply,abs=1e-14)
        expected=16.*.032*required*1.7*.8*(1-expected_supply)
        assert actual['hourly'][i]['total_wh']==pytest.approx(expected,abs=1e-9)
        assert actual['hourly'][i]['internal_heat_wh']==pytest.approx(expected*.8,abs=1e-9)
    assert reference['total_kwh']==pytest.approx(actual['total_kwh']) #same explicit lamp fixture
    compiled=compile_project(d,cfg)
    assert compiled['geometry_audit']['native_daylight_preparation']['rows'][0]['source_operands_unchanged']
    assert compiled['services']['zones']['a']['lighting_kwh']==pytest.approx([h['total_wh']/1000 for h in actual['hourly']])
    assert out['read_only'] and not out['project_mutated'] and not out['can_issue']
    assert actual['native_daylight_preparation']['upstream_native_ray_tracing_executed']


@pytest.mark.parametrize('what',['geometry','north','profile','factors','request','implementation','zone'])
def test_source_changes_cannot_reuse_old_native_daylight_in_main_compiler(native_year,what):
    from backend.penb_assessment_models import Assessment
    d,_,out=native_year;d=d.model_copy(deep=True);raw=deepcopy(out['configuration'])
    receipt=raw['zones']['a']['lighting_hourly']['native_daylight_preparation']
    if what=='geometry':d.rooms[0].openings[0].width=1.9
    elif what=='north':d.settings.north=20.
    elif what=='profile':raw['zones']['a']['profile_id']='Obyt1'
    elif what=='factors':raw['zones']['a']['lighting_hourly']['daylight_factors']['hours'][12]['daylight_supply_factor']=.123
    elif what=='request':receipt['source_input']['source_geometry_sha256']='f'*64
    elif what=='implementation':receipt['raytracer_implementation_sha256']='f'*64
    else:receipt['source_zone_id']='wrong'
    with pytest.raises(ValueError):compile_project(d,Assessment.model_validate(raw))


def test_native_two_control_regions_keep_one_thermal_zone_and_own_hourly_optics():
    from backend.penb_assessment_models import Assessment
    from backend import penb_declared_profiles
    d=document();q=request(d);single=q['zones'].pop('a');q['regions']={}
    for ident,x0,x1,fdc,source in [('west',0.,2.,1.,1.2),('east',2.,4.,.4,1.5)]:
        reg=deepcopy(single);reg['point']['id']=ident;reg['point']['point_xyz_m'][0]=(x0+x1)/2
        reg['control']['daylight_control_factors']=[fdc]*8760;reg['parameters']['light_source_factor']=source
        reg.update(logical_zone_id='a',layout=dict(source_basis=BASIS,floor_elevation_m=0.,
            polygon_xy_m=[[x0,0.],[x1,0.],[x1,4.],[x0,4.]]))
        q['regions'][ident]=reg
    out=p.prepare(d,q);cfg=Assessment.model_validate(out['configuration']);compiled=compile_project(d,cfg)
    use=cfg.zones['a'];assert use.lighting_hourly is None and len(use.lighting_regions)==2
    assert len(compiled['actual'].zones)==1 and not compiled['actual'].partitions
    profile=penb_declared_profiles.resolve(use);native=out['native_calculation'];service=compiled['services']['zones']['a']
    assert len(compiled['geometry_audit']['native_daylight_preparation']['rows'])==2
    for i,h in enumerate(profile['hours']):
        maintained=h['illuminance_lx']or 0;required=maintained*(h['lighting_usage']or 0)
        actual=0.;reference=0.
        for region in use.lighting_regions:
            indoor=native['hourly'][i]['control_point_illuminance_lx'][region.id]
            supply=min(1.,indoor/maintained)if maintained else 0.
            control=1. if region.id=='west'else .4;source=1.2 if region.id=='west'else 1.5
            actual+=8.*.032*required*source*.8*(1-supply*control)/1000.
            reference+=8.*.032*required*1.7*.8*(1-supply*control)/1000.
        assert service['lighting_kwh'][i]==pytest.approx(actual,abs=1e-12)
        assert service['reference_lighting_kwh'][i]==pytest.approx(reference,abs=1e-12)
        assert service['hourly_gain_sources_w']['lighting'][i]==pytest.approx(actual*800.,abs=1e-9)
    damaged=deepcopy(out['configuration']);damaged['zones']['a']['lighting_regions'][0]['polygon_xy_m'][1][0]=1.9
    with pytest.raises(ValueError,match='different lighting-control'):compile_project(d,Assessment.model_validate(damaged))
