"""The actual systems/API consumes explicit source-backed PV, without storage promotion."""
import copy
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_pv15316 as pv,penb_systems as systems
from backend.app import app
from backend.penb_assessment_models import Photovoltaic
from test_penb_assessment import service_fixture

BASIS=dict(title='Authored synthetic PV integration source',edition='2026-10-27',sha256='a'*64,locator='Synthetic 5kWp STC, free rear, absent shading')

def selected_pv():
    return Photovoltaic(capacity_kwp=5,inverter_kw=1,performance_ratio=.82,
        normative_production=dict(method='EN15316-4-3:2019-method6',source_basis=BASIS,
            peak_power=dict(peak_power_kw=5.,source_basis=BASIS),
            performance=dict(method='hourly_free_rear',mounting='free_rear',source_basis=BASIS),
            shading='documented_absent'))


def test_dispatch_consumes_irradiance_once_prioritises_EPB_and_never_clips_twice():
    r=systems.photovoltaic_dispatch([1.,0.,4.],[3.,1.,0.],[0.,0.,0.],[400.,1200.,0.],selected_pv())
    rows=r['hourly']
    assert [h['pv_kwh'] for h in rows]==[2.,6.,0.]
    assert [h['onsite_regulated_kwh'] for h in rows]==[1.,0.,0.]
    assert [h['grid_regulated_kwh'] for h in rows]==[0.,0.,4.]
    assert [h['export_kwh'] for h in rows]==[0.,5.,0.]
    assert [h['grid_all_kwh'] for h in rows]==[2.,0.,4.]
    a=r['photovoltaic_production_audit']
    assert a['resolved_performance_factor']==1.
    assert not a['legacy_performance_ratio_used'] and not a['legacy_inverter_clipping_used']
    assert not a['can_issue'] and r['maximum_balance_error_kwh']<1e-12


@pytest.mark.parametrize('field,value',[('battery_kwh',1.),('immersion_kw',1.),('export_credit',True),('capacity_kwp',6.)])
def test_mutation_after_validation_cannot_enable_unsupported_physics(field,value):
    c=selected_pv();setattr(c,field,value)
    with pytest.raises(ValueError):systems.photovoltaic_dispatch([1.],[0.],[0.],[500.],c)


@pytest.mark.parametrize('bad',[[True],['500'],[-1.],[float('nan')]])
def test_bound_production_rejects_invalid_weather_without_coercion(bad):
    with pytest.raises(ValueError):systems.photovoltaic_dispatch([1.],[0.],[0.],bad,selected_pv())


def test_actual_primary_weighting_and_reference_absence_are_independent():
    cfg,s,t=service_fixture();cfg.pv=selected_pv()
    s['pv_irradiation_w_m2']=[100.]*8760
    s['other_electricity_kwh']=[1.]*8760
    actual=systems.calculate(t,s,cfg)
    # 1kWh heat with COP4: .25kWh electricity +.75kWh environmental heat;
    # PV .5kWh supplies all EPB electricity before non-EPB appliances.
    assert actual['carriers']['electricity']==pytest.approx(0,abs=1e-10)
    assert actual['carriers']['onsite_solar']==pytest.approx(2190,abs=1e-8)
    assert actual['carriers']['ambient']==pytest.approx(6570,abs=1e-8)
    assert actual['annual_nonrenewable_primary_kwh']==pytest.approx(0,abs=1e-8)
    assert actual['annual_delivered_kwh']==pytest.approx(8760,abs=1e-8)
    audit=actual['iso52000_accounting_audit']
    assert audit['weighted_result_used_in_primary_indicator']
    assert audit['EPB_priority_allocation'] and not audit['export_benefit_applied']
    assert actual['storage']['totals']['pv_kwh']==pytest.approx(4380,abs=1e-8)
    reference=systems.calculate(t,s,cfg,reference=True,reference_purpose='classification')
    assert reference['storage']['totals']['pv_kwh']==0
    assert 'photovoltaic_production_audit' not in reference['storage']
    assert reference['iso52000_accounting_audit']['status']=='selected_no_export_carrier_weighting'
    assert cfg.pv.normative_production is not None and cfg.pv.capacity_kwp==5


def test_production_endpoint_and_existing_MCP_schema_expose_actual_branch():
    c=selected_pv();spec=c.normative_production
    request=pv.PVProduction(method='hourly',source_basis=spec.source_basis,peak_power=spec.peak_power,
        performance=spec.performance,azimuth_deg=180.,tilt_deg=35.,shading=spec.shading,irradiation_kwh_m2=[0.,.4,1.2])
    client=TestClient(app,base_url='http://127.0.0.1')
    response=client.post('/api/penb/photovoltaic/production',json=request.model_dump(mode='json'))
    assert response.status_code==200
    assert response.json()['series']['production_kwh']==[0.,2.,6.]
    assert not response.json()['can_issue']
    bad=request.model_dump(mode='json');bad['irradiation_kwh_m2']=[True]
    assert client.post('/api/penb/photovoltaic/production',json=bad).status_code==422
    assert client.get('/api/penb/schema').json()['photovoltaic_production']['building_configuration_field']=='pv.normative_production'
    assert client.get('/api/penb/assessment-schema').json()['photovoltaic_production']['production_only']


def test_full_PV_coverage_of_nonbinary_end_uses_keeps_all_carriers_nonnegative():
    cfg,s,t=service_fixture();cfg.pv=selected_pv()
    s['pv_irradiation_w_m2']=[1000.]*8760
    s['zones']['z']['lighting_kwh']=np.linspace(.00003,1.23456,8760).tolist()
    for i,hour in enumerate(t['hourly']):hour['zones']['z']['power_w']=123.4567+i*.000001
    r=systems.calculate(t,s,cfg)
    assert r['carriers']['electricity']==0
    assert all(v>=0 for row in r['carrier_end_uses_kwh'].values() for v in row.values())
    assert r['annual_nonrenewable_primary_kwh']==0


def test_shared_gas_proof_verifies_gross_auxiliaries_before_PV_without_accepting_PV():
    from test_penb_closure_systems import shared_case
    from test_penb_shared_constant_gas_proof import evidence_for
    from backend import penb_shared_constant_gas_proof as proof
    cfg,s,t=shared_case();cfg.pv=selected_pv();s['pv_irradiation_w_m2']=[1000.]*8760
    output=systems.calculate(t['actual'],s,cfg)
    r=proof.verify(cfg,t['actual'],s,output,evidence_for(cfg))
    assert r['status']=='verified_component_for_declared_scope'
    assert 'PV/storage needs separate proof' in r['unsupported_used_components']
    assert not r['complete_building_methods_accepted'] and not r['can_issue']
    assert output['carrier_end_uses_kwh']['electricity']['heating']==0
    assert output['carrier_end_uses_kwh']['onsite_solar']['heating']==pytest.approx(r['annual_kwh']['auxiliary_heating'])
    tampered=copy.deepcopy(output);tampered['carrier_end_uses_kwh']['onsite_solar']['heating']+=1
    with pytest.raises(ValueError):proof.verify(cfg,t['actual'],s,tampered,evidence_for(cfg))


def test_old_configuration_has_no_new_default_method_or_serialized_null():
    old=Photovoltaic(capacity_kwp=5,inverter_kw=1,performance_ratio=.82)
    assert 'normative_production' not in old.model_dump(mode='json')
    r=systems.photovoltaic_dispatch([1.],[0.],[0.],[1200.],old)
    assert r['totals']['pv_kwh']==1.
    assert 'photovoltaic_production_audit' not in r
