"""Compiler/source transfer and scoped document data, without norm acceptance."""
from copy import deepcopy
import math
import pytest

from backend.models import demo_document
from backend import penb_gain_attribution as gains
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


@pytest.fixture(scope='module')
def compiled():
    doc=demo_document('gain-source-transfer')
    cfg=candidate(doc)
    return compile_project(doc,cfg)


def test_compiler_preserves_separate_source_heat_and_exact_base_profile(compiled):
    for zone in compiled['actual'].zones:
        meta=compiled['services']['zones'][zone.id]
        source=meta['hourly_gain_sources_w']
        assert set(source)==set(gains.SOURCE_KEYS)
        assert all(len(v)==8760 for v in source.values())
        assert any(v>0 for v in source['people'])
        assert any(v>0 for v in source['equipment'])
        assert any(v>0 for v in source['lighting'])
        assert source['applied_system_recoveries']==[0.]*8760
        for n,h in enumerate(zone.hours):
            i=(n-744)%8760
            assert math.fsum(source[k][i] for k in gains.SOURCE_KEYS)==pytest.approx(h.internal_gains_w,abs=1e-10)
            assert source['lighting'][i]==pytest.approx(meta['lighting_kwh'][i]*meta['lighting_heat_fraction']*1000,abs=1e-10)


def test_actual_applied_recoveries_reconcile_warmup_without_mutating_input(compiled):
    base=compiled['actual'];before=base.model_dump_json();services=deepcopy(compiled['services']);saved=deepcopy(services)
    raw=base.model_dump(mode='json')
    recoveries={z.id:[(n%13)*.001 for n in range(8760)] for z in base.zones}
    for zone in raw['zones']:
        for n,h in enumerate(zone['hours']):h['internal_gains_w']+=recoveries[zone['id']][(n-744)%8760]*1000
    physical=type(base).model_validate(raw)
    ledger=gains.build_source_ledger(base,physical,services,recoveries)
    assert ledger['complete']
    for zid,row in ledger['zones'].items():
        assert row['sources_w']['applied_system_recoveries']==[v*1000 for v in recoveries[zid]]
        assert row['warmup_and_year_hours_reconciled']==9504
        assert row['maximum_hourly_reconciliation_error_w']<=row['maximum_hourly_roundoff_bound_w']
    assert base.model_dump_json()==before and services==saved
    broken=physical.model_copy(deep=True);broken.zones[0].hours[0].internal_gains_w+=1.
    with pytest.raises(ValueError,match='hodinovým vstupem'):
        gains.build_source_ledger(base,broken,services,recoveries)


@pytest.mark.parametrize('change',['length','nan','bool','missing_component'])
def test_malformed_source_vectors_fail_before_the_counterfactual(compiled,change):
    base=compiled['actual'];services=deepcopy(compiled['services']);z=base.zones[0].id
    source=services['zones'][z]['hourly_gain_sources_w']
    if change=='length':source['people'].pop()
    elif change=='nan':source['equipment'][20]=float('nan')
    elif change=='bool':source['lighting'][30]=True
    else:source.pop('equipment')
    with pytest.raises(ValueError):
        gains.build_source_ledger(base,base,services,{q.id:[0.]*8760 for q in base.zones})


def test_legacy_services_without_vectors_remain_a_diagnostic(compiled):
    old=deepcopy(compiled['services'])
    for row in old['zones'].values():row.pop('hourly_gain_sources_w')
    result=gains.build_source_ledger(compiled['actual'],compiled['actual'],old,{})
    assert not result['complete'] and result['missing_zone_sources']
    assert not gains.complete_reporting_data(None)
    assert not gains.complete_reporting_data({'method':gains.SECTION_E_METHOD,'data_available':True,'scope_supported':True})
