"""Independent laboratory operands, projected-area balance and real compiler use."""
from copy import deepcopy
import math
import pytest
from fastapi.testclient import TestClient

from backend import penb_opening_transmittance as o
from backend.penb_assessment_models import Construction, Assessment
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from backend.app import app
from penb_examples import candidate

BASIS=dict(title='ENSATEC247577, ENERGY70',edition='2019-04-30',
    locator='Pages2–5: ISO10077 component equation, section width and published Uw',
    sha256='990645cf0028f674106045ff1fbf2a19e66134ce6b7ce7b94c421f97ea380b3b')


def opening(w=.7,h=.8,ug=1.1,psi=.08):
    # Exact nominal dimensions and section width are independent report inputs;
    # rounded per-side areas in the printed report are NOT silently normalized.
    width=.1037
    ag=(w-2*width)*(h-2*width)
    return dict(method='ISO10077-1-component-area-edge-sum',source_basis=BASIS,kind='window',
        overall_projected_area_m2=w*h,projection_convention='ISO10077-projected-frame-and-visible-infill-areas',
        component_conditions='all_components_at_the_same_declared_application_conditions',
        frames=[dict(id='frame',source_basis=BASIS,projected_area_m2=w*h-ag,u_w_m2k=1.7)],
        infills=[dict(id='glass',kind='glazing',source_basis=BASIS,projected_area_m2=ag,u_w_m2k=ug)],
        junctions=[dict(id='edge',source_basis=BASIS,kind='glazing_frame',infill_id='glass',
            length_m=2*(w+h-4*width),psi_w_mk=psi,already_in_component_u=False)],
        all_infill_edges_assessed_basis=BASIS)


UG=[3.2,2.8,2.7,2.,1.6,1.4,1.3,1.1,1.,.7,.6]
PSI=[.06]*3+[.08]*8
PRODUCT_CASES=[(.7,.8,[2.71,2.51,2.45,2.17,1.96,1.85,1.80,1.70,1.65,1.49,1.44]),
    (.8,1.2,[2.82,2.57,2.51,2.15,1.90,1.78,1.72,1.60,1.54,1.35,1.29])]


@pytest.mark.parametrize('w,h,ug,psi,published',[
    (w,h,ug,psi,uw) for w,h,values in PRODUCT_CASES for ug,psi,uw in zip(UG,PSI,values)])
def test_22_independent_laboratory_results_at_the_published_rounding(w,h,ug,psi,published):
    actual=o.calculate(opening(w,h,ug,psi))['u_w_m2k']
    # The report prints two decimals. No fitted coefficients or percent band.
    assert abs(actual-published)<=.005
    assert round(actual,2)==published


def test_several_glasses_panels_and_bars_are_counted_once():
    r=opening()
    r['solar_factor_definition']='already_angle_corrected'
    r['kind']='door';r['door_use']='pedestrian';r['overall_projected_area_m2']=3
    r['frames'][0].update(projected_area_m2=.5,u_w_m2k=2)
    r['infills']=[dict(id='g1',kind='glazing',source_basis=BASIS,projected_area_m2=.75,u_w_m2k=1,
        solar_factor=.6,solar_factor_basis=BASIS),
        dict(id='g2',kind='glazing',source_basis=BASIS,projected_area_m2=.25,u_w_m2k=1.2,
            solar_factor=.4,solar_factor_basis=BASIS),
        dict(id='panel',kind='opaque_panel',source_basis=BASIS,projected_area_m2=1.5,u_w_m2k=.5)]
    r['junctions']=[dict(id=name,source_basis=BASIS,kind=kind,infill_id=parent,
        length_m=length,psi_w_mk=psi,already_in_component_u=False) for name,kind,parent,length,psi in [
            ('e1','glazing_frame','g1',3,.05),('e2','glazing_frame','g2',2,.04),
            ('p','panel_frame','panel',3,.01),('bar','glazing_bar','g1',.7,.02)]]
    before=deepcopy(r);answer=o.calculate(r)
    h=1+.75+.3+.75+.15+.08+.03+.014
    assert answer['total_conductance_w_k']==pytest.approx(h,abs=1e-14)
    assert answer['u_w_m2k']==pytest.approx(h/3)
    assert answer['effective_solar_transmittance']==pytest.approx((.75*.6+.25*.4)/3)
    assert answer['frame_fraction']+answer['glazing_fraction']+answer['opaque_panel_fraction']==pytest.approx(1)
    assert answer['installation_bridge_included'] is False and r==before


def test_unknown_optics_are_not_invented_and_the_application_is_not_approved():
    r=o.calculate(opening())
    assert r['effective_solar_transmittance'] is None
    assert 'effective_solar_transmittance' not in r['implementation_fields']
    assert not r['solar_optics_complete'] and not r['full_standard_method_accepted']
    assert not r['whole_PENB_accepted'] and not r['can_issue']


