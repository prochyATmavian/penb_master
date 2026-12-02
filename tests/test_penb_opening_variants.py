"""Source conditions, analytical resistance checks and ordinary intake use."""
from copy import deepcopy
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient

from backend import penb_opening_variants as v, penb_opening_transmittance as c
from backend import penb_construction_preparation as preparation
from backend import penb, penb_workflow
from backend.app import app
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from test_penb_opening_transmittance import BASIS, opening
from test_penb_construction_preparation import request, with_window
from test_penb_workflow import supplied


def film_input(tilt=90):
    return dict(method='ISO10077-D1-typical-films',source_basis=BASIS,
        glazing_inclination_from_horizontal_deg=tilt,surface_emissivity=.84)


def air_input(thickness=12,surfaces='both_uncoated'):
    return dict(method='ISO10077-E1-air-space',source_basis=BASIS,thickness_mm=thickness,
        facing_surfaces=surfaces,orientation='vertical',fill='air',ventilation='unventilated',
        mean_glazing_temperature_k=283,glazing_surface_temperature_difference_k=15)


def boundaries():
    return dict(source_basis=BASIS,surface_films=film_input(),interglazing_space=air_input(),
        perimeter_gap_mm=3,excess_air_exchange_prevented=False,gap_control_basis=BASIS,
        component_u_conditions='individual_air_to_air_U_including_the_declared_surface_films')


def pair_input():
    return dict(**boundaries(),method='ISO10077-1-coupled-glazing-equation5',
        outer_glazing_u_w_m2k=5.6,outer_glazing_basis=BASIS,
        inner_glazing_u_w_m2k=2.8,inner_glazing_basis=BASIS)


def double_input():
    return dict(**boundaries(),method='ISO10077-1-double-window-equation4',
        outer_window=opening(ug=5.6),inner_window=opening(ug=2.8),common_projected_area_basis=BASIS)


def coupled_input():
    r=opening();r.update(method='ISO10077-1-coupled-window',
        frame_conditions='Uf_for_the_complete_coupled_frame_not_either_single_frame',
        junction_conditions='psi_for_the_complete_coupled_glazing_and_frame')
    row=r['infills'][0];row.pop('u_w_m2k');row['glazing_pair']=pair_input()
    return r


@pytest.mark.parametrize('angle,expected',[(0,.10),(59.999999,.10),(60,.13),(90,.13)])
def test_D1_threshold_includes_exactly_sixty_degrees(angle,expected):
    assert v.films(film_input(angle))['removed_inner_film_m2k_w']==expected
    assert v.films(film_input(angle))['removed_outer_film_m2k_w']==.04


def test_E1_low_emissivity_and_wide_gap_are_not_opaque_wall_air_layer():
    assert v.gap(air_input())['resistance_m2k_w']==.173
    assert v.gap(air_input(15,'one_coated_e0.1'))['resistance_m2k_w']==.447
    assert v.gap(air_input(50,'one_coated_e0.1'))['resistance_m2k_w']==.406
    for changed in [dict(thickness_mm=100),dict(thickness_mm=10),dict(fill='argon'),
            dict(orientation='inclined'),dict(mean_glazing_temperature_k=293),
            dict(ventilation='ventilated')]:
        with pytest.raises(ValueError):v.gap({**air_input(),**changed})


def test_glazing_pair_matches_independent_exact_fraction_and_removes_films_once():
    r=pair_input();before=deepcopy(r);result=v.glazing_pair(r)
    # Independent rational calculation from the actual read source operands.
    expected=Fraction(7000,3771)
    assert result['u_w_m2k']==pytest.approx(float(expected),abs=1e-14)
    assert result['u_w_m2k']!=pytest.approx(1/(1/5.6+.173+1/2.8))
    assert result['result_scope']=='combined_glazing_Ug_not_whole_window_Uw'
    assert not result['solar_factor_inferred'] and r==before


def test_declared_space_supports_measured_large_cavity_without_table_extrapolation():
    r=pair_input();r['interglazing_space']=dict(method='documented-interglazing-space-resistance',
        source_basis=BASIS,resistance_m2k_w=.17,determination='measurement',
        actual_geometry_and_surface_conditions_basis=BASIS,excludes_surface_films=True)
    result=v.glazing_pair(r)
    assert result['u_w_m2k']==pytest.approx(float(Fraction(28,15)))
    assert not result['interglazing_space']['interpolated']


@pytest.mark.parametrize('operation,builder',[(v.glazing_pair,pair_input),(v.double_window,double_input)])
def test_ventilation_limit_and_inconsistent_resistance_stop_before_computation(operation,builder):
    r=builder();r['perimeter_gap_mm']=3.001
    with pytest.raises(ValueError,match='3 mm'):operation(r)
    r['excess_air_exchange_prevented']=True
    assert operation(r)['u_w_m2k']>0
    r=builder();r['surface_films']=dict(method='documented-component-surface-films',
        source_basis=BASIS,removed_inner_film_m2k_w=10,removed_outer_film_m2k_w=.04)
    with pytest.raises(ValueError,match='odečítaným'):operation(r)


