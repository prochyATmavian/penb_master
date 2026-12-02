"""Project source gate for the narrowly supported monthly solar preheater."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from backend import penb_monthly_balance as balance
from backend import penb_monthly_project as project
from test_penb import complete, demo_document
from test_penb_solar_thermal15316 import monthly_parallel_solar_building, request as method2_request


def solar_case(*, combined=False):
    method2 = method2_request()
    method2['climate_basis'] = dict(method2['climate_basis'], sha256='a' * 64)
    method2['system'].update(backup_volume_l=0., backup_pipe_loss_factor=0., recoverable_loss_fraction=0.)
    for month in method2['months']:
        month['services']['dhw'].update(nominal_backup_auxiliary_kwh=0., nominal_backup_losses_kwh=0.)
        if combined:
            month['services']['dhw']['allocation_fraction'] = .5
            month['services']['heating'] = deepcopy(month['services']['dhw'])
            month['heating_distribution_heat_kwh'] = 1000.
    if combined:
        method2['system']['pipe_loss_w_k'] = 0.
    solar = balance.MonthlySolarDhw(zone_id='dhw-owner', method2=method2)
    renewable = dict(installed=True, produces_electricity=False,
                     solar_thermal_monthly=solar.model_dump(mode='json'))
    doc = complete(demo_document('solar-monthly'), renewables=renewable)
    request = SimpleNamespace(revision=doc.revision,
        comparison=SimpleNamespace(actual=SimpleNamespace(solar_thermal=solar)))
    return doc, request, renewable


def test_monthly_project_matches_exact_solar_declaration_before_admission():
    doc, request, _ = solar_case()
    solar = request.comparison.actual.solar_thermal
    binding = project._require_monthly_project(doc, request)
    assert binding == dict(zone_id=solar.zone_id,
        operands_sha256=project.intake.digest(solar.model_dump(mode='json')),
        source_group='renewables', source_field='solar_thermal_monthly',
        matched_registered_installation=True)
    request.comparison.actual.solar_thermal = solar.model_copy(update={'zone_id': 'other-zone'})
    with pytest.raises(ValueError, match='neodpovídá doloženému zadání'):
        project._require_monthly_project(doc, request)
    request.comparison.actual.solar_thermal = None
    with pytest.raises(ValueError, match='výslovně převzít'):
        project._require_monthly_project(doc, request)


@pytest.mark.parametrize('parallel', [False, True])
def test_monthly_project_binds_registered_method1_test_points(parallel):
    from test_penb_solar_thermal_method1 import monthly_building, monthly_parallel_building

    raw = monthly_parallel_building() if parallel else monthly_building(recovery=True)
    raw['zones']['z']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal_method1
    doc = complete(demo_document('solar-method1-source'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_method1=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    binding = project._require_monthly_project(doc, request)
    assert binding['source_field'] == 'solar_thermal_method1'
    assert binding['method1_input_sha256'] == project.intake.digest(solar.method1.model_dump(mode='json'))
    assert binding['recoverable_heat_basis'] == solar.recoverable_heat_basis.model_dump(mode='json')
    if parallel:
        assert binding['backup_storage_loss_basis'] == solar.backup_storage_loss_basis.model_dump(mode='json')
    tampered = deepcopy(raw)
    port = 'backup_output_kwh' if parallel else 'solar_output_kwh'
    tampered['solar_thermal_method1']['method1']['test_points'][0][port] += 1.
    request.comparison.actual = balance.Building.model_validate(tampered)
    with pytest.raises(ValueError, match='neodpovídá doloženému zadání'):
        project._require_monthly_project(doc, request)


def test_monthly_project_binds_both_solar_services_to_registered_installation():
    doc, request, _ = solar_case(combined=True)
    binding = project._require_monthly_project(doc, request)
    assert binding['services'] == ['heating', 'dhw']
    _, water_only, _ = solar_case()
    request.comparison.actual.solar_thermal = water_only.comparison.actual.solar_thermal
    with pytest.raises(ValueError, match='neodpovídá doloženému zadání'):
        project._require_monthly_project(doc, request)


def test_monthly_project_cannot_reassign_solar_ownership_between_valid_zones():
    from test_penb_solar_thermal15316 import monthly_multizone_solar_building

    raw = monthly_multizone_solar_building()
    raw['solar_thermal']['method2']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal
    doc = complete(demo_document('solar-multizone-source'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_monthly=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    assert project._require_monthly_project(doc, request)['zone_id'] == solar.zone_id
    neighbor = next(zone_id for zone_id in actual.zones if zone_id != solar.zone_id)
    request.comparison.actual = actual.model_copy(
        update={'solar_thermal': solar.model_copy(update={'zone_id': neighbor})})
    with pytest.raises(ValueError, match='neodpovídá doloženému zadání'):
        project._require_monthly_project(doc, request)


def test_monthly_project_registers_heating_only_solar_services():
    from test_penb_solar_thermal15316 import monthly_heating_only_solar_building

    raw = monthly_heating_only_solar_building()
    raw['solar_thermal']['method2']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal
    doc = complete(demo_document('solar-heating-source'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_monthly=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    binding = project._require_monthly_project(doc, request)
    assert binding['services'] == ['heating']
    assert binding['registered_method2_input_sha256'] == project.intake.digest(solar.method2.model_dump(mode='json'))


@pytest.mark.parametrize('shared', [False, True])
def test_monthly_project_registers_both_solar_backup_loss_sources(shared):
    from test_penb_solar_thermal15316 import (
        monthly_shared_solar_with_backup_losses_building, monthly_solar_with_backup_losses_building)

    fixture = monthly_shared_solar_with_backup_losses_building if shared else monthly_solar_with_backup_losses_building
    raw = fixture()
    raw['solar_thermal']['method2']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal
    doc = complete(demo_document('solar-backup-losses-source'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_monthly=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    binding = project._require_monthly_project(doc, request)
    assert binding['backup_auxiliary_basis'] == solar.backup_auxiliary_basis.model_dump(mode='json')
    assert binding['backup_thermal_loss_basis'] == solar.backup_thermal_loss_basis.model_dump(mode='json')


def test_monthly_project_registers_explicit_eq46_owner_among_shared_sources():
    from test_penb_solar_thermal15316 import monthly_multi_source_solar_eq46_building

    raw = monthly_multi_source_solar_eq46_building()
    raw['solar_thermal']['method2']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal
    doc = complete(demo_document('solar-multiple-backup-source'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_monthly=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    assert project._require_monthly_project(doc, request)['solar_backup_eq46_source_id'] == 'backup'


def test_monthly_project_registers_explicit_eq48_owner_among_shared_sources():
    from test_penb_solar_thermal15316 import monthly_multi_source_solar_eq48_building

    raw = monthly_multi_source_solar_eq48_building()
    raw['solar_thermal']['method2']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal
    doc = complete(demo_document('solar-backup-thermal-owner'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_monthly=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    binding = project._require_monthly_project(doc, request)
    assert binding['solar_backup_eq48_source_id'] == solar.backup_thermal_loss_source_id


@pytest.mark.parametrize('with_recovery', [False, True, 'dhw_only'])
def test_monthly_project_binds_solar_recipients_and_distribution_basis(with_recovery):
    from test_penb_solar_thermal15316 import (
        monthly_distributed_dhw_recovered_solar_building,
        monthly_distributed_recovered_solar_building, monthly_distributed_solar_building)

    fixture = {False: monthly_distributed_solar_building, True: monthly_distributed_recovered_solar_building,
               'dhw_only': monthly_distributed_dhw_recovered_solar_building}[with_recovery]
    raw = fixture()
    raw['solar_thermal']['method2']['climate_basis']['sha256'] = 'a'*64
    actual = balance.Building.model_validate(raw)
    solar = actual.solar_thermal
    doc = complete(demo_document('solar-distribution-source'), renewables=dict(
        installed=True, produces_electricity=False, solar_thermal_monthly=solar.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=SimpleNamespace(actual=actual))
    binding = project._require_monthly_project(doc, request)
    assert binding['served_zone_ids'] == solar.served_zone_ids
    assert binding['zonal_distribution_basis'] == solar.zonal_distribution_basis.model_dump(mode='json')
    if with_recovery:
        assert binding['recoverable_heat_receiving_zone_id'] == solar.zone_id
        assert binding['registered_method2_input_sha256'] == project.intake.digest(solar.method2.model_dump(mode='json'))
        if with_recovery == 'dhw_only':
            assert binding['recovery_heating_zone_ids'] == solar.recovery_heating_zone_ids
            assert binding['recovery_heating_basis'] == solar.recovery_heating_basis.model_dump(mode='json')
    else:
        assert 'recoverable_heat_receiving_zone_id' not in binding


def test_monthly_project_keeps_climate_and_other_technology_gates():
    doc, request, renewable = solar_case()
    mismatched = deepcopy(renewable)
    mismatched['solar_thermal_monthly']['method2']['climate_basis']['sha256'] = '0' * 64
    doc = complete(doc, renewables=mismatched)
    request.revision = doc.revision
    request.comparison.actual.solar_thermal = balance.MonthlySolarDhw.model_validate(
        mismatched['solar_thermal_monthly'])
    with pytest.raises(ValueError, match='solárního klimatu'):
        project._require_monthly_project(doc, request)

    doc = complete(doc, renewables=renewable, heating=dict(installed=True,
        calculation={'heating_circuits': [{'id': 'hourly-heating'}]}))
    request.revision = doc.revision
    request.comparison.actual.solar_thermal = balance.MonthlySolarDhw.model_validate(
        renewable['solar_thermal_monthly'])
    with pytest.raises(balance.MonthlyRequiresHourly) as error:
        project._require_monthly_project(doc, request)
    assert error.value.fields['unsupported_systems'] == ['heating_circuits']

    generic = dict(installed=True, produces_electricity=False)
    doc = complete(doc, renewables=generic)
    request.revision = doc.revision
    with pytest.raises(ValueError, match='výslovně převzít'):
        project._require_monthly_project(doc, request)
    request.comparison.actual.solar_thermal = None
    with pytest.raises(balance.MonthlyRequiresHourly) as error:
        project._require_monthly_project(doc, request)
    assert error.value.fields['unsupported_systems'] == ['non_electric_renewables']


def test_monthly_parallel_solar_report_distinguishes_store_exchange_from_water_demand():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import prepare_monthly

    actual = monthly_parallel_solar_building()
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal'}
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    result.update(project_id='monthly-parallel-solar', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Paralelní zásobník', identity=None)
    assert report['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Paralelní zásobník')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Solární ohřev teplé vody s paralelním zásobníkem' in printed
    assert 'Výměna tepla záložní části zásobníku' in printed
    assert 'Potřeba rozvodu TV se vykazuje samostatně.' in printed


@pytest.mark.parametrize(('layout', 'recovery', 'negative_eq9', 'shared', 'eq12'), [
    ('SER', False, False, False, None), ('SER', True, False, False, None), ('PAR', True, False, False, None),
    ('PAR', False, True, False, None), ('SER', False, False, True, None), ('PAR', True, False, True, None),
    ('PAR', True, False, True, 'single'), ('SER', False, False, True, 'multiple')])
def test_monthly_tested_solar_report_checks_source_and_dhw_ledger(layout, recovery, negative_eq9, shared, eq12):
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import prepare_monthly
    from test_penb_solar_thermal_method1 import (monthly_building, monthly_parallel_building, shared_monthly_building,
                                                shared_monthly_eq12_building)

    if eq12:
        actual = shared_monthly_eq12_building(layout, multiple_sources=eq12 == 'multiple')
    elif shared:
        actual = shared_monthly_building(layout)
    else:
        actual = monthly_parallel_building() if layout == 'PAR' else monthly_building(recovery=recovery)
    actual['zones']['z']['climate_basis']['sha256'] = 'a'*64
    installation = actual['solar_thermal_method1']
    source = installation['method1']
    source['climate_basis']['sha256'] = 'a'*64
    if negative_eq9:
        installation.pop('recoverable_heat_basis')
        source.update(recovery_fraction=0., storage_location='OUTSIDE',
                      hot_water_temperature_c=source['periods'][0]['outdoor_temperature_c'] - 5.)
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal_method1'}
    if recovery:
        thermal = balance.calculate_building(balance.Building.model_validate(baseline))['zones']['z']['monthly']
        for period, row in zip(source['periods'], thermal, strict=True):
            period['heating_need_kwh'] = row['heating_need_kwh']
    reference = {key: value for key, value in baseline.items() if not key.startswith('shared_')}
    basis = actual['applicability_basis']
    comparison = balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=reference),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)}))
    doc = complete(demo_document('monthly-solar-method1'), renewables=dict(installed=True,
        produces_electricity=False, solar_thermal_method1=comparison.actual.solar_thermal_method1.model_dump(mode='json')))
    request = SimpleNamespace(revision=doc.revision, comparison=comparison)
    binding = project._require_monthly_project(doc, request)
    result = balance.compare(comparison)
    project._bind_method1_solar_result(result, binding, comparison.actual.shared_supply,
        comparison.actual.solar_thermal_method1.backup_auxiliary_source_id)
    if shared:
        source_ids = [item.id for item in comparison.actual.shared_supply.sources]
        source_id = source_ids[0]
        assert binding['shared_backup_source_ids'] == source_ids
        assert binding.get('solar_backup_eq13_source_id') == (source_id if eq12 != 'multiple' else None)
    result.update(project_id='monthly-solar-method1', revision=doc.revision, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    audit = result['actual']['solar_thermal_method1_audit']
    assert binding['method1_input_sha256'] == project.intake.digest(audit['method1']['source_input'])
    report = prepare_monthly(result, project_name='Metoda 1 TV', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    assert schedule['solar_thermal'] == audit
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Metoda 1 TV')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'metoda 1 ze zkoušek soustavy' in printed
    assert 'Ztráta záložního okruhu (10)' in printed
    assert 'Pomocná elektřina zálohy (12)' in printed
    assert 'Ztráta záložního ohřívače (13)' in printed
    assert ('Vratné teplo solární soustavy podle rovnice 11' in printed) == recovery
    assert ('Výměna tepla záložní části zásobníku (9)' in printed) == (layout == 'PAR')
    if shared:
        dispatch = result['actual']['shared_supply_audit']
        flows = dispatch['sources'][0]['services']['dhw']['period_flows']
        period = audit['method1']['periods'][0]
        assert audit['shared_backup']
        if eq12 != 'multiple':
            assert dispatch['solar_backup_eq13_source_id'] == source_id
            assert flows['reserved_solar_backup_loss_kwh'][0] == period['backup_losses_kwh'] > 0.
        else:
            assert 'reserved_solar_backup_loss_kwh' not in flows and period['backup_losses_kwh'] == 0.
        allocated = dispatch['generation_auxiliary_allocation']['allocated_kwh_by_service']['dhw'][0]
        delivered = result['actual']['delivered_energy']['monthly'][0]
        assert delivered['auxiliary_kwh_by_service']['dhw'] == pytest.approx(allocated + period['solar_auxiliary_kwh'])
        assert 'Společné zdroje pokrývají zbývající potřebu' in printed
        assert (f'Tepelná ztráta podle rovnice 13 je rezervována zdroji {source_id}.' in printed) == (eq12 != 'multiple')
        if eq12:
            assert binding['solar_backup_eq12_source_id'] == source_id
            assert flows['auxiliary_kwh'][0] == pytest.approx(period['backup_auxiliary_kwh'])
            assert flows['native_auxiliary_before_solar_override_kwh'][0] > 0.
            heating = dispatch['sources'][0]['services']['heating']['period_flows']
            assert heating['auxiliary_kwh'][0] > 0.
            other_auxiliary = sum(port['period_flows']['auxiliary_kwh'][0]
                for item in dispatch['sources'][1:] for port in item['services'].values())
            assert (other_auxiliary > 0.) == (eq12 == 'multiple')
            assert dispatch['generation_auxiliary_allocation']['total_generation_auxiliary_kwh'][0] == pytest.approx(
                period['backup_auxiliary_kwh'] + heating['auxiliary_kwh'][0] + other_auxiliary)
            assert 'Pomocná elektřina teplé vody podle rovnice 12 vstupuje jednou' in printed
    if layout == 'PAR':
        assert binding['backup_storage_loss_basis'] == audit['backup_storage_loss_basis']
        water = result['actual']['zones']['z']['dhw_thermal_operands']
        period = audit['method1']['periods'][0]
        exchange = water['solar_backup_store_exchange_kwh'][0]
        assert exchange == period['backup_storage_loss_kwh']
        assert (exchange < 0.) == negative_eq9 and exchange != 0.
        assert water['backup_generator_need_kwh'][0] == pytest.approx(
            period['backup_output_kwh'] + period['backup_pipe_loss_kwh'] + period['backup_losses_kwh'])
        assert water['generator_need_kwh'][0] == pytest.approx(period['distribution_output_kwh'])
        if recovery:
            assert water['solar_recoverable_heat_kwh'][0] == pytest.approx(source['recovery_fraction'] * (
                period['solar_storage_loss_kwh'] + exchange + period['backup_pipe_loss_kwh']))
    mutations = ['source', 'calculation', 'ledger', 'missing_audit']
    if recovery:
        mutations.append('gain')
    if layout == 'PAR':
        mutations.extend(('eq9', 'eq9_basis', 'double_eq9'))
    if shared:
        mutations.append('shared_residual')
        if eq12 != 'multiple':
            mutations.extend(('eq13_source', 'eq13_reserved_time'))
    if eq12:
        mutations.extend(('eq12_source', 'eq12_dhw_double', 'eq12_heating_native', 'eq12_dhw_native'))
        if eq12 == 'multiple':
            mutations.append('eq12_other_source')
    for mutation in mutations:
        altered = deepcopy(result)
        case = altered['actual']
        zone = case['zones']['z']
        if mutation == 'source':
            altered['project_solar_thermal_binding']['method1_input_sha256'] = '0'*64
        elif mutation == 'calculation':
            case['solar_thermal_method1_audit']['method1']['periods'][0]['backup_losses_kwh'] += 1.
        elif mutation == 'ledger':
            zone['dhw_thermal_operands']['solar_auxiliary_electricity_kwh'][0] += 1.
        elif mutation == 'gain':
            zone['dhw_thermal_operands']['solar_recoverable_heat_kwh'][0] += 1.
        elif mutation == 'eq9':
            zone['dhw_thermal_operands']['solar_backup_store_exchange_kwh'][0] *= -1.
        elif mutation == 'eq9_basis':
            altered['project_solar_thermal_binding']['backup_storage_loss_basis']['sha256'] = '0'*64
        elif mutation == 'double_eq9':
            water = zone['dhw_thermal_operands']
            water['backup_generator_need_kwh'][0] += water['solar_backup_store_exchange_kwh'][0]
        elif mutation == 'eq13_source':
            altered['project_solar_thermal_binding']['solar_backup_eq13_source_id'] = 'other'
        elif mutation == 'eq13_reserved_time':
            flows = case['shared_supply_audit']['sources'][0]['services']['dhw']['period_flows']
            flows['reserved_solar_backup_loss_hours'][0] += 1.
        elif mutation == 'shared_residual':
            case['shared_supply_audit']['generator_output_required_kwh_by_zone_and_service']['dhw']['z'][0] += 1.
        elif mutation == 'eq12_source':
            altered['project_solar_thermal_binding']['solar_backup_eq12_source_id'] = 'other'
        elif mutation in ('eq12_dhw_double', 'eq12_heating_native', 'eq12_dhw_native', 'eq12_other_source'):
            service = 'heating' if mutation == 'eq12_heating_native' else 'dhw'
            source_index = int(mutation == 'eq12_other_source')
            port = case['shared_supply_audit']['sources'][source_index]['services'][service]['period_flows']
            key = 'native_auxiliary_before_solar_override_kwh' if mutation == 'eq12_dhw_native' else 'auxiliary_kwh'
            port[key][0] += 1.
        else:
            del case['solar_thermal_method1_audit']
        invalid = prepare_monthly(altered, project_name='Metoda 1 TV', identity=None)
        assert invalid['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked'] is False, mutation
        if mutation == 'missing_audit':
            pdf = PdfReader(BytesIO(create_monthly_working_pdf(invalid, 'Metoda 1 TV')))
            printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
            assert 'Měsíční bilance solární soustavy podle metody 1 vyžaduje kontrolu.' in printed


@pytest.mark.parametrize('zero_demand', [False, True])
def test_monthly_tested_solar_report_checks_distributed_recipients(zero_demand):
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import prepare_monthly
    from test_penb_solar_thermal_method1 import distributed_monthly_method1_building

    actual = distributed_monthly_method1_building('PAR')
    solar = actual['solar_thermal_method1']
    solar['method1']['climate_basis']['sha256'] = 'a'*64
    for zone in actual['zones'].values():
        zone['climate_basis']['sha256'] = 'a'*64
        if zero_demand:
            zone['services']['dhw']['drawn_l'][0] = 0.
    if zero_demand:
        solar['method1']['periods'][0].update(dhw_need_kwh=0., mean_s45_irradiance_w_m2=0.,
                                           nominal_backup_auxiliary_kwh=0.)
    reference = {key: value for key, value in actual.items()
                 if not key.startswith('shared_') and key != 'solar_thermal_method1'}
    basis = actual['applicability_basis']
    comparison = balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=reference),
        zones={zid: dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)
               for zid in actual['zones']}))
    system = comparison.actual.solar_thermal_method1
    doc = complete(demo_document('monthly-solar-method1-distributed'), renewables=dict(installed=True,
        produces_electricity=False, solar_thermal_method1=system.model_dump(mode='json')))
    binding = project._require_monthly_project(doc, SimpleNamespace(revision=doc.revision, comparison=comparison))
    result = balance.compare(comparison)
    project._bind_method1_solar_result(result, binding, comparison.actual.shared_supply, system.backup_auxiliary_source_id)
    result.update(project_id=doc.id, revision=doc.revision, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})

    case = result['actual']
    audit = case['solar_thermal_method1_audit']
    assert binding['served_zone_ids'] == audit['served_zone_ids'] == ['z', 'other']
    assert binding['zonal_distribution_basis'] == audit['zonal_distribution_basis']
    assert binding['recoverable_heat_receiving_zone_id'] == audit['recoverable_heat_receiving_zone_id'] == 'z'
    assert binding['solar_backup_eq12_source_id'] == binding['solar_backup_eq13_source_id'] == 'backup'
    assert audit.get('zero_demand_flow_months') == ([1] if zero_demand else None)
    assert binding.get('zero_demand_flow_owner_zone_id') == ('z' if zero_demand else None)
    jan = audit['method1']['periods'][0]
    assert jan['backup_storage_loss_kwh'] > 0. and jan['backup_losses_kwh'] > 0.
    for zid, share in zip(('z', 'other'), (1., 0.) if zero_demand else (.3, .7), strict=True):
        water = case['zones'][zid]['dhw_thermal_operands']
        assert water['solar_backup_store_exchange_kwh'][0] == pytest.approx(jan['backup_storage_loss_kwh']*share)
        assert water['solar_backup_thermal_loss_kwh'][0] == pytest.approx(jan['backup_losses_kwh']*share)
    assert 'recoverable_solar_system_gain_kwh' not in case['zones']['other']['monthly'][0]
    report = prepare_monthly(result, project_name='Solární TV ve dvou zónách', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    assert list(schedule['solar_thermal_by_zone']) == ['z', 'other']
    zonal = schedule['solar_thermal_by_zone']
    assert sum(ports['dhw']['backup_auxiliary_kwh'] for ports in zonal.values()) == pytest.approx(
        audit['method1']['annual']['backup_auxiliary_kwh'])
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Solární TV ve dvou zónách')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Rozdělení solárního systému mezi odběrné zóny' in printed
    assert 'Vratné teplo připadá zóně z' in printed
    assert ('Pro měsíce bez odběru (1)' in printed) == zero_demand

    for mutation in ('allocation', 'recipients', 'recovery_owner', *(['zero_owner'] if zero_demand else [])):
        altered = deepcopy(result)
        solar_audit = altered['actual']['solar_thermal_method1_audit']
        if mutation == 'allocation':
            altered['actual']['zones']['other']['dhw_thermal_operands']['solar_backup_store_exchange_kwh'][0] += 1.
        elif mutation == 'recipients':
            altered['project_solar_thermal_binding']['served_zone_ids'].reverse()
        elif mutation == 'recovery_owner':
            solar_audit['recoverable_heat_receiving_zone_id'] = 'other'
        else:
            solar_audit['zero_demand_flow_owner_zone_id'] = 'other'
        schedule = prepare_monthly(altered, project_name='Solární TV ve dvou zónách', identity=None)[
            'system_schedule_by_case']['actual']
        assert not schedule['monthly_solar_thermal_balance_checked'], mutation


@pytest.mark.parametrize('combined', [False, True])
def test_monthly_solar_recovery_source_and_report_bind_eq43_to_zonal_balance(combined):
    import math
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import prepare_monthly
    from test_penb_solar_thermal15316 import monthly_combined_recovered_solar_building, monthly_recovered_solar_building

    fixture = monthly_combined_recovered_solar_building if combined else monthly_recovered_solar_building
    actual = fixture(layout='PAR')
    actual['solar_thermal']['method2']['climate_basis'] = dict(
        actual['solar_thermal']['method2']['climate_basis'], sha256='a'*64)
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal'}
    basis = actual['applicability_basis']
    comparison = balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)}))
    solar = comparison.actual.solar_thermal.model_dump(mode='json')
    doc = complete(demo_document('monthly-solar-recovery'), renewables=dict(installed=True,
        produces_electricity=False, solar_thermal_monthly=solar))
    request = SimpleNamespace(revision=doc.revision, comparison=comparison)
    binding = project._require_monthly_project(doc, request)
    assert binding['recoverable_heat_basis'] == solar['recoverable_heat_basis']
    assert binding['operands_sha256'] == project.intake.digest(solar)
    altered = deepcopy(solar)
    altered['recoverable_heat_basis']['locator'] = 'Jiný podklad zpětného využití'
    with pytest.raises(ValueError, match='neodpovídá doloženému zadání'):
        project._monthly_solar_source(doc, balance.MonthlySolarDhw.model_validate(altered))

    result = balance.compare(comparison)
    if combined:
        audit = result['actual']['solar_thermal_audit']
        assert binding['registered_method2_input_sha256'] == project.intake.digest(audit['method2_source_input'])
        binding['effective_method2_input_sha256'] = project.intake.digest(audit['method2']['input'])
        assert binding['registered_method2_input_sha256'] != binding['effective_method2_input_sha256']
    result.update(project_id=doc.id, revision=doc.revision, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Zpětné využití solárních ztrát', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    gain_key = 'recoverable_solar_system_gain_kwh'
    gains = report['annual_gain_operands_by_case_and_zone']['actual']['z']
    assert gains['monthly_gain_balance_checked']
    thermal = report['monthly_thermal_balance_by_zone']['actual']['z']
    annual = math.fsum(row['recoverable_heat_kwh']
        for row in schedule['solar_thermal']['method2']['annual_by_service'].values())
    assert annual > 0.
    assert gains[gain_key] == pytest.approx(annual, abs=12e-9)
    assert thermal[6][gain_key] == 0.
    sources = report['utilized_gain_sources_by_case_and_zone']['actual']['z']
    assert all(row['reconciled'] for row in sources)
    utilized = math.fsum(row['utilized_kwh']['recovered_system_heat'] for row in sources)
    assert utilized == pytest.approx(math.fsum(row[gain_key]*row['gain_utilization'] for row in thermal))

    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Zpětné využití solárních ztrát')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    audit = schedule['solar_thermal']
    assert 'Vratné teplo solární soustavy podle rovnice 43' in printed
    values = [annual, utilized, math.fsum(audit['initial_heating_need_kwh']),
              math.fsum(audit['recalculated_heating_need_kwh'])]
    assert ' '.join(f'{value:,.1f}'.replace(',', ' ').replace('.', ',') for value in values) in printed
    if combined:
        assert 'Největší měsíční reziduum' in printed
        altered = deepcopy(result)
        altered['actual']['solar_thermal_audit']['method2_source_input']['months'][0]['outdoor_temperature_c'] += 1.
        tampered = prepare_monthly(altered, project_name='Zpětné využití solárních ztrát', identity=None)
        assert not tampered['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']
    operands = 'heating_thermal_operands' if combined else 'dhw_thermal_operands'
    result['actual']['zones']['z'][operands]['solar_recoverable_heat_kwh'][0] += 1.
    tampered = prepare_monthly(result, project_name='Zpětné využití solárních ztrát', identity=None)
    assert not tampered['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']


def test_monthly_multizone_solar_report_keeps_single_owner_and_detects_cross_zone_ports():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_multizone_solar_building

    actual = monthly_multizone_solar_building()
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal'}
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={key: dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)
               for key in actual['zones']})))
    case = result['actual']
    owner, neighbor = case['zones']['z'], case['zones']['adjacent']
    transfer = owner['monthly'][0]['interzone_transmission_kwh']
    assert transfer != 0.
    assert neighbor['monthly'][0]['interzone_transmission_kwh'] == pytest.approx(-transfer)
    assert neighbor['monthly'][0]['recoverable_dhw_internal_gain_kwh'] > 0.
    assert owner['monthly'][0]['recoverable_solar_system_gain_kwh'] > 0.
    assert 'recoverable_solar_system_gain_kwh' not in neighbor['monthly'][0]
    assert neighbor['monthly'][6]['heating_need_kwh'] > 0.
    assert owner['monthly'][6]['recoverable_solar_system_gain_kwh'] == owner['monthly'][6]['heating_need_kwh'] == 0.
    source = case['solar_thermal_audit']
    binding = dict(zone_id='z', registered_method2_input_sha256=project.intake.digest(source['method2_source_input']),
        effective_method2_input_sha256=project.intake.digest(source['method2']['input']))
    result.update(project_id='monthly-zonal-solar', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Solární soustava jedné zóny', identity=None)
    assert report['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']
    assert report['heating_flow_by_case']['actual']['annual_building_balance_checked']
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Solární soustava jedné zóny')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Vlastník solární soustavy v měsíční bilanci je zóna z.' in printed

    altered = deepcopy(case)
    wrong_zone = altered['zones']['adjacent']
    wrong_zone['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']['onsite_solar_thermal'] = 1.
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    del wrong_zone['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']['onsite_solar_thermal']
    wrong_zone['dhw_thermal_operands']['solar_auxiliary_electricity_kwh'] = [1.]*12
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    del wrong_zone['dhw_thermal_operands']['solar_auxiliary_electricity_kwh']
    wrong_zone['monthly'][0]['recoverable_solar_system_gain_kwh'] = 1.
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    assert not _monthly_system_schedule(case, dict(binding, zone_id='adjacent'))['monthly_solar_thermal_balance_checked']
    missing_audit = {key: value for key, value in case.items() if key != 'solar_thermal_audit'}
    assert not _monthly_system_schedule(missing_audit)['monthly_solar_thermal_balance_checked']


@pytest.mark.parametrize('with_recovery', [False, True])
def test_monthly_shared_solar_report_reconciles_residual_sources_and_separate_pump(with_recovery):
    import math
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_shared_recovered_solar_building, monthly_shared_solar_building

    fixture = monthly_shared_recovered_solar_building if with_recovery else monthly_shared_solar_building
    actual = fixture(layout='PAR')
    baseline = {key: value for key, value in actual.items()
                if not key.startswith('shared_') and key != 'solar_thermal'}
    baseline['independent_heating_transfer'] = actual['shared_heating_transfer']
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    case = result['actual']
    binding = dict(zone_id='z', shared_backup_source_ids=['backup'])
    if with_recovery:
        audit = case['solar_thermal_audit']
        binding.update(registered_method2_input_sha256=project.intake.digest(audit['method2_source_input']),
                       effective_method2_input_sha256=project.intake.digest(audit['method2']['input']))
        assert audit['recovery_iteration']['iterations'] > 1
        assert audit['recovery_iteration']['maximum_residual_kwh'] <= audit['recovery_iteration']['tolerance_kwh']
        assert math.fsum(audit['recalculated_heating_need_kwh']) < math.fsum(audit['initial_heating_need_kwh'])
        assert binding['registered_method2_input_sha256'] != binding['effective_method2_input_sha256']
    result.update(project_id='monthly-shared-solar', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Společná solární záloha', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    assert schedule['monthly_shared_source_balances_checked']
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Společná solární záloha')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Společná záloha vytápění a teplé vody pokrývá zbývající potřebu' in printed
    assert 'Elektřina solárního čerpadla se vykazuje jednou' in printed
    assert 'pomocnou elektřinu před rozdělením podle rovnice 30' in printed
    if with_recovery:
        assert 'Společné zdroje přebírají potřebu po uzavření bilance vratného tepla.' in printed
        assert 'Největší měsíční reziduum' in printed
        altered = deepcopy(case)
        altered['solar_thermal_audit']['recovery_iteration']['maximum_residual_kwh'] += 1.
        assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    assert not _monthly_system_schedule(case, dict(binding, shared_backup_source_ids=['wrong']))[
        'monthly_solar_thermal_balance_checked']

    altered = deepcopy(case)
    altered['shared_supply_audit']['heating_transfer_by_zone']['z']['generator_output_required_kwh'][0] += 1.
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    altered = deepcopy(case)
    altered['shared_supply_audit']['generator_output_required_kwh_by_zone_and_service']['dhw']['z'][0] += 1.
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    altered = deepcopy(case)
    for book in (altered['delivered_energy'], altered['zones']['z']['delivered_energy']):
        month = book['monthly'][0]
        month['auxiliary_kwh_by_service']['dhw'] += 1.
        month['carrier_kwh_by_service']['dhw']['electricity'] += 1.
    schedule = _monthly_system_schedule(altered, binding)
    assert not schedule['monthly_solar_thermal_balance_checked']
    assert not schedule['monthly_shared_source_balances_checked']


@pytest.mark.parametrize('scope', ['without_recovery', 'combined', 'dhw_other_heating_zone', 'dhw_owner_heating_zone'])
def test_monthly_distributed_solar_report_replays_one_system_and_validates_zonal_shares(scope):
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import (
        monthly_distributed_dhw_recovered_solar_building, monthly_distributed_recovered_solar_building,
        monthly_distributed_solar_building)

    with_recovery = scope != 'without_recovery'
    dhw_only = scope.startswith('dhw_')
    if dhw_only:
        actual = monthly_distributed_dhw_recovered_solar_building(
            layout='PAR', include_owner=scope == 'dhw_owner_heating_zone')
    else:
        fixture = monthly_distributed_recovered_solar_building if with_recovery else monthly_distributed_solar_building
        actual = fixture(layout='PAR')
    baseline = {key: value for key, value in actual.items()
                if not key.startswith('shared_') and key != 'solar_thermal'}
    baseline['independent_heating_transfer'] = actual['shared_heating_transfer']
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={key: dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)
               for key in actual['zones']})))
    case = result['actual']
    binding = dict(zone_id='z', shared_backup_source_ids=['backup'],
                   served_zone_ids=['z', 'adjacent'],
                   zonal_distribution_basis=actual['solar_thermal']['zonal_distribution_basis'])
    if with_recovery:
        audit = case['solar_thermal_audit']
        binding.update(recoverable_heat_receiving_zone_id='z',
            registered_method2_input_sha256=project.intake.digest(audit['method2_source_input']),
            effective_method2_input_sha256=project.intake.digest(audit['method2']['input']))
        if dhw_only:
            for key in ('recovery_heating_zone_ids', 'recovery_heating_basis'):
                binding[key] = actual['solar_thermal'][key]
    result.update(project_id='monthly-distributed-solar', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Solární soustava s více odběry', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    assert schedule['monthly_shared_source_balances_checked']
    by_zone = schedule['solar_thermal_by_zone']
    assert set(by_zone) == {'z', 'adjacent'}
    for key, value in by_zone['z']['dhw'].items():
        assert value == pytest.approx(2.*by_zone['adjacent']['dhw'][key])
    assert by_zone['z']['dhw']['solar_auxiliary_kwh'] > 0.
    if not with_recovery:
        assert by_zone['z']['heating'] == by_zone['adjacent']['heating']
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Solární soustava s více odběry')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    title = 'Vlastník solární soustavy je zóna z.'
    assert title in printed
    next_text = 'Potřeba rozvodu TV' if dhw_only else 'Potřeby rozvodů vytápění a TV'
    block = printed.split(title, 1)[1].split(next_text, 1)[0]
    assert 'rozděleny mezi odběrné zóny' in block
    if dhw_only:
        assert set(by_zone['adjacent']) == {'dhw'}
        assert 'adjacent' in block and 'Vytápění' not in block
    else:
        assert 'adjacent Vytápění' in block and 'adjacent Teplá voda' in block
    assert 'unserved' not in block
    if with_recovery:
        assert 'Příjemcem vratného tepla je zóna z' in printed
        if dhw_only:
            assert 'Soustava dodává solární teplo přímo do přípravy teplé vody.' in printed
            assert 'Podmínku vratného tepla určuje potřeba vytápění v zónách ' + ', '.join(
                binding['recovery_heating_zone_ids']) + '.' in printed
            assert 'Největší měsíční reziduum' not in printed
            assert all('onsite_solar_thermal' not in row['carrier_kwh_by_service']['heating']
                       for row in case['delivered_energy']['monthly'])
            assert not _monthly_system_schedule(case, dict(binding, recovery_heating_zone_ids=['unserved']))[
                'monthly_solar_thermal_balance_checked']
        else:
            assert 'Potřeba vytápění v tabulce zahrnuje všechny odběrné zóny.' in printed
            assert 'Největší měsíční reziduum' in printed
        thermal = report['monthly_thermal_balance_by_zone']['actual']
        gain = 'recoverable_solar_system_gain_kwh'
        assert thermal['z'][6]['heating_need_kwh'] == 0. and thermal['z'][6][gain] > 0.
        assert thermal['adjacent'][6]['heating_need_kwh'] > 0. and gain not in thermal['adjacent'][6]
        assert not _monthly_system_schedule(case, dict(binding, recoverable_heat_receiving_zone_id='adjacent'))[
            'monthly_solar_thermal_balance_checked']
        altered = deepcopy(case)
        altered['zones']['adjacent']['dhw_thermal_operands']['solar_recoverable_heat_kwh'] = [1.]*12
        assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
        altered = deepcopy(case)
        altered['solar_thermal_audit']['initial_heating_need_kwh_by_zone']['adjacent'][0] += 1.
        assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']

    altered = deepcopy(case)
    operands = [altered['zones'][zid]['dhw_thermal_operands'] for zid in binding['served_zone_ids']]
    field = 'solar_auxiliary_electricity_kwh'
    operands[0][field][0], operands[1][field][0] = operands[1][field][0], operands[0][field][0]
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    assert not _monthly_system_schedule(case, dict(binding, served_zone_ids=['z', 'unserved']))[
        'monthly_solar_thermal_balance_checked']


@pytest.mark.parametrize('shared', [False, True])
def test_monthly_heating_only_solar_report_separates_dhw(shared):
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_heating_only_solar_building

    actual = monthly_heating_only_solar_building(layout='PAR', shared=shared)
    baseline = {key: value for key, value in actual.items()
                if not key.startswith('shared_') and key != 'solar_thermal'}
    if shared:
        baseline['independent_heating_transfer'] = actual['shared_heating_transfer']
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    case = result['actual']
    audit = case['solar_thermal_audit']
    binding = dict(zone_id='z', services=['heating'],
                   registered_method2_input_sha256=project.intake.digest(audit['method2_source_input']),
                   effective_method2_input_sha256=project.intake.digest(audit['method2']['input']))
    if shared:
        binding['shared_backup_source_ids'] = ['backup']
    result.update(project_id='monthly-heating-only-solar', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Solární vytápění', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    assert schedule['monthly_shared_source_balances_checked']
    assert set(audit['method2']['monthly'][0]['services']) == {'heating'}
    assert all(row['carrier_kwh_by_service']['dhw']['gas'] > 0.
               and 'onsite_solar_thermal' not in row['carrier_kwh_by_service']['dhw']
               for row in case['delivered_energy']['monthly'])
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Solární vytápění')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Solární vytápění s paralelním zásobníkem' in printed
    assert 'Potřeba rozvodu vytápění se vykazuje samostatně.' in printed
    assert 'Počet iterací otopné bilance' in printed
    assert 'Společná solární soustava vytápění a teplé vody' not in printed
    assert not _monthly_system_schedule(case, dict(binding, services=['heating', 'dhw']))[
        'monthly_solar_thermal_balance_checked']
    altered = deepcopy(case)
    altered['zones']['z']['dhw_thermal_operands']['solar_output_kwh'] = [1.]*12
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']


def test_monthly_shared_solar_report_reconciles_equations_30_46_and_48():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_shared_solar_with_backup_losses_building

    actual = monthly_shared_solar_with_backup_losses_building(layout='PAR', distributed=True)
    baseline = {key: value for key, value in actual.items()
                if not key.startswith('shared_') and key != 'solar_thermal'}
    baseline['independent_heating_transfer'] = actual['shared_heating_transfer']
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={key: dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)
               for key in actual['zones']})))
    case = result['actual']
    installation = actual['solar_thermal']
    binding = dict(zone_id='z', shared_backup_source_ids=['backup'], solar_backup_eq46_source_id='backup',
                   solar_backup_eq48_source_id='backup',
                   **{key: installation[key] for key in ('served_zone_ids', 'zonal_distribution_basis',
                                                         'backup_auxiliary_basis', 'backup_thermal_loss_basis')})
    result.update(project_id='monthly-shared-solar-losses', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Společná solární záloha', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    assert schedule['monthly_shared_source_balances_checked']
    ports = schedule['solar_thermal_by_zone']
    assert ports['z']['dhw']['backup_auxiliary_kwh'] > 0.
    assert ports['adjacent']['dhw']['backup_losses_kwh'] > 0.
    assert ports['z']['dhw']['backup_auxiliary_kwh'] == pytest.approx(
        2.*ports['adjacent']['dhw']['backup_auxiliary_kwh'])
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Společná solární záloha')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Elektřina podle rovnice 46 vstupuje jednou do účtu zdroje backup' in printed
    assert 'následně se rozděluje podle rovnice 30' in printed
    assert 'Výstup záložního zdroje zahrnuje tepelné ztráty zálohy.' in printed

    assert not _monthly_system_schedule(case, dict(binding, solar_backup_eq46_source_id='wrong'))[
        'monthly_solar_thermal_balance_checked']
    doubled_auxiliary = deepcopy(case)
    owner = doubled_auxiliary['zones']['z']
    duplicated = owner['dhw_thermal_operands']['solar_backup_auxiliary_electricity_kwh'][0]
    assert duplicated > 0.
    month = owner['delivered_energy']['monthly'][0]
    month['auxiliary_kwh_by_service']['dhw'] += duplicated
    month['carrier_kwh_by_service']['dhw']['electricity'] += duplicated
    schedule = _monthly_system_schedule(doubled_auxiliary, binding)
    assert not schedule['monthly_solar_thermal_balance_checked']
    assert not schedule['monthly_shared_source_balances_checked']
    doubled_loss = deepcopy(case)
    operands = doubled_loss['zones']['z']['dhw_thermal_operands']
    operands['backup_generator_need_kwh'][0] += operands['solar_backup_thermal_loss_kwh'][0]
    assert not _monthly_system_schedule(doubled_loss, binding)['monthly_solar_thermal_balance_checked']
    conflicting_power = deepcopy(case)
    conflicting_power['shared_supply_audit']['sources'][0]['auxiliary_active_w'] = 1.
    assert not _monthly_system_schedule(conflicting_power, binding)['monthly_solar_thermal_balance_checked']
    legacy = deepcopy(case)
    legacy_shared = legacy['shared_supply_audit']
    del legacy_shared['solar_backup_eq48_source_id']
    del legacy_shared['solar_backup_thermal_loss_eq48_kwh_by_service']
    for service in legacy_shared['sources'][0]['services'].values():
        flows = service['period_flows']
        for key in ('reserved_solar_backup_loss_kwh', 'reserved_solar_backup_loss_hours', 'period_available_power_kw'):
            del flows[key]
    legacy_binding = {key: value for key, value in binding.items() if key != 'solar_backup_eq48_source_id'}
    assert _monthly_system_schedule(legacy, legacy_binding)['monthly_solar_thermal_balance_checked']
    assert not _monthly_system_schedule(legacy, binding)['monthly_solar_thermal_balance_checked']


def test_monthly_multi_source_solar_report_keeps_other_source_auxiliary_in_equation_30():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_multi_source_solar_eq46_building

    actual = monthly_multi_source_solar_eq46_building()
    baseline = {key: value for key, value in actual.items()
                if not key.startswith('shared_') and key != 'solar_thermal'}
    baseline['independent_heating_transfer'] = actual['shared_heating_transfer']
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={key: dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)
               for key in actual['zones']})))
    case = result['actual']
    binding = dict(zone_id='z', shared_backup_source_ids=['first', 'backup'],
                   solar_backup_eq46_source_id='backup',
                   backup_auxiliary_basis=actual['solar_thermal']['backup_auxiliary_basis'])
    result.update(project_id='monthly-shared-solar-two-sources', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Dva společné záložní zdroje', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked'] and schedule['monthly_shared_source_balances_checked']
    shared = case['shared_supply_audit']
    conventional, assigned = shared['sources']
    eq30 = shared['generation_auxiliary_allocation']
    first_auxiliary, assigned_auxiliary = (
        sum(source['services'][use]['period_flows']['auxiliary_kwh'][0] for use in ('heating', 'dhw'))
        for source in (conventional, assigned))
    assert first_auxiliary > 0. and assigned_auxiliary > 0.
    assert eq30['total_generation_auxiliary_kwh'][0] == pytest.approx(first_auxiliary+assigned_auxiliary)
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Dva společné záložní zdroje')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Elektřina podle rovnice 46 vstupuje jednou do účtu zdroje backup' in printed
    assert 'pomocná elektřina ostatních zdrojů' in printed

    altered = deepcopy(case)
    altered['shared_supply_audit']['sources'][0]['services']['dhw']['period_flows']['auxiliary_kwh'][0] += (
        assigned['services']['dhw']['period_flows']['auxiliary_kwh'][0])
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    altered = deepcopy(case)
    altered['shared_supply_audit']['sources'][1]['services']['dhw']['period_flows']['generator_output_kwh'][0] = 0.
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    assert not _monthly_system_schedule(case, dict(binding, solar_backup_eq46_source_id='first'))[
        'monthly_solar_thermal_balance_checked']


def test_monthly_multi_source_solar_report_verifies_eq48_loss_and_runtime_at_named_source():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_multi_source_solar_eq48_building

    actual = monthly_multi_source_solar_eq48_building()
    baseline = {key: value for key, value in actual.items()
                if not key.startswith('shared_') and key != 'solar_thermal'}
    baseline['independent_heating_transfer'] = actual['shared_heating_transfer']
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    case = result['actual']
    binding = dict(zone_id='z', shared_backup_source_ids=['backup', 'loss-owner'],
                   solar_backup_eq48_source_id='loss-owner',
                   backup_thermal_loss_basis=actual['solar_thermal']['backup_thermal_loss_basis'])
    result.update(project_id='monthly-shared-solar-loss-owner', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Dva zdroje s rezervací ztráty', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked'] and schedule['monthly_shared_source_balances_checked']
    shared = report['shared_supply_by_case']['actual']
    first, owner = shared['sources']
    flows = owner['services']['dhw']['period_flows']
    assert flows['reserved_solar_backup_loss_hours'][0] == pytest.approx(
        flows['reserved_solar_backup_loss_kwh'][0]/3.)
    assert flows['generator_output_kwh'][0] == flows['reserved_solar_backup_loss_kwh'][0] > 0.
    assert first['services']['dhw']['period_flows']['generator_output_kwh'][0] > 0.
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Dva zdroje s rezervací ztráty')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'Tepelná ztráta podle rovnice 48 je rezervována zdroji loss-owner.' in printed
    assert 'Jeho provozní doba zahrnuje čas potřebný k pokrytí této ztráty.' in printed

    altered = deepcopy(case)
    altered['shared_supply_audit']['sources'][1]['services']['dhw']['period_flows'][
        'reserved_solar_backup_loss_hours'][0] /= 2.
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    altered = deepcopy(case)
    altered['shared_supply_audit']['sources'][0]['services']['dhw']['period_flows'][
        'reserved_solar_backup_loss_kwh'] = list(flows['reserved_solar_backup_loss_kwh'])
    assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    assert not _monthly_system_schedule(case, dict(binding, solar_backup_eq48_source_id='backup'))[
        'monthly_solar_thermal_balance_checked']


def test_monthly_solar_report_checks_backup_auxiliary_and_thermal_losses_as_separate_ports():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly
    from test_penb_solar_thermal15316 import monthly_solar_with_backup_losses_building

    actual = monthly_solar_with_backup_losses_building()
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal'}
    basis = actual['applicability_basis']
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    case = result['actual']
    audit = case['solar_thermal_audit']
    binding = dict(zone_id='z', backup_auxiliary_basis=actual['solar_thermal']['backup_auxiliary_basis'],
                   backup_thermal_loss_basis=actual['solar_thermal']['backup_thermal_loss_basis'])
    result.update(project_id='monthly-solar-with-backup-losses', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        project_solar_thermal_binding=binding, generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Solární soustava se záložním zdrojem', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    months = audit['method2']['monthly']
    assert months[0]['services']['dhw']['fraction'] < .8 <= months[1]['services']['dhw']['fraction']
    assert months[0]['services']['dhw']['backup_losses_kwh'] == 30.
    assert months[1]['services']['dhw']['backup_losses_kwh'] < 30.

    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Solární soustava se záložním zdrojem')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    heading = 'Pomocná energie a tepelné ztráty záložního zdroje'
    block = printed.split(heading, 1)[1].split('Pomocná elektřina zálohy se vykazuje odděleně', 1)[0]
    assert 'Pomocná elektřina zálohy (rovnice 46)' in block and 'Tepelné ztráty zálohy (rovnice 48)' in block
    annual = audit['method2']['annual_by_service']['dhw']
    values = (annual['backup_auxiliary_kwh'], annual['backup_losses_kwh'])
    assert 'Teplá voda ' + ' '.join(f'{value:,.1f}'.replace(',', ' ').replace('.', ',') for value in values) in block
    assert 'Při solárním pokrytí pod 80 % se tyto ztráty nesnižují.' in printed
    for field in ('solar_backup_auxiliary_electricity_kwh', 'solar_backup_thermal_loss_kwh'):
        altered = deepcopy(case)
        altered['zones']['z']['dhw_thermal_operands'][field][0] += 1.
        assert not _monthly_system_schedule(altered, binding)['monthly_solar_thermal_balance_checked']
    altered_binding = deepcopy(binding)
    altered_binding['backup_thermal_loss_basis']['locator'] = 'Jiný doklad hranice tepelné ztráty'
    assert not _monthly_system_schedule(case, altered_binding)['monthly_solar_thermal_balance_checked']


@pytest.mark.parametrize('backup_pipe_factor', [0., .1])
def test_monthly_combined_solar_report_checks_both_services_and_prints_each_balance(backup_pipe_factor):
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import prepare_monthly
    from test_penb_solar_thermal15316 import monthly_combined_solar_building

    actual = monthly_combined_solar_building(layout='PAR')
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal'}
    basis = actual['applicability_basis']
    if backup_pipe_factor:
        actual['solar_thermal']['backup_pipe_loss_basis'] = basis
        actual['solar_thermal']['method2']['system']['backup_pipe_loss_factor'] = backup_pipe_factor
    result = balance.compare(balance.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    result.update(project_id='monthly-combined-solar', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        generator_ratings={'records': [], 'missing': []},
        zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
    report = prepare_monthly(result, project_name='Společná solární soustava', identity=None)
    schedule = report['system_schedule_by_case']['actual']
    assert schedule['monthly_solar_thermal_balance_checked']
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Společná solární soustava')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    title = 'Společná solární soustava vytápění a teplé vody s paralelním zásobníkem'
    assert title in printed
    block = printed.split(title, 1)[1].split('Potřeby rozvodů vytápění a TV', 1)[0]
    assert 'Výměna tepla záložní části zásobníku' in block
    for service, label in [('heating', 'Vytápění'), ('dhw', 'Teplá voda')]:
        annual = schedule['solar_thermal']['method2']['annual_by_service'][service]
        pipe_loss = annual['backup_pipe_loss_kwh']
        values = [annual['solar_output_kwh'], annual['backup_output_kwh']+pipe_loss,
                  annual['solar_auxiliary_kwh'], annual['backup_store_loss_kwh']]
        if backup_pipe_factor:
            assert 'Ztráta záložního potrubí' in block
            values.append(pipe_loss)
        expected = ' '.join(f'{value:,.1f}'.replace(',', ' ').replace('.', ',') for value in values)
        assert f'{label} {expected}' in block
    result['actual']['zones']['z']['heating_thermal_operands']['solar_output_kwh'][0] += 1.
    tampered = prepare_monthly(result, project_name='Společná solární soustava', identity=None)
    assert not tampered['system_schedule_by_case']['actual']['monthly_solar_thermal_balance_checked']
