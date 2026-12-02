"""Split basement coefficients close the original monthly flux exactly."""
import math
import pytest
from backend import penb_ground_basement as b
from test_penb_ground import basement


def test_floor_and_walls_recombine_without_multiplying_the_whole_basement_u():
    c=basement(perimeter_bridge_w_mk=0,internal_amplitude_k=2)
    r=b.calculate(c);f=b.element(c,'floor');w=b.element(c,'wall')
    assert f['area_m2']*f['u_ground_w_m2k']+w['area_m2']*w['u_ground_w_m2k']==pytest.approx(r['steady_coefficient_w_k'])
    for m in range(12):
        assert f['monthly'][m]['heat_flow_w']+w['monthly'][m]['heat_flow_w']==pytest.approx(r['monthly'][m]['heat_flow_w'])
    for row,ri,physical in [(f,c.interior_surface_resistance_m2k_w,c.floor_resistance_m2k_w),(w,c.wall_interior_surface_resistance_m2k_w,c.wall_resistance_m2k_w)]:
        assert ri+physical+.5/c.ground_conductivity_w_mk+row['virtual_layer_resistance_m2k_w']==pytest.approx(1/row['u_ground_w_m2k'])


def test_hourly_basement_preserves_separate_floor_wall_resistances_and_balances():
    from backend.epb_building import Building,calculate
    from test_epb_building import analytic_case,BASIS
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    c=basement(perimeter_bridge_w_mk=0,thickness_internal_resistance_m2k_w=None,interior_surface_resistance_m2k_w=1/5.83,
        wall_interior_surface_resistance_m2k_w=1/7.63)
    z=raw['zones'][0];z['floor_area_m2']=100;z['ground']=c.model_dump(mode='json')
    surfaces=[]
    for id_,role,area,res,hci,boundary in [('floor','floor',100,4,.7,'ground'),('wall','wall',80,1,2.5,'ground'),('roof',None,100,4,5,'outdoors')]:
        surfaces.append(dict(id=id_,kind='opaque',ground_role=role,boundary=boundary,area_m2=area,resistance_m2k_w=res,
            capacity_j_m2k=110000,mass_class='D',solar_plane='dummy',solar_absorptance=0,window_solar_transmittance=0,
            sky_view=0,hci_w_m2k=hci,hri_w_m2k=5.13,hce_w_m2k=24.14 if boundary=='outdoors' else 0,hre_w_m2k=0))
    z['surfaces']=surfaces
    model=Building.model_validate(raw);r=calculate(model,include_hourly=False)
    assert r['grounds']['Z1']['operation']=='heated'
    assert r['annual_heating_need_kwh']>0 and r['maximum_whole_zone_balance_error_w']<1e-6
    bad=model.model_dump(mode='json');bad['zones'][0]['surfaces'][1]['area_m2']=79
    with pytest.raises(ValueError,match='Plochy'):Building.model_validate(bad)


