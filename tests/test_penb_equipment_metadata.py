"""Documentary G bindings and calculation independence, not method acceptance."""
from copy import deepcopy

import pytest

from backend import penb_equipment_metadata as equipment, penb_protocol_acceptance as protocol
from backend.penb_assessment_models import Assessment
from backend.penb_document import DocumentData
from backend.models import demo_document
from penb_examples import candidate
from test_epb_building import BASIS
from test_penb_document_data import metadata as document_fields
from test_penb_protocol_acceptance import result as energy_result
from test_penb_shared_supply import configuration as shared_configuration


def configuration():
    cfg=candidate(demo_document('documentary-G'))
    cfg.energy_reference_area_m2=90
    raw=cfg.model_dump(mode='json')
    raw['document_data']=document_fields(list(cfg.zones))
    return raw


def generator(branch='heating', **changes):
    return dict(dict(branch=branch,kind='boiler',carrier='gas',nominal_output_kw=8.,source_basis=BASIS),**changes)


def put(cfg, **records):
    cfg['document_data']['equipment_metadata']=records
    return cfg


def validate(cfg):
    return Assessment.model_validate(cfg)


def report(cfg):
    data=energy_result()
    data['configuration']=cfg
    s=data['cases']['actual']['systems']
    s['zones']={z:dict(heating_generator_input_kwh=100,dhw_generator_input_kwh=50) for z in cfg['zones']}
    data['cases']['actual']['thermal'].update(annual_cooling_need_kwh=0)
    return data


def light(**changes):
    return dict(dict(active_choice='legacy_constant',installed_input_kw=2.,light_source_type='LED / synthetic installation',
                average_required_illuminance_lx=500.,source_basis=BASIS),**changes)


def complete(cfg):
    records=dict(generators=[generator(),generator('hot_water.generator',nominal_output_kw=6.)],
                 lighting={z:light() for z in cfg['zones']})
    return put(cfg,**records)


def test_missing_and_partial_documentary_values_remain_missing_not_zero():
    cfg=configuration();base=protocol.systems_table(report(cfg))
    assert base['services'][0]['nominal_output_kw'] is None
    assert not base['complete_metadata_scope'] and not base['complete_row_data']
    z=next(iter(cfg['zones']))
    put(cfg,lighting={z:dict(active_choice='legacy_constant',installed_input_kw=2.,source_basis=BASIS)})
    row=protocol.lighting_rows(report(cfg))[0]
    assert row['installed_input_kw']==2 and row['light_source_type'] is None
    assert row['average_required_illuminance_lx'] is None
    assert row['missing_fields']==['light_source_type','average_required_illuminance_lx']


def test_complete_simple_metadata_maps_without_mutating_or_accepting_methods():
    cfg=complete(configuration());validate(cfg);source=report(cfg);original=deepcopy(source)
    table=protocol.systems_table(source)
    assert table['complete_metadata_scope'] and table['complete_row_data']
    assert [r['nominal_output_kw'] for r in table['equipment_sources']]==[8,6]
    assert table['lighting'][0]['average_required_illuminance_lx']==500
    assert not table['reporting_metadata_changes_energy_calculation']
    assert not table['measurement_assumed'] and not table['calculation_methods_accepted'] and not table['can_issue']
    assert table['not_compared_to_model_full_load_where_unknown']
    assert source==original


def test_optional_lighting_nameplate_power_does_not_become_a_statutory_completion_blocker():
    cfg=complete(configuration())
    for record in cfg['document_data']['equipment_metadata']['lighting'].values():del record['installed_input_kw']
    validate(cfg);table=protocol.systems_table(report(cfg))
    assert table['complete_metadata_scope'] and table['complete_row_data']
    row=table['lighting'][0]
    assert row['installed_input_kw'] is None and row['missing_fields']==[]
    assert row['optional_reporting_fields']['installed_input_kw']==dict(required_by_reviewed_G_template=False,available=False)


def test_explicitly_disabled_lighting_needs_no_invented_lamp_metadata():
    cfg=complete(configuration());z=next(iter(cfg['zones']))
    cfg['zones'][z]['lighting_w_m2_lx']=0
    del cfg['document_data']['equipment_metadata']['lighting'][z]
    validate(cfg);table=protocol.systems_table(report(cfg))
    row=next(r for r in table['lighting'] if r['zone_id']==z)
    assert not row['present'] and row['missing_fields']==[] and row['light_source_type'] is None
    assert row['not_applicable_reason'] and table['complete_row_data']


