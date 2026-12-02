"""Independent whole-year EPB outputs, physical identities and input semantics."""
import gzip
import hashlib
import json
from pathlib import Path
import numpy as np
import pytest
from backend import penb_solar_iso as solar

DATA=Path(__file__).resolve().parents[1]/'validation/penb/solar-2019'

@pytest.mark.parametrize('index',[0,1])
def test_two_climates_all_hours_and_all_planes(index):
    manifest=json.loads((DATA/'source.json').read_text());f=manifest['cases'][index]
    assert hashlib.sha256((DATA/'demo.zip').read_bytes()).hexdigest()==manifest['sha256']
    values={}
    for key in ['input','expected']:
        data=(DATA/f[key+'_file']).read_bytes()
        assert hashlib.sha256(data).hexdigest()==f[key+'_sha256']
        values[key]=json.loads(gzip.decompress(data))
    result=solar.transpose(**values['input']);expected=values['expected']
    assert np.max(np.abs(np.array(expected['altitude_deg'])-result['geometry']['altitude_deg']))<f['tolerance_degrees']
    assert len(expected['planes'])==8 and len(expected['altitude_deg'])==8760
    for key,plane in expected['planes'].items():
        for component,targets in plane.items():
            assert len(targets)==8760
            assert np.max(np.abs(np.array(targets)-result['planes'][key][component]))<f['tolerance_w_m2']
    assert result['epsilon_coefficient']==1.104 and not result['full_czech_penb_validated']


def test_horizontal_identity_diffuse_split_and_epsilon_difference_are_explicit():
    f=json.loads((DATA/'source.json').read_text())['cases'][1]
    args=json.loads(gzip.decompress((DATA/f['input_file']).read_bytes()))
    original=solar.transpose(**args);args['epsilon_coefficient']=1.014;iso=solar.transpose(**args)
    altitude=np.radians(iso['geometry']['altitude_deg'])
    horizontal=np.array(args['diffuse_horizontal_w_m2'])+args['direct_normal_w_m2']*np.sin(altitude)
    high_sun=altitude>=np.radians(5)
    delta=np.abs(horizontal-iso['planes']['HOR']['total_w_m2'])
    assert np.max(delta[high_sun])<1e-10
    assert np.max(delta)>0
    assert iso['planes']['HOR']['maximum_horizontal_identity_deviation_w_m2']==pytest.approx(np.max(delta))
    differences=[]
    for key,p in iso['planes'].items():
        assert np.max(np.abs(np.array(p['diffuse_w_m2'])+p['direct_and_circumsolar_w_m2']-p['total_w_m2']))<1e-10
        differences.append(np.max(np.abs(np.array(p['total_w_m2'])-original['planes'][key]['total_w_m2'])))
    assert max(differences)>1 # Must not silently copy EPB's different coefficient.
    assert iso['international_equations_reviewed'] and not iso['can_issue']
    assert iso['source_review']['document']=='BS EN ISO 52010-1:2017'
    assert not iso['source_review']['complete_czech_choices_verified']


@pytest.mark.parametrize('change',[
    {'day_of_year':[float('nan')]},{'hour_ending':[1.5]},
    {'diffuse_horizontal_w_m2':[-1]}, {'direct_normal_w_m2':[float('inf')]},
    {'ground_reflectivity':1.1},{'epsilon_coefficient':1.4},
    {'latitude_deg':float('nan')}, {'planes':{'x':{'tilt_deg':181,'azimuth_deg':0}}}])
def test_invalid_inputs_are_rejected(change):
    args=dict(day_of_year=[1],hour_ending=[12],diffuse_horizontal_w_m2=[100],direct_normal_w_m2=[400],
        planes={'s':dict(tilt_deg=90,azimuth_deg=180)},latitude_deg=50,longitude_deg=15,utc_offset_hours=1)
    args.update(change)
    with pytest.raises(ValueError):solar.transpose(**args)


