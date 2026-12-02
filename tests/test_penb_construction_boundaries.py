"""Independent equations, physical limits and full U/geometry operand transfer."""
from copy import deepcopy
import math
import pytest
from fastapi.testclient import TestClient
from backend import penb_construction_boundaries as c,penb_constructions as opaque
from backend.penb_assessment_models import Construction,Assessment
from backend.models import demo_document
from backend.app import app
from penb_examples import candidate

BASIS=dict(title='Authored boundary-operator physical input',edition='2026-10-31',
    locator='Independent unit/limit tests, no real property or normative default assertion',sha256='b'*64)


def gap(**kw):
    raw=dict(method='ISO6946-annexD-layer',source_basis=BASIS,thickness_m=.05,
        heat_flow='horizontal',inclination_from_horizontal_deg=90,mean_temperature_c=10,
        temperature_difference_k=5,hot_surface_emissivity=.9,cold_surface_emissivity=.9,
        width_m=2,length_m=3,no_ventilation=True,glazing_or_frame_cavity=False,parallel_faces=True)
    raw.update(kw);return raw


def assembly():
    def material(name,kind,resistance):
        return dict(name=name,kind=kind,resistance_m2k_w=resistance,basis=BASIS)
    mats=dict(inner=material('Inner lining','declared_resistance',.2),
        gap=material('Existing air gap','air_layer',.18),outer=material('Exterior facing','declared_resistance',.15))
    return dict(name='Authored vented wall',scope='opaque_plane_air_to_air',source_basis=BASIS,
        input_status='documented',layout_note='Exact series layers, explicitly inside to outside.',
        surface_resistance_inside_m2k_w=.13,surface_resistance_outside_m2k_w=.04,
        surface_resistance_basis=BASIS,layers=[dict(id=k,name=k) for k in mats],
        sections=[dict(id='whole',area_fraction=1,materials=mats)],
        corrections=[dict(kind=k,status='not_applicable',note='Authored flat fixture without this physical mechanism.')
            for k in ['air_voids','mechanical_fasteners','inverted_roof']],correction_policy='apply_all')


def ventilation(opening):
    return dict(method='ISO6946-ventilated-assembly',source_basis=BASIS,layer_order='inside_to_outside',
        unventilated_assembly=assembly(),air_layer_id='gap',openings_mm2_per_unit=opening,
        opening_reference='per_m_horizontal_length_vertical_layer',heat_flow='horizontal',
        limited_air_exchange_with_outdoors=True,no_air_exchange_with_inside=True,
        sheltered_outside_surface=dict(method='ISO6946-table7',source_basis=BASIS,
            side='still_air_at_ventilated_cavity',heat_flow='horizontal'))


@pytest.mark.parametrize('flow,expected',[('upward',.10),('horizontal',.13),('downward',.17)])
def test_source_table7_and_same_still_air_on_vented_side(flow,expected):
    for side in ['internal','still_air_at_ventilated_cavity']:
        r=c.surface(dict(method='ISO6946-table7',source_basis=BASIS,side=side,heat_flow=flow))
        assert r['resistance_m2k_w']==expected
    assert c.surface(dict(method='ISO6946-table7',source_basis=BASIS,side='external',heat_flow=flow))['resistance_m2k_w']==.04


def test_surface_annexC_independent_hc_hr_and_nonplanar_area():
    r=dict(method='ISO6946-annexC',source_basis=BASIS,side='external',heat_flow='horizontal',
        mean_temperature_c=10,hemispherical_emissivity=.9,surface_wind_m_s=4)
    answer=c.surface(r)
    expected=1/(20+.9*4*5.67e-8*283.15**3)
    assert answer['resistance_m2k_w']==pytest.approx(expected,abs=1e-14)
    r['protrusion']=dict(source_basis=BASIS,material_conductivity_w_mk=50,thermally_insulated=False,
        projected_area_m2=1,actual_surface_area_m2=2)
    assert c.surface(r)['resistance_m2k_w']==pytest.approx(expected/2)
    r['protrusion']['material_conductivity_w_mk']=2.5
    assert c.surface(r)['resistance_m2k_w']==pytest.approx(expected)
    r['protrusion'].update(material_conductivity_w_mk=50,thermally_insulated=True)
    assert c.surface(r)['resistance_m2k_w']==pytest.approx(expected)


@pytest.mark.parametrize('flow,d,expected',[('horizontal',.02,.175),('upward',.0125,.155),
    ('downward',.025,.19),('downward',.2,.225)])
def test_table8_exact_samples_and_prescribed_interpolation(flow,d,expected):
    r=c.air_gap(gap(method='ISO6946-table8',thickness_m=d,heat_flow=flow,
        inclination_from_horizontal_deg=90 if flow=='horizontal' else 0,width_m=5,length_m=5))
    assert r['resistance_m2k_w']==pytest.approx(expected,abs=1e-14)


