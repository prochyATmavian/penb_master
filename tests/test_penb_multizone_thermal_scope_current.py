"""Current source preflight for the bounded two-zone D thermal proof."""
import hashlib
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import penb, penb_pipeline, penb_project_adapter, penb_workflow, store
from backend import penb_multizone_thermal_scope as scope
from backend import penb_pipeline_measures as measures
from backend.models import Document


SOURCE = (Path(__file__).resolve().parents[1] / 'artifacts'
          / 'penb-shared-floor-store-2026-10-29' / 'sourceE3-preflight001')
BASIS = dict(title='Synthetic measure source', edition='2026', sha256='0'*64, locator='page 1')


@pytest.fixture
def authored_source(monkeypatch, tmp_path):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    document_source = (SOURCE / 'prepared-source.json').read_bytes()
    assert hashlib.sha256(document_source).hexdigest() == '3a8d4ed5e732707746a283c79ff35aa1f14e22e0995a4305a09ef4671d4a3197'
    document = Document.model_validate_json(document_source)
    for asset in document.evidence:
        source = (SOURCE / 'source-files' / asset['id'] / asset['filename']).read_bytes()
        assert hashlib.sha256(source).hexdigest() == asset['sha256']
        destination = tmp_path / 'evidence' / document.id / asset['id'] / asset['filename']
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source)
    document = penb.save_inputs(document, penb.Configuration(revision=document.revision,
        engine=document.penb['engine'], goal_enabled=True,
        inputs=[penb.Input.model_validate(item) for item in document.penb['inputs']]))
    request_source = (SOURCE / 'pipeline-request.json').read_bytes()
    assert hashlib.sha256(request_source).hexdigest() == 'a07a1cadaca2267a0ca1318258163e67d43bf24e0590ea664c66b468374a94b2'
    request = penb_pipeline.Request.model_validate_json(request_source)
    return document,request


def test_current_outer_sources_and_original_document_configuration(authored_source):
    document,request=authored_source
    preflight = penb_workflow.report(document)
    cfg, matched = penb_pipeline._configuration(request, preflight)
    assert matched is True
    assert preflight['calculation']['required_timestep'] == 'hourly'
    assert scope._sources() == scope.SOURCE_PINS
    assert scope._source_configuration(document, cfg) == {
        'kind': 'exact_current_document_configuration', 'configuration_sha256': scope.digest(cfg)}
    from backend import penb_multizone_reporting, penb_project_adapter
    compiled = penb_project_adapter.compile_project(document, cfg)
    observation = penb_multizone_reporting.observe(cfg, compiled, source_document=document)
    topology = observation['two_zone_partition_topology']
    assert topology['verified'], observation['reasons']
    assert not topology['thermal_recurrence_verified']
    assert set(topology['input_sha256_by_role']) == {'actual', 'classification', 'requirement'}
    assert all(topology['prepared_sha256_by_role'].values())
    assert penb_multizone_reporting.operator_verified(observation)
    assert not observation['full_thermal_solver_verified']
    actual = compiled['actual']
    partition, *rest = actual.partitions
    changed = partition.model_copy(update={'area_m2': partition.area_m2+1.})
    altered = dict(compiled, actual=actual.model_copy(update={'partitions': [changed, *rest]}))
    rejected = penb_multizone_reporting.observe(cfg, altered, source_document=document)
    assert rejected['two_zone_partition_topology']['verified'] is False
    with pytest.raises(scope.equations.Rejected, match='configuration_differs_from_complete_document_source'):
        scope._source_configuration(document, cfg.model_copy(update={'address': 'Tampered street 11'}))
    compiled = penb_project_adapter.compile_project(document, cfg)
    stage = scope.observe_current_thermal_inputs(cfg, compiled, source_document=document)
    assert stage['applicable_roles'] == list(scope.ROLES)
    assert set(stage['hourly_solar_input_ledger_sha256']) == set(scope.ROLES)
    assert set(stage['topology_by_role']) == set(scope.ROLES)
    assert stage['independent_topology_and_solar_input_checks_passed'] is True
    assert not any(stage[k] for k in ('historic_C5_acceptance_used', 'thermal_results_verified',
                                    'verified', 'can_issue'))