def test_E1_cannot_be_silently_used_for_an_inclined_pair():
    r=pair_input();r['surface_films']=film_input(45)
    with pytest.raises(ValueError,match='svislé'):v.glazing_pair(r)
    r['surface_films']['surface_emissivity']=.1
    with pytest.raises(ValueError):v.glazing_pair(r)


def test_two_complete_windows_are_not_treated_as_two_glasses():
    r=double_input();result=v.double_window(r)
    expected=1/(1/c.calculate(r['outer_window'])['u_w_m2k']-.13+.173-.04
        +1/c.calculate(r['inner_window'])['u_w_m2k'])
    assert result['u_w_m2k']==pytest.approx(expected)
    assert result['u_w_m2k']!=pytest.approx(v.glazing_pair(pair_input())['u_w_m2k'])
    assert not result['solar_optics_complete'] and result['glazing_area_m2'] is None
    r['inner_window']=opening(.8,1.2)
    with pytest.raises(ValueError,match='společný průmět'):v.double_window(r)


def test_coupled_frame_uses_combined_Ug_but_keeps_sourced_complete_Uf_and_psi():
    r=coupled_input();before=deepcopy(r);result=v.coupled_window(r)
    regular=opening();regular['infills'][0]['u_w_m2k']=float(Fraction(7000,3771))
    assert result['u_w_m2k']==pytest.approx(c.calculate(regular)['u_w_m2k'])
    assert result['glazing_pairs']['glass']['u_w_m2k']==pytest.approx(float(Fraction(7000,3771)))
    assert not result['complete_frame_u_inferred'] and r==before
    for key in ['frame_conditions','junction_conditions']:
        missing=deepcopy(r);missing.pop(key)
        with pytest.raises(ValueError):v.coupled_window(missing)


@pytest.mark.parametrize('builder',[double_input,coupled_input])
def test_window_system_enters_real_intake_compiler_without_default_solar_properties(builder):
    system=builder();r=with_window(request());r['source']=dict(method='ISO10077-window-system',calculation=system)
    with pytest.raises(ValueError,match='všechna g'):preparation.prepare(r)
    if builder==double_input:
        system['solar_optics']=dict(source_basis=BASIS,glass_solar_transmittance=.4,
            glazing_fraction=.5,glass_g_basis='already_angle_corrected')
        expected_g=.2
    else:
        system['solar_factor_definition']='normal_incidence'
        system.update(incidence_correction_factor=.9,incidence_correction_basis=BASIS)
        system['infills'][0].update(solar_factor=.4,solar_factor_basis=BASIS)
        expected_g=.4*.9*system['infills'][0]['projected_area_m2']/system['overall_projected_area_m2']
    doc=supplied(demo_document('SYNTHETIC complete window-system intake'))
    r['opening_ids']=[o.id for room in doc.rooms for o in room.openings]
    r['existing_input_entry']=penb.input_map(doc)['openings']
    prepared=preparation.prepare(r)
    assert prepared['construction']['effective_solar_transmittance']==pytest.approx(expected_g)
    updated=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[prepared['input_entry']]))
    compiled=compile_project(updated,penb_workflow.configuration(updated))
    windows=[s for z in compiled['actual'].zones for s in z.surfaces if s.kind=='window']
    assert windows and all(1/(s.resistance_m2k_w+.17)==pytest.approx(
        prepared['construction']['u_w_m2k']) for s in windows)
    cfg=penb_workflow.configuration(updated)
    assert all(s.window_solar_transmittance==pytest.approx(expected_g*cfg.fixed_shading_factor) for s in windows)


def test_double_window_optics_cannot_exceed_available_glazing():
    r=double_input();r['solar_optics']=dict(source_basis=BASIS,glass_solar_transmittance=.4,
        glazing_fraction=.99,glass_g_basis='already_angle_corrected')
    with pytest.raises(ValueError,match='průmět skla'):v.double_window(r)


def test_all_new_API_operators_use_exact_typed_payloads(tmp_path,monkeypatch):
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-variants')
    cases=[('opening_surface_films_iso10077',film_input()),('opening_air_space_iso10077',air_input()),
        ('opening_coupled_glazing_iso10077',pair_input()),('opening_double_window_iso10077',double_input()),
        ('opening_coupled_window_iso10077',coupled_input())]
    with TestClient(app,base_url='http://127.0.0.1') as client:
        inventory=client.get('/api/penb/extended-methods').json()['operations']
        for name,payload in cases:
            assert name in inventory
            response=client.post('/api/penb/extended-methods/calculate',json=dict(operation=name,payload=payload))
            assert response.status_code==200,response.text
            assert response.json()==v.OPERATORS[name][1](payload)
            assert client.post('/api/penb/extended-methods/calculate',json=dict(operation=name,
                payload={**payload,'executable':'not-accepted'})).status_code==422
