"""Source-owned Eq13: independent twelve-month dispatch, not fitted totals."""
from copy import deepcopy
from types import SimpleNamespace
import math

import pytest

from backend import penb_monthly_balance as monthly
from backend import penb_monthly_project as project
from backend.penb_document import prepare_monthly
from backend.penb_normative import CZ_NREN
from test_penb import complete, demo_document
from test_penb_solar_thermal_method1 import BASIS, shared_monthly_eq12_building


def building(layout='SER', fraction=.2):
    raw = shared_monthly_eq12_building(layout, multiple_sources=True)
    raw['shared_supply']['sources'][1].update(heating_performance=.7,dhw_performance=.75)
    plant = raw['solar_thermal_method1']
    plant['backup_thermal_loss_source_id'] = 'secondary'
    source = plant['method1']
    synthetic=dict(BASIS,title='Synthetic tested-system boundary for independent ownership arithmetic',
        locator='Annual demand10000/14000kWh and an authored constant solar fraction; not a product certificate')
    source.update(test_basis=synthetic,recovery_fraction=0.)
    plant.pop('recoverable_heat_basis',None)
    if layout=='PAR':plant['backup_storage_loss_basis']=synthetic
    source['collector_orientation_shading_factor'] = 1.
    # Equal tested fractions and constant irradiation make each monthly
    # fraction exact, regardless of the unequal lengths of calendar months.
    source['test_points']=[dict(dhw_need_kwh=need,solar_auxiliary_kwh=30.,
        **{'solar_output_kwh' if layout=='SER' else 'backup_output_kwh':
           (fraction if layout=='SER' else 1-fraction)*need}) for need in (10000.,14000.)]
    zone = raw['zones']['z']
    zone['climate_basis']['sha256'] = source['climate_basis']['sha256'] = 'a'*64
    delta = zone['services']['dhw']['temperature_lift_k']
    for k, period in enumerate(source['periods']):
        need = 12000 * zone['climate'][k]['hours'] / 8760
        period.update(dhw_need_kwh=need, nominal_backup_losses_kwh=120.)
        zone['services']['dhw']['drawn_l'][k] = need*3600/(delta*4.18)
    return raw


@pytest.mark.parametrize(('layout','fraction'), [('SER',.2),('PAR',.85)])
def test_loss_stays_with_second_source_without_reallocating_useful_need(layout,fraction,record_property):
    raw = building(layout,fraction)
    case = monthly.Building.model_validate(raw)
    out = monthly.calculate_building(case)
    book = out['shared_supply_audit']
    assert book['solar_backup_eq13_source_id']=='secondary'
    assert book['solar_backup_eq12_source_id']=='backup'
    expected_loss = 120. * (1-fraction if fraction >= .8 else 1.)
    gas = electric = solar_heat = 0.
    for k, solar in enumerate(out['solar_thermal_method1_audit']['method1']['periods']):
        assert solar['solar_fraction'] == pytest.approx(fraction)
        assert solar['backup_losses_kwh'] == pytest.approx(expected_loss)
        # The accepted thermal/transfer port is the boundary of this test.
        heat_need = math.fsum(z[k] for z in book['generator_output_required_kwh_by_zone_and_service']['heating'].values())
        water_need = solar['backup_output_kwh']+solar['backup_pipe_loss_kwh']+expected_loss
        assert book['generator_output_required_kwh_by_service']['dhw'][k] == pytest.approx(water_need)
        remaining={'heating':heat_need,'dhw':water_need-expected_loss}
        outputs={'heating':0.,'dhw':0.};fuel={'heating':0.,'dhw':0.};total_aux=0.
        for spec, row in zip(case.shared_supply.sources,book['sources'],strict=True):
            budget=case.zones['z'].climate[k].hours*spec.available_hours
            owned=expected_loss if spec.id=='secondary' else 0.
            reserve=owned/spec.dhw_available_kw
            time=budget-reserve
            hours={};q={};aux={}
            for use in ('dhw','heating'):
                power=getattr(spec,use+'_available_kw')
                supplied=min(remaining[use],time*power)
                q[use]=supplied+(owned if use=='dhw' else 0.)
                hours[use]=supplied/power+(reserve if use=='dhw' else 0.)
                remaining[use]-=supplied;time-=supplied/power
            standby=(budget-math.fsum(hours.values()))*spec.auxiliary_standby_w/1000
            for use in ('heating','dhw'):
                flows=row['services'][use]['period_flows']
                assert flows['generator_output_kwh'][k]==pytest.approx(q[use])
                assert flows['active_hours'][k]==pytest.approx(hours[use])
                input_energy=q[use]/getattr(spec,use+'_performance')
                assert flows['carrier_input_kwh'][k]==pytest.approx(input_energy)
                fuel[use]+=input_energy;outputs[use]+=q[use]
                share=spec.standby_heating_fraction if use=='heating' else 1-spec.standby_heating_fraction
                aux[use]=spec.auxiliary_active_w*hours[use]/1000+standby*share
                if spec.id=='backup' and use=='dhw':aux[use]=18*(1-fraction)
                assert flows['auxiliary_kwh'][k]==pytest.approx(aux[use])
                if spec.id=='secondary':
                    assert flows['reserved_solar_backup_loss_kwh'][k]==pytest.approx(owned if use=='dhw' else 0.)
                    assert flows['reserved_solar_backup_loss_hours'][k]==pytest.approx(reserve if use=='dhw' else 0.)
                else:assert 'reserved_solar_backup_loss_kwh' not in flows
            assert math.fsum(hours.values())<=budget+1e-8
            total_aux+=math.fsum(aux.values())
        assert remaining==pytest.approx(dict(heating=0.,dhw=0.))
        for use in ('heating','dhw'):
            delivered=out['delivered_energy']['monthly'][k]['carrier_kwh_by_service'][use]
            assert delivered['gas']==pytest.approx(fuel[use])
            share=outputs[use]/math.fsum(outputs.values())
            assert delivered['electricity']==pytest.approx(total_aux*share+(solar['solar_auxiliary_kwh'] if use=='dhw' else 0.))
        gas+=math.fsum(fuel.values())
        electric+=total_aux+solar['solar_auxiliary_kwh']
        solar_heat+=solar['solar_output_kwh']
    assert math.fsum(book.get('gas',0.) for book in out['delivered_energy']['annual_carrier_kwh_by_service'].values())==pytest.approx(gas)
    assert out['delivered_energy']['annual_delivered_kwh']==pytest.approx(gas+electric+solar_heat)
    assert out['delivered_energy']['annual_nonrenewable_primary_kwh']==pytest.approx(
        gas*CZ_NREN['gas']+electric*CZ_NREN['electricity']+solar_heat*CZ_NREN['onsite_solar_thermal'])
    record_property('source_owned_annual_loss_kwh',12*expected_loss)
    record_property('annual_gas_kwh',gas)