def test_sourced_negative_edge_residual_is_not_clamped_if_whole_product_is_positive():
    r=opening(psi=-.01);answer=o.calculate(r)
    frame,glass=r['frames'][0],r['infills'][0]
    expected=(frame['projected_area_m2']*frame['u_w_m2k']
        +glass['projected_area_m2']*glass['u_w_m2k']-.01*r['junctions'][0]['length_m'])/r['overall_projected_area_m2']
    assert answer['u_w_m2k']==pytest.approx(expected)
    assert answer['junctions'][0]['conductance_w_k']<0


def test_component_sum_enters_real_construction_and_operational_envelope():
    request=opening();request['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    request['solar_factor_definition']='already_angle_corrected'
    result=o.calculate(request)
    doc=demo_document('SYNTHETIC laboratory-window operand transfer')
    cfg=candidate(doc)
    cfg.constructions['window']=Construction(**result['implementation_fields'],capacity_j_m2k=0)
    compiled=compile_project(doc,Assessment.model_validate(cfg.model_dump(mode='json')))
    windows=[x for x in compiled['envelope'] if x['construction']=='window']
    assert windows and all(x['u_w_m2k']==pytest.approx(result['u_w_m2k']) for x in windows)
    thermal=[s for z in compiled['actual'].zones for s in z.surfaces if s.kind=='window']
    assert thermal and all(s.window_solar_transmittance==pytest.approx(
        result['effective_solar_transmittance']*cfg.fixed_shading_factor) for s in thermal)


def test_normal_incidence_g_is_not_silently_sent_as_hourly_effective_g():
    r=opening();r['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    r['solar_factor_definition']='normal_incidence'
    uncorrected=o.calculate(r)
    assert uncorrected['effective_solar_transmittance'] is None
    assert not uncorrected['solar_optics_complete']
    assert 'effective_solar_transmittance' not in uncorrected['implementation_fields']
    r.update(incidence_correction_factor=.9,incidence_correction_basis=BASIS)
    corrected=o.calculate(r)
    assert corrected['effective_solar_transmittance']==pytest.approx(
        uncorrected['supplied_solar_transmittance_per_overall_area']*.9)
    assert corrected['angular_correction_applied_once']
    r['solar_factor_definition']='already_angle_corrected'
    with pytest.raises(ValueError):o.calculate(r)


@pytest.mark.parametrize('mutation',[
    lambda r:r['frames'][0].update(projected_area_m2=.1),
    lambda r:r['junctions'][0].update(infill_id='unknown'),
    lambda r:r['junctions'][0].update(kind='panel_frame'),
    lambda r:r['junctions'][0].update(already_in_component_u=True),
    lambda r:r['junctions'][0].update(psi_w_mk=-100),
    lambda r:r['frames'][0].update(id='glass'),
    lambda r:r['infills'][0].update(solar_factor=.6),
    lambda r:r['infills'][0].update(kind='opaque_panel'),
    lambda r:r['frames'][0].update(u_w_m2k=math.nan),
    lambda r:r.update(kind='door'),
    lambda r:r.update(door_use='pedestrian'),
])
def test_inconsistent_or_unbounded_inputs_fail_before_use(mutation):
    r=opening();mutation(r)
    with pytest.raises(ValueError):o.calculate(r)


@pytest.mark.parametrize('closed',[0,.5,1])
@pytest.mark.parametrize('resistance',[0,.15,2])
def test_declared_shutter_R_preserves_open_and_closed_limits(closed,resistance):
    result=o.shutter(dict(method='ISO10077-declared-additional-shutter-resistance',source_basis=BASIS,
        opening_u_w_m2k=1.6,additional_resistance_m2k_w=resistance,resistance_basis=BASIS,
        closed_time_fraction=closed,operating_fraction_basis=BASIS))
    u_closed=1/(1/1.6+resistance)
    assert result['u_closed_w_m2k']==pytest.approx(u_closed)
    assert result['time_mean_u_w_m2k']==pytest.approx((1-closed)*1.6+closed*u_closed)
    assert result['average_is_not_hourly_main_input'] and result['actual_hourly_shutter_schedule_required']


def test_exact_typed_API_operation_runs_without_accepting_executable_inputs(tmp_path,monkeypatch):
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-opening-operators')
    with TestClient(app,base_url='http://127.0.0.1') as client:
        inventory=client.get('/api/penb/extended-methods').json()['operations']
        for name in o.OPERATORS:assert name in inventory
        r=opening();before=deepcopy(r)
        response=client.post('/api/penb/extended-methods/calculate',json=dict(operation='opening_transmittance_iso10077',payload=r))
        assert response.status_code==200 and response.json()==o.calculate(r)
        assert r==before
        r['source_path']='/tmp/untrusted.py'
        assert client.post('/api/penb/extended-methods/calculate',json=dict(operation='opening_transmittance_iso10077',payload=r)).status_code==422
