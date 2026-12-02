"""Independent point values, limiting states and annual source/room ledgers."""
import json
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_boiler as b,penb_systems
from backend.penb_assessment_models import HeatingSource,HeatingSupply
from backend.app import app
from test_penb_assessment import service_fixture

BASIS=dict(title='Synthetic explicit boiler product and operating test',edition='analytic energy balance',sha256='e'*64,locator='No manufacturer or building claim; all parameters explicit')


def equipment(**changes):
    raw=dict(source_basis=BASIS,method='EN-15316-4-1:2017-efficiency-points',boiler_type='non_condensing',
        nominal_output_kw=10,intermediate_load_fraction=.3,fuel_hhv_lhv_ratio=1.11,full_efficiency_lhv=.9,
        intermediate_efficiency_lhv=.9,full_test_water_c=60,intermediate_test_water_c=60,
        full_correction_fraction_per_k=0,intermediate_correction_fraction_per_k=0,
        standby_fuel_input_fraction=.01,standby_test_water_c=60,auxiliary_full_kw=.1,
        auxiliary_intermediate_kw=.04,auxiliary_standby_kw=.01,ambient_unrecoverable_fraction=.2,
        standby_envelope_fraction=.5,auxiliary_to_water_fraction=.5)
    return b.Equipment.model_validate({**raw,**changes})


def case(**changes):
    return b.Interval.model_validate(dict(equipment=equipment(),source_basis=BASIS,output_kwh=3,operating_hours=1,
        mean_water_c=60,return_water_c=50,ambient_c=20,**changes))


def profile(zone='z',**changes):
    return b.Profile.model_validate(dict(source_basis=BASIS,equipment=equipment(),operating_hours=1,
        mean_water_c=60,return_water_c=50,ambient_c=20,recoverable_zone_id=zone,**changes))


def source(p=None):
    return HeatingSource(id='boiler',source_basis=BASIS,dedicated_to_heating=True,kind='boiler',carrier='gas',
        performance_basis='gross_calorific_value',available_power_kw=10,auxiliary_active_w=0,
        auxiliary_operation='boiler_test_point_interpolation',boiler_profile=p or profile())


def apply_test_boiler(doc):
    from test_penb_workflow import replace
    def add(row):
        row['value']['generators']=[dict(id='boiler')]
        row['value']['calculation']['heating_supply']=HeatingSupply(dispatch='priority',source_basis=BASIS,
            common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source(profile('living'))]).model_dump(mode='json')
    return replace(doc,'heating',add)


@pytest.mark.parametrize('q',[0,1.5,3,6.5,10])
def test_three_point_curve_and_hhv_auxiliary_energy_close(q):
    c=case();c.output_kwh=q;r=b.calculate(c)
    # Independent piecewise interpolation from three explicit loss powers.
    p0=10/.9*.01*1.11;part=3*(1.11-.9)/.9;full=10*(1.11-.9)/.9
    expected=p0+(part-p0)*q/3 if q<=3 else part+(full-part)*(q-3)/7
    aux=.01+(.04-.01)*q/3 if q<=3 else .04+(.1-.04)*(q-3)/7
    assert r['thermal_loss_kwh']==pytest.approx(expected)
    assert r['fuel_input_hhv_kwh']==pytest.approx(q+expected-aux*.5)
    assert r['recoverable_envelope_kwh']==pytest.approx(p0*.8*.5)
    assert r['recoverable_auxiliary_kwh']==pytest.approx(aux*.8*.5)
    assert r['fuel_input_hhv_kwh']+aux==pytest.approx(q+r['recoverable_to_room_kwh']+r['unrecoverable_kwh'])
    assert r['maximum_balance_error_kwh']<1e-12 and not r['can_issue']


def test_off_is_distinct_from_hot_standby_and_invalid_load_is_not_clipped():
    c=case();c.output_kwh=0;c.operating_hours=0;c.mean_water_c=0;c.return_water_c=0
    r=b.calculate(c)
    assert all(r[k]==0 for k in ['fuel_input_hhv_kwh','auxiliary_electricity_kwh','recoverable_to_room_kwh'])
    c.operating_hours=1;c.mean_water_c=60;c.return_water_c=50
    assert b.calculate(c)['fuel_input_hhv_kwh']>0
    raw=c.model_dump();raw.update(output_kwh=11)
    with pytest.raises(ValueError,match='jmenovitý výkon'):b.Interval.model_validate(raw)


def test_condensing_return_temperature_interpolation_and_percent_units():
    e=equipment(boiler_type='condensing',full_correction_fraction_per_k=None,full_efficiency_lhv=.98,
        full_efficiency_lhv_at_return30_c=1.08,intermediate_correction_fraction_per_k=.002)
    c=case();c.equipment=e;c.return_water_c=45;c.mean_water_c=50
    r=b.calculate(c)
    assert r['full_corrected_efficiency_lhv']==pytest.approx(1.03)
    assert r['intermediate_corrected_efficiency_lhv']==pytest.approx(.92)
    assert r['full_loss_kw']==pytest.approx(10*(1.11-1.03)/1.03)
    c.mean_water_c=0;c.return_water_c=0;c.ambient_c=0
    with pytest.raises(ValueError,match='fyzikální rozsah'):b.calculate(c)