@pytest.mark.parametrize('record',[
    dict(branch='heating_supply',source_id='removed'),
    dict(branch='heating',source_id='unexpected'),
    dict(branch='hot_water.generator',kind='heat_pump',carrier='electricity'),
    dict(branch='heating',carrier='wood'),
    dict(branch='cooling',kind='cooling',carrier='electricity'),
])
def test_stale_branch_id_or_incompatible_identity_cannot_attach_to_another_service(record):
    cfg=configuration();r=generator();r.update(record);put(cfg,generators=[r])
    with pytest.raises(ValueError):validate(cfg)
    with pytest.raises(ValueError):protocol.systems_table(report(cfg))


def test_disabled_heating_dhw_ventilation_and_lighting_reject_orphan_records():
    cfg=configuration();cfg['heating']['kind']='none';put(cfg,generators=[generator()])
    with pytest.raises(ValueError):validate(cfg)
    cfg=configuration();cfg['hot_water']['enabled']=False;put(cfg,generators=[generator('hot_water.generator')])
    with pytest.raises(ValueError):validate(cfg)
    cfg=configuration();z=next(iter(cfg['zones']));put(cfg,ventilation={z:dict(nominal_flow_m3_h=200.,source_basis=BASIS)})
    with pytest.raises(ValueError):validate(cfg)
    cfg=configuration();cfg['zones'][z]['lighting_w_m2_lx']=0;put(cfg,lighting={z:light()})
    with pytest.raises(ValueError):validate(cfg)


def test_typed_records_require_evidence_real_positive_values_and_no_duplicate_bindings():
    for field,value in [('nominal_output_kw',True),('nominal_output_kw',float('nan')),('nominal_output_kw',0),('source_basis',None)]:
        r=generator();r[field]=value
        with pytest.raises(ValueError):equipment.GeneratorMetadata.model_validate(r)
    with pytest.raises(ValueError):equipment.EquipmentMetadata(generators=[generator(),generator()])
    with pytest.raises(ValueError):equipment.LightingMetadata(active_choice='legacy_constant',source_basis=BASIS)
    with pytest.raises(ValueError):equipment.LightingMetadata(active_choice='legacy_constant',light_source_type=' ',source_basis=BASIS)


def test_ventilation_metadata_preserves_nominal_vs_profile_separation_and_unknown_zones_fail():
    cfg=configuration();z=next(iter(cfg['zones']));cfg['zones'][z]['mechanical_ventilation']=True
    put(cfg,ventilation={z:dict(nominal_flow_m3_h=333.,source_basis=BASIS)})
    validate(cfg);row=protocol.systems_table(report(cfg))['ventilation'][0]
    assert row['nominal_flow_m3_h']==333 and row['missing_fields']==[]
    assert row['equipment_source_basis']==BASIS
    for family,value in [('ventilation',dict(nominal_flow_m3_h=1.,source_basis=BASIS)),('lighting',light())]:
        bad=configuration();put(bad,**{family:{'deleted-zone':value}})
        with pytest.raises(ValueError):validate(bad)


def test_multi_source_records_are_individual_and_available_output_is_not_nameplate():
    cfg=configuration();source=dict(id='primary',source_basis=BASIS,dedicated_to_heating=True,kind='boiler',carrier='gas',
        performance=.9,performance_basis='net_calorific_value',available_power_kw=3.,auxiliary_active_w=0,
        auxiliary_operation='continuous_modulation_when_supplying')
    backup={**source,'id':'backup','available_power_kw':2.}
    cfg['heating_supply']=dict(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source,backup])
    put(cfg,generators=[generator('heating_supply',source_id='primary'),generator('heating_supply',source_id='backup',nominal_output_kw=6.)])
    validate(cfg);data=report(cfg);data['cases']['actual']['systems']['heating_source_dispatch']={'sources':[]}
    table=protocol.systems_table(data);h=table['services'][0]
    assert h['nominal_output_kw'] is None and h['nominal_output_origin']=='individual_unsummed_sources'
    assert h['equipment_binding_ids']==['heating_supply:primary','heating_supply:backup']
    assert h['missing_fields']==[]
    assert [r['nominal_output_kw'] for r in table['equipment_sources'][:2]]==[8,6]
    assert all(not r['nameplate_compared_to_available_power'] for r in table['equipment_sources'])
    put(cfg,generators=[generator()])
    with pytest.raises(ValueError):validate(cfg)  # unused legacy aggregate is not the active plant