def test_large_gap_blackbody_two_surface_series_radiation_and_high_delta_branch():
    # Two black facing plates -> hr=4 sigma T^3; the gas conductance is
    # independently max(k_air/d,1.25) for the stated low-delta vertical case.
    raw=gap(hot_surface_emissivity=1,cold_surface_emissivity=1)
    got=c.air_gap(raw);hr=4*5.67e-8*283.15**3
    assert got['resistance_m2k_w']==pytest.approx(1/(1.25+hr),abs=1e-14)
    raw['temperature_difference_k']=8
    got=c.air_gap(raw)
    assert got['convective_coefficient_w_m2k']==pytest.approx(.73*2,abs=1e-14)
    assert got['resistance_m2k_w']==pytest.approx(1/(1.46+hr),abs=1e-14)


def test_downward_and_tilt_interpolation_do_not_change_radiation():
    raw=gap(heat_flow='downward',inclination_from_horizontal_deg=0,temperature_difference_k=12)
    down=c.air_gap(raw);vertical=c.air_gap({**raw,'heat_flow':'horizontal','inclination_from_horizontal_deg':90})
    half=c.air_gap({**raw,'inclination_from_horizontal_deg':45})
    expected=max(.5,.09*12**.187*.05**(-.44))
    assert down['convective_coefficient_w_m2k']==pytest.approx(expected)
    assert half['convective_coefficient_w_m2k']==pytest.approx((expected+vertical['convective_coefficient_w_m2k'])/2)
    assert down['radiative_coefficient_w_m2k']==half['radiative_coefficient_w_m2k']==vertical['radiative_coefficient_w_m2k']


def test_small_square_void_radiation_view_factor_and_reflective_limit():
    raw=gap(method='ISO6946-annexD-void',width_m=.05,hot_surface_emissivity=1,cold_surface_emissivity=1)
    got=c.air_gap(raw);hr0=4*5.67e-8*283.15**3
    assert got['radiative_coefficient_w_m2k']==pytest.approx(hr0/math.sqrt(2),abs=1e-14)
    raw['hot_surface_emissivity']=0
    assert c.air_gap(raw)['radiative_coefficient_w_m2k']==0
    assert c.air_gap(raw)['resistance_m2k_w']==pytest.approx(1/1.25)


@pytest.mark.parametrize('opening,expected,regime',[(0,.70,'unventilated'),(500,.70,'unventilated'),
    (1000,.58,'slightly_ventilated'),(1500,.46,'well_ventilated'),(3000,.46,'well_ventilated')])
def test_ventilation_interpolates_whole_R_not_U_and_removes_outer_layers(opening,expected,regime):
    raw=ventilation(opening);before=deepcopy(raw)
    got=c.ventilated_assembly(raw)
    assert got['total_resistance_m2k_w']==pytest.approx(expected,abs=1e-14)
    assert got['u_w_m2k']==pytest.approx(1/expected,abs=1e-14)
    assert got['ventilation_regime']==regime and got['retained_layer_ids']==['inner']
    assert got['excluded_for_well_ventilated']==['gap','outer']
    assert raw==before


def test_computed_cavity_is_consumed_by_real_assembly_and_building_compiler():
    from backend.penb_project_adapter import compile_project
    a=assembly();computed=c.air_gap(gap())
    a['sections'][0]['materials']['gap']=computed['material']
    u=1/(.13+.2+computed['resistance_m2k_w']+.15+.04)
    ctor=Construction(assembly=a,capacity_j_m2k=35000)
    assert ctor.u_w_m2k==pytest.approx(u,abs=1e-14)
    doc=demo_document('SYNTHETIC actual air-space-to-building operand')
    cfg=candidate(doc);cfg.constructions['wall']=ctor
    compiled=compile_project(doc,Assessment.model_validate(cfg.model_dump(mode='json')))
    walls=[x for x in compiled['envelope'] if x['construction']=='wall']
    assert walls and all(x['u_w_m2k']==pytest.approx(u,abs=1e-14) for x in walls)


def test_unventilated_corrected_assembly_uses_its_original_complete_method():
    r=ventilation(400)
    r['unventilated_assembly']['corrections'][1].update(status='calculated',delta_u_w_m2k=.02,basis=BASIS)
    result=c.ventilated_assembly(r)
    assert result['well_ventilated_result'] is None
    assert result['u_w_m2k']==pytest.approx(1/.7+.02)
    assert result['applied_correction_w_m2k']==.02