@pytest.mark.parametrize('issue',['missing','foreign','inactive','no_shared','no_time','no_power'])
def test_loss_owner_cannot_be_guessed_or_borrow_another_source_budget(issue):
    raw=building();plant=raw['solar_thermal_method1']
    if issue=='missing':plant.pop('backup_thermal_loss_source_id')
    elif issue=='foreign':plant['backup_thermal_loss_source_id']='not-a-source'
    elif issue=='inactive':
        for row in plant['method1']['periods']:row['nominal_backup_losses_kwh']=0.
    elif issue=='no_shared':
        raw={k:v for k,v in raw.items() if not k.startswith('shared_')}
        plant.pop('backup_auxiliary_source_id')
        for row in plant['method1']['periods']:row['nominal_backup_auxiliary_kwh']=0.
    elif issue=='no_time':raw['shared_supply']['sources'][1]['available_hours']=.0001
    elif issue=='no_power':raw['shared_supply']['sources'][1]['dhw_available_kw']=0.
    with pytest.raises(ValueError,match='[Rr]ovnice 13'):
        monthly.calculate_building(monthly.Building.model_validate(raw))


def test_registered_owner_binds_document_reservation_and_rejects_change():
    raw=building('PAR',.85)
    reference={k:v for k,v in raw.items() if not k.startswith('shared_') and k!='solar_thermal_method1'}
    comparison=monthly.Comparison.model_validate(dict(method='monthly-declared-czech-reference-comparison-v1',actual=raw,
        classification=dict(source_basis=BASIS,building=reference),
        zones={'z':dict(source_basis=BASIS,residential=False,energy_reference_area_m2=100.)}))
    plant=comparison.actual.solar_thermal_method1
    doc=complete(demo_document('method1-explicit-loss-owner'),renewables=dict(installed=True,produces_electricity=False,
        solar_thermal_method1=plant.model_dump(mode='json')))
    binding=project._require_monthly_project(doc,SimpleNamespace(revision=doc.revision,comparison=comparison))
    result=monthly.compare(comparison)
    for indicator,field in (('delivered','annual_delivered_kwh'),('nonrenewable_primary','annual_nonrenewable_primary_kwh')):
        assert result['indicators'][indicator]['actual_kwh_m2a']==pytest.approx(
            result['actual']['delivered_energy'][field]/100.)
    project._bind_method1_solar_result(result,binding,comparison.actual.shared_supply,
        plant.backup_auxiliary_source_id,plant.backup_thermal_loss_source_id)
    assert binding['solar_backup_eq13_source_id']=='secondary'
    result.update(project_id=doc.id,revision=doc.revision,geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[],ground=[]),project_source_binding={'fixture':True},
        generator_ratings={'records':[],'missing':[]},
        zone_equipment={key:{'records':{},'missing':[]} for key in ('ventilation','lighting')})
    report=prepare_monthly(result,project_name='Metoda1 — vlastník ztrát',identity=None)
    assert report['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']
    changed=deepcopy(result)
    changed['actual']['shared_supply_audit']['solar_backup_eq13_source_id']='backup'
    with pytest.raises(ValueError,match='Tepelné ztráty'):
        project._bind_method1_solar_result(changed,deepcopy(binding),comparison.actual.shared_supply,
            plant.backup_auxiliary_source_id,plant.backup_thermal_loss_source_id)
    assert not prepare_monthly(changed,project_name='Changed owner',identity=None)['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']