def test_shared_source_is_one_record_with_two_service_contexts_not_two_powers():
    cfg=configuration();cfg['shared_heating_dhw_supply']=shared_configuration().model_dump(mode='json')
    for g in [cfg['heating'],cfg['hot_water']['generator']]:g.update(performance=1,auxiliary_active_w=0)
    record=generator('shared_heating_dhw_supply',source_id='common');record.update(kind='heat_pump',carrier='electricity')
    put(cfg,generators=[record]);validate(cfg)
    table=protocol.systems_table(report(cfg))
    assert len(table['equipment_sources'])==1
    r=table['equipment_sources'][0]
    assert r['services']==['heating','dhw'] and r['shared_between_services']
    assert r['generation_factors']==dict(heating=4,dhw=2)
    assert table['services'][0]['equipment_binding_ids']==table['services'][1]['equipment_binding_ids']
    assert table['services'][0]['nominal_output_kw']==table['services'][1]['nominal_output_kw']==8
    assert table['services'][0]['kind']=='heat_pump'
    assert table['services'][0]['generation_factor']==4 and table['services'][1]['generation_factor']==2
    put(cfg,generators=[generator('heating')])
    with pytest.raises(ValueError):validate(cfg)


def test_dedicated_dhw_id_does_not_acquire_heating_service_and_duplicate_raw_ids_fail():
    cfg=configuration();s=shared_configuration().model_dump(mode='json');s['sources'][0].update(heating_available_kw=0,standby_heating_fraction=0)
    cfg['dedicated_dhw_supply']=s;cfg['hot_water']['generator'].update(performance=1,auxiliary_active_w=0)
    r=generator('dedicated_dhw_supply',source_id='common');r.update(kind='heat_pump',carrier='electricity')
    put(cfg,generators=[r]);validate(cfg)
    rows=protocol.systems_table(report(cfg))['equipment_sources']
    assert rows[1]['services']==['dhw']
    r['branch']='heating_supply'
    with pytest.raises(ValueError):validate(cfg)
    # Raw serialized replay is validated too, even before the full Assessment
    # model can reject a source cloned into two independently operated lists.
    hs=dict(id='common',kind='boiler',carrier='gas',performance=.9)
    cfg['heating_supply']={'sources':[hs]};put(cfg,generators=[generator('heating_supply',source_id='common')])
    with pytest.raises(ValueError,match='Stejné source_id'):equipment.validate_against_configuration(cfg['document_data'],cfg)


def test_cooling_record_keeps_its_eer_and_cannot_borrow_dhw_dispatch():
    cfg=configuration();next(iter(cfg['zones'].values()))['cooling_enabled']=True
    r=generator('cooling');r.update(kind='cooling',carrier='electricity')
    put(cfg,generators=[r]);validate(cfg);data=report(cfg)
    data['cases']['actual']['systems']['dhw_source_dispatch']={'sources':[{'id':'other-service'}]}
    cooling=protocol.systems_table(data)['services'][2]
    assert cooling['generation_factor']==cfg['cooling_eer'] and cooling['source_dispatch'] is None
    assert cooling['equipment_binding_ids']==['cooling']


def test_lighting_choice_cannot_revive_ignored_legacy_inputs_or_impose_average_lux():
    from backend import penb_lighting
    cfg=configuration();z=next(iter(cfg['zones']))
    cfg['zones'][z]['lighting_hourly']=penb_lighting.ProjectLighting.model_validate(dict(parameters=dict(source_basis=BASIS,
        specific_power_w_m2_lx=.032,light_source_factor=1.1,maintenance_factor=.9,
        constant_illuminance_factor=.95,occupancy_control_factor=.9,occupancy_dependency='standard_piecewise',
        daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0.,emergency_charging_power_w=0.),
        daylight_basis=BASIS,unshaded_daylight_factor_percent=2.,shading_multiplier=.5,
        absence_method='profile_occupancy')).model_dump(mode='json')
    put(cfg,lighting={z:light()})
    with pytest.raises(ValueError):validate(cfg)
    cfg['document_data']['equipment_metadata']['lighting'][z]['active_choice']='explicit_hourly';validate(cfg)
    row=protocol.lighting_rows(report(cfg))[0]
    assert row['lighting_w_m2_lx']==.032 and row['installed_input_kw']==2
    assert row['average_required_illuminance_lx']==500 and not row['metadata_changes_lighting_calculation']
    assert row['average_required_illuminance_origin']=='explicit_documentary_value'
    cfg['zones'][z].update(lighting_w_m2_lx=.8,lighting_source_factor=8.,lighting_daylight_factor=.4)
    changed=protocol.lighting_rows(report(cfg))[0]
    assert {k:v for k,v in row.items() if k!='ignored_legacy_inputs'}=={k:v for k,v in changed.items() if k!='ignored_legacy_inputs'}


