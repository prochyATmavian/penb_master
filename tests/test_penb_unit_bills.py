"""Document intervals and real legal/API branch; no energy solver or class."""
from copy import deepcopy
import pytest
from fastapi.testclient import TestClient
from backend import penb_unit_bills as bills,penb_legal_scope as legal,store
from backend.app import app
from backend.models import demo_document
from test_penb_legal_scope import request,basis


def bundle():
    return dict(method='CZ406-7a7-unit-owner-invoice-bundle-1',unit_id='unit1',
        unit_registration_basis=basis('registered-unit'),requesting_party_is_unit_owner=True,
        written_request_basis=basis('written-request'),written_request_delivered_on='2026-08-01',
        request_recipient='owners_association',certificate_not_delivered_as_of='2026-10-28',
        non_delivery_basis=basis('current-non-delivery'),three_year_window_start='2023-07-01',
        three_year_window_end_exclusive='2026-07-01',
        preceding_three_years_and_currency_basis=basis('current-last-three-billing-years'),
        supplies=[dict(carrier=k,supplied_to_unit=k=='electricity',source_basis=basis('supply-'+k)) for k in bills.CARRIERS],
        invoices=[dict(id='bill'+str(y),unit_id='unit1',carrier='electricity',source_basis=basis('invoice-'+str(y)),
            period_start=str(y)+'-07-01',period_end_exclusive=str(y+1)+'-07-01') for y in (2023,2024,2025)])


def task():
    c=request();c.update(boundary_kind='self_contained_part',unit_invoice_substitution=bundle(),
        energy_reference_area_m2=None,geometry_basis=None)
    return c


def test_noncalendar_three_year_window_is_covered_without_energy_class():
    b=bundle();before=deepcopy(b);r=bills.prepare(b)
    assert r['documentary_bundle_complete'] and r['missing_inputs']==[]
    assert r['invoice_bundle_is_not_PENB'] and r['energy_class'] is None
    assert not r['energy_calculation_performed'] and not r['can_issue']
    assert not r['case_specific_legal_determination'] and b==before


def test_interval_hole_is_reported_exactly_not_filled_with_zero_consumption():
    b=bundle();b['invoices'][1]['period_start']='2024-08-15'
    r=bills.prepare(b);assert not r['documentary_bundle_complete']
    electricity=next(x for x in r['coverage'] if x['carrier']=='electricity')
    assert electricity['uncovered_intervals']==[dict(start='2024-07-01',end_exclusive='2024-08-15')]
    assert r['missing_inputs'][0]['field']=='invoices.electricity'


def test_partial_and_overlapping_invoices_use_union_not_count_of_bills():
    b=bundle();extra=deepcopy(b['invoices'][0]);extra.update(id='overlapping-correction',period_start='2023-08-01')
    b['invoices'].append(extra);assert bills.prepare(b)['documentary_bundle_complete']
    b['invoices']=b['invoices'][:1]
    assert not bills.prepare(b)['documentary_bundle_complete']


@pytest.mark.parametrize('mutation',[
    lambda b:b['invoices'][0].update(unit_id='whole-building'),
    lambda b:b['invoices'][0].update(carrier='gas'),
    lambda b:b.update(requesting_party_is_unit_owner=False),
    lambda b:b.update(written_request_delivered_on='2026-12-01'),
    lambda b:b.update(three_year_window_end_exclusive='2026-08-01'),
    lambda b:b['supplies'][2].update(carrier='gas'),
    lambda b:b['invoices'].append(deepcopy(b['invoices'][0]))])
def test_contradictory_source_scope_is_rejected(mutation):
    b=bundle();mutation(b)
    with pytest.raises(ValueError):bills.prepare(b)


def test_unit_transaction_does_not_require_independent_heat_supply_or_geometry_to_prepare_bills():
    c=task();r=legal.evaluate(c)
    assert r['ready_for_documentary_bundle'] and not r['ready_for_assessment']
    assert r['workflow_disposition']=='prepare_unit_invoice_bundle'
    assert r['requirement_route'] is None and r['classification_reference'] is None
    assert r['whole_building_obligations_not_decided'] and not r['can_issue']
    assert 'advertising_classification' not in r['required_outputs']


@pytest.mark.parametrize('field,value',[
    ('purpose','new_building'),('boundary_kind','whole_building'),('building_state','proposed'),('assessment_date','2026-11-01')])
def test_no_whole_building_or_stale_non_delivery_waiver(field,value):
    c=task();c[field]=value
    r=legal.evaluate(c);assert not r['ready_for_documentary_bundle'] and r['blockers']


def test_real_preview_selects_documentary_route_before_geometry_and_cannot_start_an_energy_job(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=store.save(demo_document('SYNTHETIC unit documentary preparation'))
    c=task();c['building_id']=doc.id
    from backend import epb_building,penb_workflow,penb_project_adapter
    def forbidden(*a,**kw):pytest.fail('Invoice preparation cannot execute intake compilation or an energy solver.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_workflow,'report',forbidden)
    monkeypatch.setattr(penb_project_adapter,'compile_project',forbidden)
    before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json=dict(revision=doc.revision,legal_scope=c))
        assert response.status_code==200,response.text
        r=response.json();assert r['ready_for_documentary_bundle'] and not r['ready_to_calculate']
        assert r['documentary_bundle']['energy_class'] is None and r['assessment_preview'] is None
    assert store.get(doc.id).model_dump_json()==before and not store.jobs(doc.id)
