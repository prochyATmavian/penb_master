"""Document ports preserve source vectors and reject self-hashed fabrications."""
from copy import deepcopy
import pytest
from backend import penb_pipeline_document_inputs as port
from test_penb_assessment import service_fixture
from test_epb_building import analytic_case


def source():
    cfg,services,_=service_fixture();case=analytic_case();case.zones=case.zones[:1];case.partitions=[]
    cfg.zones={'Z1':next(iter(cfg.zones.values()))}
    services['zones']={'Z1':services['zones'].pop('z')}
    services['zones']['Z1']['dhw_l']=[float(i%3) for i in range(8760)]
    return cfg,dict(actual=case,services=services)


def test_actual_water_lighting_and_flow_are_preserved_without_energy_inversion():
    cfg,c=source();original=deepcopy(c['services']);p=port.build(c,cfg)
    assert p['zones']['Z1']['dhw_l']==original['zones']['Z1']['dhw_l']
    assert sum(p['zones']['Z1']['dhw_l'])==8760.
    assert p['services_input_sha256']==port.digest(original)
    assert port.verify(c,cfg,p)['verified']
    assert c['services']==original


@pytest.mark.parametrize('drift',['water','light','air','clock','config','zone','original_snapshot'])
def test_changed_operand_cannot_be_accepted_with_its_own_new_hash(drift):
    cfg,c=source();p=port.build(c,cfg)
    if drift in {'water','light','air'}:p['zones']['Z1'][{'water':'dhw_l','light':'lighting_kwh','air':'mechanical_flow_m3_h'}[drift]][0]+=1
    elif drift=='clock':p['zones']['Z1']['dhw_l'].pop()
    elif drift=='config':cfg.hot_water.hot_c+=1
    elif drift=='zone':cfg.zones={'foreign':cfg.zones['Z1']}
    else:c['pipeline_document_original_services']['zones']['Z1']['dhw_l'][0]+=1
    p['payload_sha256']=port.digest(p['zones'])
    assert not port.verify(c,cfg,p)['verified']


def test_only_known_postsolve_gain_reporting_can_change_without_source_drift():
    cfg,c=source();p=port.build(c,cfg)
    c['services']['zones']['Z1']['hourly_gain_sources_w']={'known_reporting_source':[0.]*8760}
    c['services']['zones']['Z1']['gain_sources_stage']='actually_applied_coupled_actual_input'
    assert port.verify(c,cfg,p)['verified']
    c['services']['zones']['Z1']['dhw_l'][0]+=1
    assert not port.verify(c,cfg,p)['verified']
