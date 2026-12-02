"""Current B.7/B.12 explicit selection, without an n50/20 approximation."""
import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend import penb_pressure_airflow as p
from test_epb_building import BASIS


def raw(**changes):
    r=dict(source_basis=BASIS,n50_air_changes_h=.6,air_volume_m3=234,zone_height_m=2.5,zone_base_height_m=0,
        outdoor_facade_area_m2=180,outdoor_roof_area_m2=60,roof_tilt_deg=30,
        shielding='shielded',cross_ventilation=True,terrain='urban',informative_default_selection_basis=BASIS,
        meteorological_roughness_and_topography_one_confirmed=True,site_topography_one_confirmed=True,
        geometry_is_external_air_boundary_confirmed=True,balanced_background_flows_only_confirmed=True)
    r.update(changes);return r


def test_default_partition_preserves_total_measured_coefficient_and_wind_basis():
    result=p.default_paths(p.DefaultPaths.model_validate(raw()))
    c=p.ThermalEnvelope.model_validate(result['thermal_envelope']);paths=c.envelope.paths
    assert [x.fraction for x in paths]==[.1875]*4+[.25]
    assert [x.height_m for x in paths]==[.625,1.875,.625,1.875,2.5]
    assert [x.wind_pressure_coefficient for x in paths]==[.05,.05,-.3,-.3,-.4]
    assert c.envelope.exponent==.667
    assert c.wind_speed_multiplier==.8
    assert not result['national_choice_accepted']
    r=p.calculate(p.Request(envelope=c.envelope,hours=[p.Hour(outdoor_c=20,indoor_c=20,site_wind_m_s=0,
        other_supply_reference_m3_h=140.4,other_extract_reference_m3_h=0)]))
    # n50×V=140.4 m³/h: exactly this exhaust requires uniform+50Pa.
    assert r['hourly'][0]['reference_pressure_pa']==pytest.approx(50,abs=1e-8)
    assert r['hourly'][0]['exfiltration_m3_h']==pytest.approx(140.4)


def test_roof_and_height_boundaries_do_not_silently_choose_missing_table_cells():
    r=p.default_paths(p.DefaultPaths.model_validate(raw(outdoor_roof_area_m2=0)))
    assert len(r['thermal_envelope']['envelope']['paths'])==4
    assert all(x['fraction']==.25 for x in r['thermal_envelope']['envelope']['paths'])
    with pytest.raises(ValueError,match='vysoké'):p.default_paths(p.DefaultPaths.model_validate(raw(zone_base_height_m=50)))
    r=p.default_paths(p.DefaultPaths.model_validate(raw(zone_base_height_m=15)))
    assert r['thermal_envelope']['envelope']['paths'][0]['wind_pressure_coefficient']==.25
    split=p.default_paths(p.DefaultPaths.model_validate(raw(zone_base_height_m=14)))
    assert [x['wind_pressure_coefficient'] for x in split['thermal_envelope']['envelope']['paths']][:2]==[.05,.25]
    r=p.default_paths(p.DefaultPaths.model_validate(raw(cross_ventilation=False)))
    assert [x['wind_pressure_coefficient'] for x in r['thermal_envelope']['envelope']['paths']]==[.05,.05,-.05,-.05,0]


def test_api_retains_explicit_inputs_and_no_implicit_attic_roof_conversion():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    r=client.post('/api/penb/ventilation/pressure/default-paths',json=raw())
    assert r.status_code==200
    assert r.json()['selection_input']['outdoor_roof_area_m2']==60
    assert not r.json()['can_issue']
    bad=raw();bad.pop('geometry_is_external_air_boundary_confirmed')
    assert client.post('/api/penb/ventilation/pressure/default-paths',json=bad).status_code==422