@pytest.mark.parametrize('separate_films',[False,True])
def test_closed_cube_basement_compiles_actual_reference_and_envelope(monkeypatch,separate_films):
    """Independent buried-boundary fixture: 100 m² floor and 4 x 20 m² walls.

    Geometry is the normal closed-box compiler output; only the declared
    underground wall boundary is supplied by this fixture in place of a
    surveyed terrain recipe. No hourly thermal result is mocked.
    """
    import copy
    from lxml import etree
    from backend.models import Document,Room
    from backend import penb_exchange,penb_assessment_calc as calc
    from backend.penb_project_adapter import compile_project
    from penb_examples import candidate
    doc=Document(id='synthetic-buried-cube',name='SYNTHETIC buried 10 x 10 x 2 m cube',
        rooms=[Room(id='basement',name='Basement',height=2,polygon=[(0,0),(10,0),(10,10),(0,10)])])
    cfg=candidate(doc);cfg.include_sensitivity=False
    original=penb_exchange.geometry_exchange(doc)
    assert original['xml'] and original['audit']['enclosure']['closed']
    fixture=copy.deepcopy(original);root=etree.fromstring(fixture['xml'].encode())
    ns={'g':penb_exchange.NS}
    names={el.find('g:Name',ns).text:el for el in root.findall('g:Campus/g:Surface',ns)}
    for face in fixture['audit']['surfaces']:
        if face['construction']=='wall':
            face['boundary']='Ground'
            names[face['source_surface']].set('surfaceType','UndergroundWall')
            names[face['source_surface']].set('exposedToSun','false')
    fixture['xml']=etree.tostring(root,encoding='unicode')
    import hashlib
    fixture['audit']['xml_sha256']=hashlib.sha256(fixture['xml'].encode()).hexdigest()
    monkeypatch.setattr(penb_exchange,'geometry_exchange',lambda _doc:copy.deepcopy(fixture))
    g=basement(area_m2=100,exposed_perimeter_m=40,basement_depth_m=2,perimeter_bridge_w_mk=0,thickness_internal_resistance_m2k_w=None,
        interior_surface_resistance_m2k_w=1/5.83,wall_interior_surface_resistance_m2k_w=1/7.63,
        floor_resistance_m2k_w=2-1/5.83-.04,wall_resistance_m2k_w=1/.8-1/7.63-.04)
    if separate_films:
        g=basement(**{**g.model_dump(), 'thickness_internal_resistance_m2k_w':None,
            'interior_surface_resistance_m2k_w':.17,'wall_interior_surface_resistance_m2k_w':.13,
            'floor_u_exterior_surface_resistance_m2k_w':0,'wall_u_exterior_surface_resistance_m2k_w':0,
            'hourly_interior_surface_resistance_m2k_w':1/5.83,
            'hourly_wall_interior_surface_resistance_m2k_w':1/7.63,
            'floor_resistance_m2k_w':2-.17,'wall_resistance_m2k_w':1/.8-.13})
    cfg.ground_basements={'basement':g}
    compiled=compile_project(doc,cfg);actual=compiled['actual'];ref,_=calc.reference(compiled,cfg)
    ag=actual.zones[0].ground;rg=ref.zones[0].ground
    assert compiled['ground_model']['method']=='ISO-13370:2017-basement'
    assert ag.floor_resistance_m2k_w!=rg.floor_resistance_m2k_w
    assert ag.wall_resistance_m2k_w!=rg.wall_resistance_m2k_w
    assert rg.area_m2==ag.area_m2 and rg.exposed_perimeter_m==ag.exposed_perimeter_m
    if separate_films:
        for role in ['floor','wall']:
            assert b.interior_resistance(ag,role,hourly=True)!=b.interior_resistance(ag,role)
            assert b.interior_resistance(rg,role,hourly=True)==b.interior_resistance(ag,role,hourly=True)
            key='floor_resistance_m2k_w' if role=='floor' else 'wall_resistance_m2k_w'
            expected_reference_u=.7*cfg.reference_un20['floor' if role=='floor' else 'wall']
            assert 1/(getattr(rg,key)+b.interior_resistance(rg,role)+b.declared_exterior_resistance(rg,role))==pytest.approx(expected_reference_u)
    for model,ground in [(actual,ag),(ref,rg)]:
        envelope=calc.envelope_indicator(compiled,model)
        rows=[x for x in envelope['elements'] if x['boundary']=='Ground']
        assert sum(x['area_m2'] for x in rows)==pytest.approx(180)
        for row in rows:
            role='floor' if row['tilt_deg']==180 else 'wall'
            assert row['u_assessed_w_m2k']==pytest.approx(b.element(ground,role)['u_ground_w_m2k'])
    bad=cfg.model_copy(deep=True);bad.ground_basements['basement'].area_m2=99
    with pytest.raises(ValueError,match='Plochy'):compile_project(doc,bad)


def test_hourly_film_does_not_change_steady_basement_or_periodic_coefficients():
    c=basement(perimeter_bridge_w_mk=0)
    changed=basement(**{**c.model_dump(),
        'hourly_interior_surface_resistance_m2k_w':1/5.83,
        'hourly_wall_interior_surface_resistance_m2k_w':1/7.63})
    assert all(
        b.calculate(c)[k]==b.calculate(changed)[k] for k in [
            'steady_coefficient_w_k','internal_periodic_coefficient_w_k',
            'external_periodic_coefficient_w_k','monthly'])
    for role in ['floor','wall']:
        e=b.element(changed,role)
        layers=e['nodal_floor_resistance_m2k_w']+e['half_metre_ground_resistance_m2k_w']+e['virtual_layer_resistance_m2k_w']
        f1_rsi=b.interior_resistance(changed,role)
        hourly_rsi=b.interior_resistance(changed,role,hourly=True)
        assert f1_rsi+layers==pytest.approx(1/e['u_ground_w_m2k'])
        assert e['hourly_resistance_audit']['actual_series_resistance_m2k_w']==pytest.approx(hourly_rsi+layers)
        assert e['hourly_resistance_audit']['actual_series_minus_declared_resistance_m2k_w']==pytest.approx(hourly_rsi-f1_rsi)
        assert e['monthly']==b.element(c,role)['monthly']