def test_documentary_change_leaves_system_calculation_and_compiled_physical_operands_identical():
    from backend import penb_systems
    from backend.penb_project_adapter import compile_project
    from test_penb_assessment import service_fixture
    cfg,services,thermal=service_fixture()
    before=penb_systems.calculate(thermal,services,cfg)
    cfg.document_data=DocumentData.model_validate(put(configuration(),generators=[
        dict(branch='heating',kind='heat_pump',carrier='electricity',nominal_output_kw=999.,source_basis=BASIS)])['document_data'])
    after=penb_systems.calculate(thermal,services,cfg)
    assert after==before
    doc=demo_document('documentary-only-operands');base=configuration();original=validate(base)
    with_metadata=validate(complete(deepcopy(base)))
    a=compile_project(doc,original)['actual'].model_dump(mode='json')
    b=compile_project(doc,with_metadata)['actual'].model_dump(mode='json')
    def physical(value):
        if isinstance(value,dict):return {k:physical(v) for k,v in value.items() if k!='source_basis'}
        if isinstance(value,list):return [physical(v) for v in value]
        return value
    # Working input provenance hashes can change. Physical coefficients,
    # schedules and all thermal operands must not.
    assert physical(a)==physical(b)


def test_schema_exposes_optional_documentary_contract_without_acceptance_switch():
    schema=Assessment.model_json_schema();data=schema['$defs']['DocumentData']['properties']
    assert 'equipment_metadata' in data
    assert schema['$defs']['GeneratorMetadata']['properties']['nominal_output_kw']['exclusiveMinimum']==0
    assert 'can_issue' not in schema['$defs']['EquipmentMetadata']['properties']


def test_existing_exact_boiler_nameplate_is_reused_with_its_own_source_basis_not_fitted():
    from test_penb_boiler import source,profile
    cfg=complete(configuration());z=next(iter(cfg['zones']))
    s=source(profile(z)).model_dump(mode='json')
    cfg['heating_supply']=dict(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[s])
    cfg['document_data']['equipment_metadata']['generators']=[generator('hot_water.generator',nominal_output_kw=6.)]
    validate(cfg);data=report(cfg)
    data['cases']['actual']['systems']['heating_source_dispatch']={'sources':[{'id':'boiler'}]}
    table=protocol.systems_table(data);r=table['equipment_sources'][0]
    assert r['nominal_output_kw']==10 and r['nominal_output_origin']=='existing_explicit_model_nameplate'
    assert r['source_basis']==s['boiler_profile']['equipment']['source_basis']
    assert r['nominal_output_source_path']=='heating_supply.sources[boiler].boiler_profile.equipment.nominal_output_kw'
    assert table['complete_metadata_scope']  # All required documentary values exist.
    assert not table['complete_row_data']   # No invented scalar for a varying boiler profile.
    assert table['services'][0]['missing_fields']==['generation_factor']


def test_reported_nameplate_conflict_with_known_model_nameplate_is_rejected():
    from test_penb_boiler import source,profile
    cfg=configuration();s=source(profile(next(iter(cfg['zones'])))).model_dump(mode='json')
    cfg['heating_supply']=dict(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[s])
    put(cfg,generators=[generator('heating_supply',source_id='boiler')])  #8 conflicts with explicit10; not available power.
    with pytest.raises(ValueError,match='odporuje explicitnímu'):validate(cfg)
    cfg['document_data']['equipment_metadata']['generators'][0]['nominal_output_kw']=10.
    validate(cfg);r=protocol.systems_table(report(cfg))['equipment_sources'][0]
    assert r['known_model_nameplate_consistency_checked']
    assert r['nominal_output_origin']=='explicit_documentary_record'