def _annual_result_cases(cfg, compiled):
    from backend import penb_assessment_calc as calculation

    plan=calculation.reference_plan(compiled,cfg)
    references=scope.penb_reference_calculation.build_references(compiled,cfg,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    cases={'actual':calculation.coupled_systems(compiled['actual'],compiled['services'],cfg)}
    for purpose,reference in references.items():
        assert reference is not None
        cases[scope.solar.ROLE[purpose]]=calculation.coupled_systems(
            reference['case'],compiled['services'],cfg,is_reference=True,reference_purpose=purpose)
    return cases


@pytest.mark.parametrize('with_battery', [False, True])
def test_current_shared_store_annual_thermal_proof(authored_source, with_battery):
    from backend import penb_legacy_scope_preservation as legacy

    document,request=authored_source
    if with_battery:
        from test_penb_battery_book import spec
        renewables = deepcopy(penb.input_map(document)['renewables'])
        renewables['value']['calculation']['pv']['battery_subsystem'] = spec().model_dump(mode='json')
        document = penb.save_inputs(document, penb.Configuration(revision=document.revision,
            engine=document.penb['engine'], goal_enabled=True, inputs=[penb.Input.model_validate(renewables)]))
        request = request.model_copy(update={'configuration': None})
    cfg,matched=penb_pipeline._configuration(request,penb_workflow.report(document))
    assert matched
    assert (cfg.pv.battery_subsystem is not None) == with_battery
    compiled=penb_project_adapter.compile_project(document,cfg)
    cases=_annual_result_cases(cfg,compiled)
    actual=cases['actual']
    owner=cfg.pv.thermal_preheater.zone_id
    returned=actual['systems']['recoverable_zone_kwh']
    other,=set(returned)-{owner}
    assert min(returned[owner]) < 0 < max(returned[owner])
    assert all(value==0 for value in returned[other])
    assert all(value==0 for value in actual['applied_recoveries_kwh'][other])
    for role in ('reference','reference_requirement'):
        assert 'photovoltaic_thermal_store' not in cases[role]['systems']
        assert 'photovoltaic_battery_subsystem' not in cases[role]['systems']
        assert all(value==0 for values in cases[role]['systems']['recoverable_zone_kwh'].values()
            for value in values)

    report={'components':[{'id':key,'status':'method_evidence_missing'}
        for key in (*scope.UPDATED_COMPONENT_IDS,*scope.C5_COMPONENT_IDS,'shared_heating_dhw_supply')]}
    reviewed=legacy._review_multizone_thermal(report,cfg,compiled,cases,document)
    result=reviewed['multizone_thermal_runtime']
    assert result['status']==scope.PASS, result
    assert not result['can_issue']
    assert set(result['observations_by_role'])==set(scope.ROLES)
    status={row['id']:row['status'] for row in reviewed['components']}
    assert {key for key,value in status.items() if value==scope.PASS}==set(
        (*scope.UPDATED_COMPONENT_IDS,'solar','reference_shading'))
    assert status['solar_obstacle_operator_definition']=='not_applicable'
    assert {row['id'] for row in legacy._merge_gaps(report['components'],reviewed)}=={'shared_heating_dhw_supply'}
    solar_review=reviewed['current_C5a_acceptance']
    assert solar_review['accepted_scope_sha256']!=result['accepted_scope_sha256']
    assert set(solar_review['result_ledgers'])==set(scope.ROLES)
    assert not solar_review['detailed_C5b_operator_accepted']
    assert reviewed['solar_acceptance']['heat_results_checked']
    assert reviewed['solar_acceptance']['observations_by_role']==solar_review['result_ledgers']
    assert not result['current_thermal_input_observation']['zero_room_recovery_scope']
    if with_battery:
        assert actual['systems']['photovoltaic_battery_subsystem']['calculation']['annual_battery_loss_kwh'] > 0.

    hour=next(i for i,value in enumerate(returned[owner]) if value<0)
    wrong_return={zone:list(values) for zone,values in returned.items()}
    wrong_return[owner][hour],wrong_return[other][hour]=0.,returned[owner][hour]
    wrong_actual=dict(actual,systems=dict(actual['systems'],recoverable_zone_kwh=wrong_return))
    rejected=scope.evaluate(cfg,compiled,source_document=document,
        system_cases=dict(cases,actual=wrong_actual))
    assert rejected['status']!=scope.PASS
    assert not rejected['thermal_results_verified']
    assert rejected['current_thermal_input_observation']['reason']


def test_current_zero_recovery_annual_thermal_proof(authored_source):
    original,request=authored_source
    doc=original.model_copy(deep=True)
    changed_keys={'heating','dhw','renewables'}
    indexes={n for n,row in enumerate(doc.penb['inputs']) if row['key'] in changed_keys}
    excluded={row['id'] for row in doc.source_data['facts'] if any(
        (t.startswith('/penb/inputs/') and int(t.split('/')[3]) in indexes)
        or t.endswith('/calculation/document_data') for t in row['targets'])}
    doc.source_data['facts']=[r for r in doc.source_data['facts'] if r['id'] not in excluded]
    for page in doc.source_data['pages']:
        page['fact_ids']=[ident for ident in page['fact_ids'] if ident not in excluded]
    replacements=[]
    for row in doc.penb['inputs']:
        key=row['key']
        if key not in changed_keys|{'identity'}:
            continue
        value=deepcopy(row['value'])
        if key=='heating':
            plant=value['calculation']['heating']
            plant.update(performance=.95,recoverable_distribution_fraction=0.)
            plant['auxiliary_input']=None
            value['calculation']={'heating':plant}
            value['generators']=[dict(id='authored-independent-H',fuel='gas',efficiency=.95,
                nominal_output_kw=30,services=['heating'])]
        elif key=='dhw':
            water=value['calculation']['hot_water']
            water['recoverable_loss_fraction']=0.
            water['generator'].update(performance=.95,auxiliary_input=None)
            value['calculation']={'hot_water':water}
        elif key=='renewables':
            pv=value['calculation']['pv']
            pv.update(capacity_kwp=0.,thermal_preheater=None,normative_production=None,accounting_evidence=None)
            value=dict(installed=False,produces_electricity=False,calculation={'pv':pv})
        else:
            value['calculation']['document_data']['equipment_metadata']=None
        replacements.append(penb.Input.model_validate(dict(row,value=value,
            source_refs=row['source_refs'] if key=='identity' else [],basis='user',
            source_note='Independent authored zero recovery for the synthetic C5 recurrence regression.')))
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,
        engine=doc.penb['engine'],goal_enabled=True,inputs=replacements))
    preflight=penb_workflow.report(doc)
    assert preflight['calculation']['ready_for_working_preview'], '\n'.join(
        r['reason'] for r in preflight['building_inputs']['conflicts'])
    cfg,matched=penb_pipeline._configuration(request.model_copy(update={'configuration':None}),preflight)
    assert matched
    compiled=penb_project_adapter.compile_project(doc,cfg)
    result_cases=_annual_result_cases(cfg,compiled)
    result=scope.evaluate(cfg,compiled,source_document=doc,system_cases=result_cases)
    assert result['status']==scope.PASS, result['reasons']
    assert result['thermal_results_verified'] and not result['current_thermal_input_observation']['historic_C5_acceptance_used']
    assert set(result['observations_by_role']) == set(scope.ROLES)
    assert not result['reasons'] and result['historic_C5_rejection']
    assert not result['can_issue']
    with pytest.raises(scope.equations.Rejected,match='exact_current_result_role_set'):
        scope.observe_current_thermal_inputs(cfg,compiled,source_document=doc,
            system_cases={k:v for k,v in result_cases.items() if k!='reference_requirement'})
    altered=deepcopy(result_cases['actual'])
    first=next(iter(altered['thermal']['hourly'][0]['zones'].values()))
    first['air_temperature_c']+=1.
    with pytest.raises(scope.equations.Rejected,match='fresh_physical_solution_comparison_failed'):
        scope.observe_current_thermal_inputs(cfg,compiled,source_document=doc,
            system_cases={**result_cases,'actual':altered})


