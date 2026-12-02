"""Actual main-calculator integration readback plus no-invented-backup guard.

Run scripts/validate_penb_active_chp.py before this integration suite. Its
artifact contains real native solver results, not prescribed positive stubs.
"""
from copy import deepcopy
import gzip,hashlib,json,math,os
from pathlib import Path

import pytest
from backend import epb_building,penb_active_systems,penb_pipeline_services
from backend.penb_assessment_models import Assessment

ROOT=Path(__file__).resolve().parents[1]
RUN=Path(os.environ.get('PENB_ACTIVE_CHP_RUN',str(ROOT/'artifacts/penb-active-systems-2026-10-28/chp/main-smoke003')))


@pytest.fixture(scope='module')
def main():
    assert (RUN/'summary.json').is_file(),'Run the actual main CHP integration harness before its readback tests.'
    read=lambda name:json.loads(gzip.decompress((RUN/name).read_bytes()))
    return json.loads((RUN/'summary.json').read_text()),read('main-calculated.json.gz'),read('compiled.json.gz')


def test_actual_and_both_reference_roles_have_real_8760_rows(main):
    summary,calculated,_=main
    assert summary['fresh_active_acceptance']['verified']
    assert summary['source_code_stable_during_run']
    assert not summary['production_database_used'] and not summary['baseline_modified'] and not summary['common_control_modified']
    for key in ['actual','reference','reference_requirement']:
        row=calculated['cases'][key]
        assert len(row['thermal']['hourly'])==8760
        assert len(row['systems']['hourly'])==8760
    assert not summary['vendor_comparison_performed'] and not summary['whole_PENB_accepted']


def test_actual_unit_covers_all_H_TV_without_an_invented_legacy_boiler(main):
    _,calculated,_=main;system=calculated['cases']['actual']['systems'];book=system['CHP_annual_physical']
    assert book['annual']['backup_heat_required_kwh']==0.
    assert book['annual']['useful_heat_output_kwh']>0 and book['annual']['fuel_input_lhv_kwh']>0
    assert book['annual']['usable_NET_electricity_kwh']>0 and book['annual']['EPB_self_use_kwh']>0
    assert book['annual_heat_by_service_kwh']['dhw']>0 and book['annual_heat_by_service_kwh']['heating']>0
    assert max(h['useful_heat_output_kwh'] for h in book['hourly'])<60.
    assert book['annual']['fuel_input_lhv_kwh']==pytest.approx(book['annual']['useful_heat_output_kwh']/.6)
    assert book['annual']['gross_or_NET_product_electricity_kwh']==pytest.approx(book['annual']['fuel_input_lhv_kwh']*.3)
    for h in book['hourly']:
        assert h['fuel_input_source_basis_kwh']==pytest.approx(h['useful_heat_output_kwh']+h['gross_or_NET_product_electricity_kwh']+h['source_generation_loss_kwh'])


def test_closed_reference_numerics_are_unchanged_from_immutable009(main):
    _,calculated,_=main
    baseline=json.loads((ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/result.json').read_text())
    for key in ['reference','reference_requirement']:
        fresh=calculated['cases'][key];old=baseline['cases'][key]
        for name in ['annual_heating_need_kwh','annual_cooling_need_kwh','input_sha256']:
            assert fresh['thermal'][name]==old['thermal'][name]
        for name in ['annual_delivered_kwh','annual_nonrenewable_primary_kwh','end_uses','carriers','carrier_end_uses_kwh']:
            assert fresh['systems'][name]==old['systems'][name]
        assert 'CHP_annual_physical' not in fresh['systems']


def test_client_books_hourly_and_monthly_close_to_same_annual_result(main):
    _,calculated,_=main;s=calculated['cases']['actual']['systems']
    assert math.fsum(s['end_uses'].values())==pytest.approx(s['annual_delivered_kwh'])
    assert math.fsum(s['carriers'].values())==pytest.approx(s['annual_delivered_kwh'])
    assert math.fsum(h['delivered_kwh'] for h in s['hourly'])==pytest.approx(s['annual_delivered_kwh'])
    assert math.fsum(h['nonrenewable_primary_kwh'] for h in s['hourly'])==pytest.approx(s['annual_nonrenewable_primary_kwh'])
    assert math.fsum(m['delivered_kwh'] for m in s['monthly'])==pytest.approx(s['annual_delivered_kwh'])
    assert math.fsum(m['nonrenewable_primary_kwh'] for m in s['monthly'])==pytest.approx(s['annual_nonrenewable_primary_kwh'])


def test_explicit_no_backup_is_in_current_control_sidecar():
    active=penb_active_systems.ActiveSystems.model_validate_json((RUN/'active-systems.json').read_text())
    row=active.chp_backup['actual']
    assert row.heating==row.humidity==row.dhw=='absent'


def test_DHW_above_CHP_capacity_cannot_fall_back_to_undeclared_base_generator(main):
    _,calculated,compiled=main
    actual=calculated['cases']['actual'];case=epb_building.Building.model_validate(actual['physical_input'])
    services=deepcopy(compiled['pipeline_active_original_services'])
    active=penb_active_systems.ActiveSystems.model_validate_json((RUN/'active-systems.json').read_text())
    source=active.chp['actual'];raw=source.profile.model_dump(mode='json')
    # Separate explicit negative test product, not a mutation of the frozen
    #60/70kW common benchmark or its source archive.
    raw['source_basis']['title']='Authored insufficient-capacity negative test product'
    raw['minimum_continuous_thermal_output_kw']=.0001
    for key,q,e in [('chp100_sup0',.001,.0005),('chp100_sup100',.002,.0005)]:
        raw[key].update(thermal_output_kw=q,electric_output_kw=e,thermal_efficiency=.6,
            electric_efficiency=e/(q/.6),auxiliary_power_kw=0.,overall_net_efficiency=None)
    source.profile=type(source.profile).model_validate(raw)
    source.physical_input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    source.services_sha256=hashlib.sha256(__import__('backend.epb_workbench',fromlist=['canonical']).canonical(services)).hexdigest()
    config=Assessment.model_validate_json(__import__('zipfile').ZipFile(ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip').read('configuration.json'))
    with pytest.raises(ValueError,match='unserved dhw heat.*explicitly installed.*backup'):
        penb_pipeline_services.calculate(actual['thermal'],services,config,case=case,active_systems=active)