def test_corrections_after_removing_layers_are_independent_source_operands():
    r=ventilation(1500)
    r['unventilated_assembly']['corrections'][1].update(status='calculated',delta_u_w_m2k=.1,basis=BASIS)
    with pytest.raises(ValueError,match='znovu posuďte'):c.ventilated_assembly(r)
    r['well_ventilated_corrections']=deepcopy(assembly()['corrections'])
    r['well_ventilated_corrections'][1].update(status='calculated',delta_u_w_m2k=.02,basis=BASIS)
    result=c.ventilated_assembly(r)
    assert result['unventilated_result'] is None
    assert result['u_w_m2k']==pytest.approx(1/.46+.02)
    r['openings_mm2_per_unit']=1000
    with pytest.raises(ValueError,match='samostatné doložené'):c.ventilated_assembly(r)
    r.update(combined_delta_u_w_m2k=.03,combined_correction_basis=BASIS,combined_correction_policy='apply_all')
    result=c.ventilated_assembly(r)
    assert result['u_w_m2k']==pytest.approx(1/.58+.03)
    assert result['applied_correction_w_m2k']==.03


@pytest.mark.parametrize('position',['inside_cavity','outside_cavity'])
@pytest.mark.parametrize('opening',[500,750,1000,1250,1500])
def test_taper_and_ventilation_integrate_local_R_before_area_averaging(position,opening):
    r=ventilation(opening)
    r['unventilated_assembly']['tapered_layer']=dict(method='iso6946_2017_annex_e',
        id='slope',name='Explicit variable insulation',design_conductivity_w_mk=.04,
        source_basis=BASIS,geometry_basis=BASIS,
        parts=[dict(id='rectangle',geometry=dict(shape='rectangle',length_along_fall_m=5,width_m=2,
            thickness_start_m=.02,thickness_end_m=.2))])
    r.update(tapered_layer_position=position,tapered_ventilation_distribution='uniform_over_assessed_surface')
    result=c.ventilated_assembly(r)
    f=max(0,min(1,(opening-500)/1000));remaining=1 if position=='inside_cavity' else 1-f
    base_r=(1-f)*.7+f*.46
    # Independent direct midpoint quadrature of the actual parallel local
    # conductances; does not call the logarithmic AnnexE implementation.
    n=50000
    integral=sum(1/(base_r+remaining*(.02+.18*(i+.5)/n)/.04) for i in range(n))/n
    assert result['u_w_m2k']==pytest.approx(integral,rel=2e-9,abs=1e-10)
    if 500<opening<1500:
        assert result['tapered_ventilation_calculation']['local_R_interpolated_before_area_integration']


def test_full_ventilation_does_not_calculate_an_excluded_outer_metal_bridge():
    r=ventilation(1500)
    r['unventilated_assembly']['sections'][0]['area_fraction']=.5
    other=deepcopy(r['unventilated_assembly']['sections'][0]);other.update(id='other',area_fraction=.5)
    r['unventilated_assembly']['sections'].append(other)
    # This metal/non-metal section requires ISO10211 in the unventilated
    # assembly, but is entirely outside the well-ventilated cavity.
    other['materials']['outer']=dict(name='Outer metal element',kind='solid_metal',
        resistance_m2k_w=.01,basis=BASIS)
    answer=c.ventilated_assembly(r)
    assert answer['u_w_m2k']==pytest.approx(1/.46)
    assert answer['unventilated_result'] is None
    r['openings_mm2_per_unit']=1000
    with pytest.raises(ValueError,match='ISO 10211'):c.ventilated_assembly(r)


@pytest.mark.parametrize('change',[
    dict(thickness_m=.31),dict(glazing_or_frame_cavity=True),dict(no_ventilation=False),
    dict(width_m=.1),dict(mean_temperature_c=float('nan')),
    dict(method='ISO6946-table8',hot_surface_emissivity=.05),
    dict(heat_flow='horizontal',inclination_from_horizontal_deg=20)])
def test_unsupported_source_conditions_fail_instead_of_using_table_defaults(change):
    with pytest.raises(ValueError):c.air_gap(gap(**change))


def test_API_publishes_exact_typed_operations_and_no_dynamic_code_or_path(tmp_path,monkeypatch):
    from backend import penb_extended_methods as methods
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-source-operators')
    with TestClient(app,base_url='http://127.0.0.1') as client:
        schema=client.get('/api/penb/extended-methods').json()
        for operation,(model,function) in c.OPERATORS.items():assert operation in schema['operations']
        raw=gap();expected=c.air_gap(raw)
        response=client.post('/api/penb/extended-methods/calculate',json=dict(operation='construction_air_gap_iso6946',payload=raw))
        assert response.status_code==200 and response.json()==expected
        assert client.post('/api/penb/extended-methods/calculate',json=dict(operation='exec',payload={})).status_code==422
        raw['unexpected_override']=0
        assert client.post('/api/penb/extended-methods/calculate',json=dict(operation='construction_air_gap_iso6946',payload=raw)).status_code==422