def test_outer_rejects_a_changed_workflow_source(monkeypatch, tmp_path):
    changed = tmp_path / 'penb_workflow.py'
    changed.write_bytes(Path(penb_workflow.__file__).read_bytes() + b'\n')
    monkeypatch.setattr(penb_workflow, '__file__', str(changed))
    with pytest.raises(scope.equations.Rejected, match='penb_workflow.py'):
        scope._sources()


@pytest.mark.parametrize('path', [
    'detailed_thermal_bridges',
    'detailed_thermal_bridges.connections',
    'zones.a.lighting_regions',
    'zones.a.lighting_regions.north',
])
def test_current_package_parser_does_not_widen_thermal_proof(path, monkeypatch):
    package = measures.Package.model_validate(dict(id='added', source_basis=BASIS,
        changes=[dict(id='delta', title='Source change', source_basis=BASIS, path=path, value={})],
        measures=[dict(id='delta', description='Synthetic current-only measure.', technical_feasibility_basis=BASIS)],
        indoor_environment_and_cost_effectiveness_basis=BASIS))
    monkeypatch.setattr(scope, '_registered_package', lambda *_: (
        SimpleNamespace(stage='whole_package'), package, {}, '', {}))
    with pytest.raises(scope.equations.Rejected, match='variant_uses_unreviewed_thermal_proof_extension'):
        scope._registered_variant(None, None, None, None)


def test_registered_solar_design_is_not_a_thermal_variant_operand(monkeypatch):
    from test_penb_solar_thermal_hourly import spec

    package = measures.Package.model_validate(dict(id='mixed', source_basis=BASIS,
        changes=[dict(id='wall', title='Source change', source_basis=BASIS,
            path='constructions.wall.u_w_m2k', value=.2)],
        measures=[dict(id=ident, description='Synthetic documented measure.', technical_feasibility_basis=BASIS)
            for ident in ('wall','solar')],
        included_alternative_ids=['solar'], alternative_measure_ids={'solar':['solar']},
        solar_designs={'solar':dict(assessment_id='solar', source_basis=BASIS,
            physical_input_sha256='1'*64, services_sha256='2'*64,
            after_solar_thermal=spec(serve_dhw=False).model_dump(mode='json'))},
        indoor_environment_and_cost_effectiveness_basis=BASIS))
    before = scope.effective_package(package, 'before_alternatives')
    assert not before.solar_designs and [change.id for change in before.changes] == ['wall']
    monkeypatch.setattr(scope, '_registered_package', lambda *_: (
        SimpleNamespace(stage='whole_package'), package, {}, '', {}))
    with pytest.raises(scope.equations.Rejected, match='variant_uses_unreviewed_thermal_proof_extension'):
        scope._registered_variant(None, None, None, None)
