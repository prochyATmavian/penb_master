"""Fresh bounded G source/reporting replay over original synthetic operands."""
from copy import deepcopy
import pytest
from backend import penb_dhw_reporting_admission as admission,penb_document_contract as contract,store


def review(native,**overrides):
    args=dict(configuration=native['configuration'],actual_case=native['actual_case'],
        original_services=native['original_services'],document_operands=native['document_operands'],
        formal={'G':deepcopy(native['formal_G'])})
    args.update(overrides)
    return admission.document_reporting_review(**args)


def test_true_original_ports_and_six_formal_G_values_admit_only_thermal_reporting(native_TV):
    r=review(native_TV)
    assert r['normative_DHW_eta_verified']and not r['reporting_pending']
    assert len(r['formal_G_comparison']['checked_values'])==6
    assert r['distinct_indicators']['thermal_G']['generation_factor']==.95
    assert r['distinct_indicators']['thermal_G']['distribution_storage_efficiency']==pytest.approx(.9028077753779699,abs=2e-12)
    assert r['distinct_indicators']['auxiliary_electricity_kwh']==pytest.approx(19.71,abs=2e-12)
    assert r['separate_Equation33_indicator']['efficiency']==pytest.approx(.8345505175221983,abs=2e-12)
    assert r['separate_Equation33_not_formal_G_columns']is True
    assert not r['whole_DHW_or_PENB_admitted']and not r['can_issue']


def test_heating_only_solar_preserves_the_shared_gas_DHW_reporting_boundary(native_TV):
    from backend import penb_solar_thermal_main, penb_solar_thermal_services
    from test_penb_solar_thermal_hourly import spec

    cfg = native_TV['configuration']
    selected = spec(serve_dhw=False)
    actual = dict(native_TV['actual_case'])
    actual['systems'] = penb_solar_thermal_services.calculate(
        actual['thermal'], native_TV['original_services'], cfg,
        solar_context=penb_solar_thermal_main.context(cfg, selected))
    approved = review(native_TV, actual_case=actual, solar_system=selected)
    assert approved['normative_DHW_eta_verified'], approved.get('indicator_port_failure')
    baseline = review(native_TV)
    assert approved['formal_G_comparison']['checked_values'] == baseline['formal_G_comparison']['checked_values']
    assert approved['separate_Equation33_indicator'] == baseline['separate_Equation33_indicator']
    assert not approved['whole_DHW_or_PENB_admitted']
    assert review(native_TV, actual_case=actual)['reporting_pending']
    selected.collector.area_m2 += 1
    assert review(native_TV, actual_case=actual, solar_system=selected)['reporting_pending']


@pytest.mark.parametrize('missing',['actual_case','original_services','document_operands','formal'])
def test_legacy_missing_operand_is_pending_without_numeric_defaults(native_TV,missing):
    r=review(native_TV,**{missing:None})
    assert r['reporting_pending']and not r['normative_DHW_eta_verified']


@pytest.mark.parametrize('field',['generation_factor','distribution_storage_efficiency','generator_input_kwh','useful_need_kwh'])
def test_Equation33_or_other_fitted_number_cannot_replace_current_G(native_TV,field):
    formal={'G':deepcopy(native_TV['formal_G'])}
    row=next(x for x in formal['G']['services']if x['service']=='dhw')
    row[field]=.8345505175221983;row['normative_DHW_eta_verified']=True
    r=review(native_TV,formal=formal)
    assert r['reporting_pending']and not r['normative_DHW_eta_verified']


@pytest.mark.parametrize('which',['recoverable_heat','CHP','wrong_gross_aux','metadata','invalid_enabled'])
def test_unsupported_scope_or_changed_body_never_uses_cached_G(native_TV,which):
    cfg=deepcopy(native_TV['configuration']);case=native_TV['actual_case']
    if which=='recoverable_heat':cfg.hot_water.recoverable_loss_fraction=.01
    elif which=='CHP':case=dict(case,systems=dict(case['systems'],CHP_annual_physical={}))
    elif which=='wrong_gross_aux':
        case=deepcopy(case);case['systems']['auxiliary_by_end_use_kwh']['dhw']/=2
    elif which=='metadata':cfg.document_data.municipality+=' changed'
    else:cfg=cfg.model_dump(mode='json');cfg['hot_water']['enabled']=1
    r=review(native_TV,configuration=cfg,actual_case=case)
    assert r['reporting_pending']and not r['normative_DHW_eta_verified']


def test_No_DHW_remains_not_applicable(native_TV):
    cfg=native_TV['configuration'].model_dump(mode='json');cfg['hot_water']['enabled']=False
    r=admission.document_reporting_review(cfg)
    assert r['status']=='not_applicable'and not r['reporting_pending']


def test_actual_document_contract_removes_only_TV_gap_not_other_missing_content(native_TV,TV_source,tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    cfg=native_TV['configuration']
    missing=dict(TV_source);missing.pop('original_services_for_reporting')
    missing['DHW_document_reporting_review']={'normative_DHW_eta_verified':True,'reporting_pending':False}
    pending=contract.evaluate(missing,cfg)
    current=contract.evaluate(TV_source,cfg)
    review=current['DHW_document_reporting_review']
    assert review['normative_DHW_eta_verified']and not review['reporting_pending']
    assert pending['DHW_document_reporting_review']['reporting_pending']
    expected=[r for r in pending['missing_fields']if r['path']!='normative_reporting_DHW_eta_unverified']
    assert current['missing_fields']==expected
    assert current['fields_complete']is False
    assert current['calculation_methods_accepted']is False
    assert current['presentation']['formal']['G']['normative_reporting_DHW_eta_unverified']is False
