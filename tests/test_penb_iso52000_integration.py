"""The selected ISO weighting is consumed by the real systems/API path."""
import copy
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_iso52000 as iso,penb_systems as systems
from backend.app import app
from backend.penb_assessment_models import Generator
from test_penb_assessment import service_fixture


def electricity_body():
    return dict(method='ISO52000-1:2017-hourly-pv-wind-no-storage',
        source_basis=dict(title='Authored component input',edition='2026-10-27',sha256='a'*64,locator='Figure7 input flow quantities, independently chosen test weights'),
        weighting='nonrenewable_primary',epb_load_kwh=[70.],non_epb_load_kwh=[30.],production_kwh=[198.],
        grid_delivered_factor=2.,production_factor=.2,export_grid_factor=2.,export_non_epb_factor=1.5,k_exp=.5)


def test_actual_system_primary_indicator_consumes_new_weighted_matrix_once(monkeypatch):
    cfg,s,t=service_fixture()
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=1,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=100)
    seen=[];real=iso.weighted_ledger
    def witness(delivered,factors,**kwargs):
        result=real(delivered,factors,**kwargs);seen.append(result)
        return result
    monkeypatch.setattr(iso,'weighted_ledger',witness)
    r=systems.calculate(t,s,cfg)
    assert len(seen)==1
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(8760+876*2.1)
    assert r['annual_nonrenewable_primary_kwh']==seen[0]['annual']['weighted_net_kwh']
    audit=r['iso52000_accounting_audit']
    assert audit['weighted_result_used_in_primary_indicator']
    assert audit['status']=='selected_no_export_carrier_weighting'
    assert audit['fuel_energy_basis']=='net_calorific_value_after_generator_conversion'
    assert not audit['whole_PENB_or_system_method_accepted']
    assert r['auxiliary_by_end_use_kwh']['heating']==pytest.approx(876)
    assert r['end_uses']['auxiliary']==0


def test_legacy_PV_is_not_promoted_by_the_new_source_or_weighting_component():
    cfg,s,t=service_fixture();cfg.pv.capacity_kwp=1
    s['pv_irradiation_w_m2']=[0.]*8760
    r=systems.calculate(t,s,cfg)
    a=r['iso52000_accounting_audit']
    assert a['status']=='working_PV_storage_or_export_proxy_not_ISO_verified'
    assert not a['weighted_result_used_in_primary_indicator']
    assert not a['whole_PENB_or_system_method_accepted']


def test_http_electricity_component_and_schema_expose_actual_term_and_step_semantics():
    client=TestClient(app,base_url='http://127.0.0.1')
    r=client.post('/api/penb/accounting/electricity',json=electricity_body())
    assert r.status_code==200
    result=r.json()
    assert result['annual']['assessment_export_kwh']==128
    assert result['annual']['grid_export_kwh']==98
    assert result['annual']['weighted_exported_kwh']==pytest.approx(133.3)
    assert not result['can_issue'] and not result['legal_export_eligibility_verified']
    schema=client.get('/api/penb/schema').json()
    assert schema['iso52000_electricity_accounting']['title']=='ElectricityBalance'
    assert schema['solar_quantity_semantics']['hourly_unit']=='W/m²'
    assert schema['solar_quantity_semantics']['monthly_unit']=='kWh/m² over month'
    assert schema['iso52000_source_review']['corrigendum']['equations_changed'] is False
    bad=electricity_body();bad['production_kwh']=[True]
    assert client.post('/api/penb/accounting/electricity',json=bad).status_code==422


def test_physical_total_overflow_is_rejected_even_with_zero_nren_weight():
    body=electricity_body();body.update(production_kwh=[1e308,1e308],epb_load_kwh=[0.,0.],non_epb_load_kwh=[0.,0.],
        production_factor=0.,export_grid_factor=0.,export_non_epb_factor=0.)
    with pytest.raises((ValueError,ArithmeticError)):
        iso.calculate_electricity(iso.ElectricityBalance.model_validate(body))
