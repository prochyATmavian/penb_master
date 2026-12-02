import copy
import gzip
import json
from pathlib import Path
import pytest
from backend.penb_input_equivalence import compare

DATA=Path(__file__).resolve().parents[1]/'validation/penb/iso52016-current-2026-10-19'
def example():return json.loads(gzip.decompress((DATA/'600-input.json.gz').read_bytes()))

def test_aliases_metadata_and_unused_weather_are_not_physical_differences():
    a=example();b=copy.deepcopy(a);aliases={}
    for s in b['surfaces']:aliases[s['id']]=s['id']+' alias';s['id']+=' alias'
    b['source_basis']['title']='Independent transcription';b['name']='Other name'
    for h in b['hours']:h['irradiation_w_m2']['UNUSED']=123
    r=compare(a,b,surface_aliases=aliases)
    assert r['identical_physical_inputs'] and r['hours_compared']==9504
    assert not r['expected_outputs_used'] and not r['can_issue']

def test_schedule_drift_is_not_hidden_by_annual_average():
    a=example();b=copy.deepcopy(a)
    b['hours'][744]['heating_setpoint_c']=19;b['hours'][745]['heating_setpoint_c']=21
    r=compare(a,b)
    assert not r['identical_physical_inputs']
    assert r['hourly_input_differences'][0]['different_hours']==2
    assert r['hourly_input_differences'][0]['maximum_absolute_difference']==1

def test_floor_network_and_capacity_are_operands_even_if_total_u_matches():
    a=example();b=copy.deepcopy(a)
    b['surfaces'][0]['nodal_conductance']=None
    b['surfaces'][0]['capacity_j_m2k']=19500
    r=compare(a,b)
    assert not r['identical_physical_inputs']
    assert {d['path'] for d in r['scalar_and_surface_differences']}=={
        'surfaces/floor/nodal_conductances_w_m2k','surfaces/floor/capacity_j_m2k'}

def test_partial_or_ambiguous_surface_matching_fails():
    a=example()
    with pytest.raises(ValueError,match='úplné'):compare(a,a,surface_aliases={'floor':'floor'})

def test_missing_same_operand_in_both_cases_is_not_input_agreement():
    a=example();del a['air_furniture_capacity_j_m2k']
    with pytest.raises(ValueError):compare(a,a)

def test_air_and_operative_control_are_not_identical_inputs():
    from test_epb_building import BASIS
    a=example();b=copy.deepcopy(a)
    b['temperature_control']=dict(kind='operative',source_basis=BASIS)
    assert compare(a,b)['identical_physical_inputs']
    b['temperature_control']['kind']='air'
    report=compare(a,b)
    assert not report['identical_physical_inputs']
    assert report['scalar_and_surface_differences']==[
        dict(path='temperature_control/kind',reference='operative',candidate='air')]
