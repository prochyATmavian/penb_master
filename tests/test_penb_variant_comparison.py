"""Detailed variant books: independent cost oracle and correct H case roles."""
from copy import deepcopy
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from backend import penb_variant_comparison as variants
from test_penb_alternative_cashflow import books,economics,basis,ref,decimal_cost


def request(family='renewables'):
    a,b=books()
    def case(id,role,book,primary):
        return dict(id=id,role=role,source_basis=basis(),configuration_sha256='b'*64,
            physical_input_sha256='c'*64,nonrenewable_primary_kwh=primary,physical_book=book)
    raw=dict(id='detailed-case',purpose='PENB_H',family=family,technical_basis=basis(),
        before=case('before','post_steps_1_3',a,20000.),
        after=case('after','alternative',b,15000.),economics=economics())
    if family=='district_heat':
        replacement=deepcopy(a)
        for port in replacement['ports']:port['hourly_kwh']=[v*.7 for v in port['hourly_kwh']]
        raw['replacement']=case('replacement','replacement',replacement,1.)
        raw['economics']['district_comparison_design_ref']=ref()
    return raw


@pytest.mark.parametrize('family',['renewables','cogeneration','district_heat','heat_pump'])
def test_each_family_uses_its_physical_costs_and_separate_primary(family):
    raw=request(family);original=deepcopy(raw);result=variants.calculate(raw)
    before=raw.get('replacement',raw['before'])['physical_book']
    ai,ae=decimal_cost(before,raw['economics'])
    bi,be=decimal_cost(raw['after']['physical_book'],raw['economics'])
    saving=ai-bi+be-ae-Decimal('75')
    assert result['cashflow']['annual_saving_czk']==pytest.approx(float(saving),abs=1e-8)
    expected=float(saving)*(-1 if family=='district_heat'else 1)
    assert result['alternative_input']['economics']['annual_saving_czk']==pytest.approx(expected)
    assert result['derived_assessment']['ecological'] is True
    assert result['alternative_input']['before_nonrenewable_primary_kwh']==20000.
    assert result['cashflow']['hours']==8760
    assert not result['case_energy_recalculated'] and not result['energy_methods_accepted']
    assert not result['can_issue'] and not result['case_sources_authenticated']
    assert raw==original


@pytest.mark.parametrize('change',[
    lambda r:r['before'].update(role='original'),
    lambda r:r['after'].update(role='post_steps_1_3'),
    lambda r:r['after'].update(id='before'),
    lambda r:r['after']['physical_book'].update(ownership_id='different building'),
    lambda r:r['after']['physical_book']['ports'].pop(),
    lambda r:r.update(can_issue=True),
])
def test_missing_roles_ports_ownership_or_client_approval_are_rejected(change):
    r=request();change(r)
    with pytest.raises(ValueError):variants.calculate(r)


def test_district_cannot_reuse_actual_baseline_for_replacement_cost():
    raw=request('district_heat');raw.pop('replacement')
    with pytest.raises(ValueError,match='SZTE'):variants.calculate(raw)


def test_public_endpoint_is_local_pure_and_discloses_source_limits(monkeypatch):
    from backend.app import app
    from backend import store,epb_building
    def forbidden(*a,**kw):pytest.fail('A detailed comparison must not mutate DB or rerun a room year')
    monkeypatch.setattr(store,'connect',forbidden);monkeypatch.setattr(epb_building,'calculate',forbidden)
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    schema=client.get('/api/penb/variants/schema')
    assert schema.status_code==200 and schema.json()['source_case_method_review_separate']
    raw=request();raw['purpose']='variant_comparison';raw['before']['role']='original'
    result=client.post('/api/penb/variants/compare',json=raw)
    assert result.status_code==200,result.text
    assert result.json()['complete_H_requires_all_four_families']
    assert not result.json()['whole_PENB_accepted']