def test_protocol_prepare_G_completion_uses_the_real_mapper_without_accepting_the_calculation(monkeypatch):
    from backend import penb_document
    monkeypatch.setattr(penb_document,'enex_status',lambda:dict(can_submit=False))
    cfg=configuration();data=report(cfg)
    data['energy_reference_area_m2']=90.
    data['envelope_actual']=dict(area_m2=231.8)
    before=penb_document.prepare(data,validate(cfg))
    assert not next(r for r in before['sections'] if r['id']=='G')['data_available']
    complete(cfg)
    for record in cfg['document_data']['equipment_metadata']['lighting'].values():del record['installed_input_kw']
    after=penb_document.prepare(data,validate(cfg))
    assert next(r for r in after['sections'] if r['id']=='G')['data_available']
    assert not next(r for r in after['sections'] if r['id']=='G')['calculation_validated']
    assert not after['can_issue'] and not after['can_generate_complete_unsigned_penb']


def seasonal_report_configuration():
    from test_penb_heat_pump_seasonal_integration import seasonal
    cfg=complete(configuration());profile=seasonal(3.82,3.15).model_dump(mode='json')
    for g in [cfg['heating'],cfg['hot_water']['generator']]:
        g.update(kind='heat_pump',carrier='electricity',performance=1,seasonal_heat_pump=profile)
    for record in cfg['document_data']['equipment_metadata']['generators']:
        record.update(kind='heat_pump',carrier='electricity')
    validate(cfg)
    return cfg


def test_aggregate_seasonal_profile_is_reported_without_optional_result_audit():
    source=report(seasonal_report_configuration());original=deepcopy(source)
    table=protocol.systems_table(source)
    assert [r['generation_factor'] for r in table['services'][:2]]==[3.82,3.15]
    assert all(r['generation_factor_origin']=='source_bound_seasonal_heat_pump_configuration' for r in table['services'][:2])
    assert all(r['seasonal_factor_audit_consistency']=='absent_configuration_factor_retained' for r in table['services'][:2])
    assert table['complete_row_data'] and source==original


def test_corrupted_seasonal_audit_is_rejected_and_unrelated_boiler_audit_cannot_supply_a_factor():
    source=report(seasonal_report_configuration())
    source['cases']['actual']['systems']['seasonal_heat_pump_audit']={
        'heating':dict(seasonal_operating_factor=9.),'dhw':dict(seasonal_operating_factor=8.)}
    with pytest.raises(ValueError,match='nesouhlasí s aktivním doloženým profilem'):protocol.systems_table(source)
    source['cases']['actual']['systems']['seasonal_heat_pump_audit']={
        'heating':dict(seasonal_operating_factor=3.82),'dhw':dict(seasonal_operating_factor=3.15)}
    table=protocol.systems_table(source)
    assert all(r['seasonal_factor_audit_consistency']=='matches_active_configuration' for r in table['services'][:2])
    boiler=report(complete(configuration()))
    boiler['cases']['actual']['systems']['seasonal_heat_pump_audit']={
        'heating':dict(seasonal_operating_factor=9.),'dhw':dict(seasonal_operating_factor=8.)}
    table=protocol.systems_table(boiler)
    assert [r['generation_factor'] for r in table['services'][:2]]==[
        boiler['configuration']['heating']['performance'],boiler['configuration']['hot_water']['generator']['performance']]
    assert all(r['generation_factor_origin']=='declared_aggregate_generator_input' for r in table['services'][:2])


def test_replacement_variant_keeps_only_applicable_installed_nameplates():
    from backend import penb_pipeline_measures as measures
    installed = validate(complete(configuration()))
    zone = next(iter(installed.zones))
    values = {'heating.kind': 'resistance', 'heating.carrier': 'electricity', 'heating.performance': 1.,
              'zones.'+zone+'.lighting_w_m2_lx': installed.zones[zone].lighting_w_m2_lx*.5}
    package = measures.Package.model_validate(dict(id='replacement', source_basis=BASIS,
        changes=[dict(id='replace', title='Replacement equipment', source_basis=BASIS, path=k, value=v) for k,v in values.items()],
        measures=[dict(id='replace', description='Proposed replacement equipment.',technical_feasibility_basis=BASIS)],
        indoor_environment_and_cost_effectiveness_basis=BASIS))
    proposed = measures.apply(installed, package)
    assert [r.branch for r in proposed.document_data.equipment_metadata.generators] == ['hot_water.generator']
    assert zone not in proposed.document_data.equipment_metadata.lighting
    assert zone in installed.document_data.equipment_metadata.lighting
    assert installed.document_data.equipment_metadata.generators[0].branch == 'heating'