def test_sound_draft_components_match_without_accepting_broken_full_example():
    path=Path(__file__).resolve().parents[1]/'validation/penb/boiler-2013/components.json'
    f=json.loads(path.read_text());r=b.calculate(b.Interval.model_validate(f['input']))
    for key,row in f['expected'].items():assert r[key]==pytest.approx(row['value'],abs=1e-9,rel=0),key
    assert not f['full_case_validated'] and f['rejected_source_values']['saved_intermediate_kw']==0
    assert f['rejected_source_values']['declared_intermediate_kw']==21


def test_hourly_model_recovery_standby_and_auxiliary_reach_the_annual_ledger_once():
    cfg,services,thermal=service_fixture()
    cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source()])
    # First half is a true heating demand, second half hot standby.
    for h in thermal['hourly'][4380:]:h['zones']['z']['power_w']=0
    r=penb_systems.calculate(thermal,services,cfg)
    active=case();active.output_kwh=1;on=b.calculate(active)
    active.output_kwh=0;standby=b.calculate(active)
    assert r['carriers']['gas']==pytest.approx(4380*(on['fuel_input_hhv_kwh']+standby['fuel_input_hhv_kwh'])/1.11)
    assert r['carriers']['electricity']==pytest.approx(4380*(on['auxiliary_electricity_kwh']+standby['auxiliary_electricity_kwh']))
    assert sum(r['recoverable_zone_kwh']['z'])==pytest.approx(4380*(on['recoverable_to_room_kwh']+standby['recoverable_to_room_kwh']))
    assert r['heating_unallocated_standby_input_kwh']==pytest.approx(4380*standby['fuel_input_hhv_kwh']/1.11)
    assert r['zones']['z']['heating_kwh']+r['heating_unallocated_standby_input_kwh']==pytest.approx(r['carriers']['gas'])
    assert r['end_uses']['heating']==pytest.approx(sum(r['carriers'].values()))
    detail=r['heating_source_dispatch']['sources'][0]['equipment_calculation']
    assert detail['maximum_balance_error_kwh']<1e-12
    assert detail['operating_hours']==8760
    assert sum(m['delivered_kwh'] for m in r['monthly'])==pytest.approx(r['annual_delivered_kwh'])


def test_hourly_source_operating_trace_converts_interval_capacity_to_running_power():
    import numpy as np

    boiler = source().model_dump(mode='json')
    boiler['boiler_profile']['operating_hours'] = .5
    boiler['available_power_kw'] = 5.
    cfg = HeatingSupply(dispatch='priority', source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only', sources=[boiler])
    result = penb_systems.heating_supply(np.array([4., 0.]), cfg, include_operating_series=True)
    trace = result['operating_series']['boiler']
    assert trace['output'] == pytest.approx([4., 0.])
    assert trace['operating_hours'] == pytest.approx([.5, 0.])
    assert trace['available_power_kw'] == pytest.approx([10., 10.])


def test_explicit_profile_scope_capacity_recovery_destination_and_duplicate_auxiliary_are_checked():
    for changes in [dict(operating_hours=[1,0]),dict(return_water_c=61),dict(recoverable_zone_id=None)]:
        raw=profile().model_dump();raw.update(changes)
        with pytest.raises(ValueError):b.Profile.model_validate(raw)
    for changes in [dict(auxiliary_active_w=1),dict(performance=.9),dict(available_power_kw=11),dict(kind='heat_pump')]:
        raw=source().model_dump();raw.update(changes)
        with pytest.raises(ValueError):HeatingSource.model_validate(raw)
    cfg,s,t=service_fixture();cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source(profile('unknown'))])
    with pytest.raises(ValueError,match='neznámou tepelnou zónu'):penb_systems.calculate(t,s,cfg)


def test_boiler_api_exposes_exact_inputs_and_never_issues_penb():
    client=TestClient(app,base_url='http://127.0.0.1')
    assert 'boiler_component' in client.get('/api/penb/schema').json()
    r=client.post('/api/penb/systems/boiler',json=case().model_dump(mode='json'))
    assert r.status_code==200,r.text
    assert not r.json()['can_issue'] and not r.json()['energyplus_used']


def test_reference_report_keeps_component_matches_separate_from_full_acceptance():
    from backend.penb_validation import boiler_component_suite
    r=boiler_component_suite()
    assert r['compared_quantities']==r['matching_quantities']==6
    assert r['full_example_rejected'] and not r['full_case_validated']
    assert not r['can_issue']