def test_api_schema_requires_explicit_solar_semantics_and_does_not_promote_issuance():
    from fastapi.testclient import TestClient
    from backend.app import app
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    assert 'epsilon_coefficient' in client.get('/api/penb/schema').json()['solar_perez_component']['required']
    data=dict(method='ISO-52010:2017-Perez-component',source_basis=dict(title='Synthetic solar component',edition='2017 diagnostic',sha256='a'*64,locator='Explicit one-hour input'),
        epsilon_coefficient=1.104,latitude_deg=50,longitude_deg=15,utc_offset_hours=1,
        day_of_year=[172],hour_ending=[13],diffuse_horizontal_w_m2=[100],direct_normal_w_m2=[400],
        ground_reflectivity=.2,planes={'s':dict(tilt_deg=90,azimuth_deg=180)})
    response=client.post('/api/penb/solar/perez',json=data);assert response.status_code==200,response.text
    assert len(response.json()['input_sha256'])==64 and not response.json()['can_issue']
    data.pop('epsilon_coefficient')
    assert client.post('/api/penb/solar/perez',json=data).status_code==422


def test_explicit_vendor_sky_coefficient_does_not_replace_normative_or_epb_settings():
    case=json.loads((DATA/'source.json').read_text())['cases'][1]
    args=json.loads(gzip.decompress((DATA/case['input_file']).read_bytes()))
    args['epsilon_coefficient']=1.041
    vendor=solar.transpose(**args)
    assert vendor['epsilon_coefficient']==1.041
    assert vendor['reference_mode']=='DEKSOFT-8.1.4-explicit-input-k1.041-not-normative-acceptance'
    assert not vendor['international_equations_reviewed'] and not vendor['can_issue']
    args['epsilon_coefficient']=1.014
    norm=solar.transpose(**args)
    assert norm['international_equations_reviewed']
    assert any(np.max(np.abs(np.array(p['total_w_m2'])-norm['planes'][key]['total_w_m2']))>1
               for key,p in vendor['planes'].items())


def test_mpo_production_bridge_preserves_beam_and_reports_low_sun_without_renormalization():
    from backend import penb_climate,penb_solar
    rows=penb_climate.hourly()
    planes={str(az):dict(azimuth_deg=az,tilt_deg=90) for az in range(0,360,45)}
    planes['H']=dict(azimuth_deg=0,tilt_deg=0)
    r=penb_solar.mpo_perez(rows,planes)
    assert len(r['planes'])==9 and all(len(x)==8760 for x in r['planes'].values())
    assert r['epsilon_coefficient']==1.014
    assert r['maximum_direct_projection_error_w_m2']<1e-10
    assert r['maximum_high_sun_horizontal_identity_error_w_m2']<1e-10
    assert r['low_sun_hours_with_positive_beam']>0
    review=r['horizontal_beam_conversion_review']
    assert review['verified_for_selected_MPO_source']
    assert not review['positive_beam_below_computed_horizon']
    assert not review['DNI_clipped'] and not review['horizontal_Perez_result_renormalized']
    assert not review['ground_reflectivity_choice_accepted'] and not review['whole_solar_chain_accepted']
    difference=np.sum(np.array(r['planes']['H'])-np.array([x['global_horizontal_w_m2'] for x in rows]))
    assert difference==pytest.approx(r['low_sun_horizontal_identity_difference_wh_m2'],abs=1e-9)
    assert abs(difference)>1 and not r['full_czech_penb_validated']
    rows[100]['beam_horizontal_w_m2']+=1
    with pytest.raises(ValueError,match='zdrojovou sadu'):penb_solar.mpo_perez(rows,planes)


def test_actual_building_uses_perez_without_treating_horizontal_br_as_dni():
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from backend import penb_climate
    from penb_examples import candidate
    doc=demo_document('solar-pipeline');cfg=candidate(doc)
    p=compile_project(doc,cfg)
    assert p['solar']['method']=='EN-ISO-52010-1-2017-sun-path-Perez'
    assert 'DNI = MPO horizontal BR / sin' in p['solar']['input_conversion']
    cfg.solar_transposition='noaa_isotropic_research'
    old=compile_project(doc,cfg)
    assert old['solar']['method']=='NOAA-six-samples-isotropic-research'
    za,zb=p['actual'].zones[0],old['actual'].zones[0]
    exterior=next(s for s in za.surfaces if s.boundary=='outdoors' and s.solar_plane!='HOR')
    assert any(abs(a.irradiation_w_m2[exterior.solar_plane]-b.irradiation_w_m2[exterior.solar_plane])>.1 for a,b in zip(za.hours,zb.hours))
