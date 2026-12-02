"""Actual source-preserving optimistic API preparation of three central branches."""
from copy import deepcopy
from backend import penb,penb_workflow,penb_project_adapter
from backend import penb_active_intake as intake,penb_active_central_ahu as central,penb_active_moisture_network as moisture
from test_penb_active_intake import context,_diff
from test_penb_active_ahu_annual import profile,basis
from test_penb_active_combinations import source as old_source


def test_api_retains_the_whole_central_device_and_every_real_room_source(context):
    doc,body,_,client=context;records=penb.input_map(doc)
    zones=deepcopy(records['zones']);vent=deepcopy(records['ventilation'])
    for row in zones['value']['calculation']['zones'].values():
        row.update(mechanical_ventilation=True,heat_recovery_efficiency=0.,fan_count=2)
    vent['value'].update(mode='mechanical',details='Authored three actual rooms on ONE central all-outdoor unit.')
    draft=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[zones,vent]))
    cfg=penb_workflow.configuration(draft);compiled=penb_project_adapter.compile_project(draft,cfg)
    ids=list(compiled['services']['zones']);assert len(ids)==3
    p=profile(compiled['actual'],compiled['services']).model_dump(mode='json');template=deepcopy(p['zones'][0]);p['zones']=[]
    for zid in ids:
        z=deepcopy(template);z.update(zone_id=zid,flow_scope=central.BRANCH,
            air_volume_m3=compiled['services']['zones'][zid]['volume_m3'],sensible_recovery_efficiency=0.,
            unrecovered_flow_m3_h=[cfg.zones[zid].infiltration_air_changes*compiled['services']['zones'][zid]['volume_m3']]*8760)
        if zid!=ids[0]:z.update(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None,auxiliary_electricity_kwh=[0.]*8760)
        p['zones'].append(z)
    p.update(physical_input_sha256='a'*64,services_sha256='b'*64,
        moisture_network=dict(method=moisture.METHOD,source_basis=basis('real-water-network'),adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=[]),
        central_groups=[dict(method=central.METHOD,physical_device_id='single-central-device',source_basis=basis('one-physical-device'),room_ids=ids,
            equipment_owner_room_id=ids[0],flow_boundary='balanced_all_outdoor_tight_ducts_zero_exchange',flow_boundary_basis=basis('tight-real-ducts'),
            return_mixing='current_air_temperature_previous_actual_water_flow_weighted',return_mixing_basis=basis('return-mixing'),
            humidity_control='intersection_of_served_room_supply_limits',humidity_control_basis=basis('common-controller'),
            auxiliary_allocation='actual_supply_flow_fraction_zero_flow_standby_to_equipment_owner',auxiliary_allocation_basis=basis('one-energy-book'))])
    ref=deepcopy(p);ref['role']='classification'
    for z in ref['zones']:
        z.update(moisture_recovery_efficiency=.2 if z['zone_id']==ids[0]else 0.,
            reference_annual_heating_recovery_efficiency=0.,reference_annual_moisture_recovery_efficiency=.2,
            reference_recovery_parameter_basis=basis('independent-residential-national-reference'),
            reference_hourly_recovery_method_basis=basis('source-declared-own-hourly-reference-method-not-approved'))
    _,_,original=old_source(dhw=False,infiltration=0.)
    coils=[original.coil_supplies['actual'][0].model_copy(update={'zone_id':zid}).model_dump(mode='json')for zid in ids]
    vent['source_refs']=[dict(asset_id='active-original',page=1)]
    vent['value']['pipeline_systems']=dict(ahu={'actual':p,'classification':ref},coil_supplies={'actual':coils,'classification':deepcopy(coils)})
    raw=body.model_dump(mode='json');raw['inputs'].extend([penb.Input.model_validate(zones).model_dump(mode='json'),penb.Input.model_validate(vent).model_dump(mode='json')])
    typed=intake.Request.model_validate(raw);before=typed.model_dump(mode='json')
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs',json=before)
    assert response.status_code==200,response.text[:1200]
    receipt=response.json();after={r['key']:r for r in receipt['configuration']['inputs']}
    for row in before['inputs']:
        family='chp'if row['key']=='heating'else'ahu'if row['key']=='ventilation'else None
        changes=set(_diff(row,after[row['key']]))
        expected={'/value/pipeline_systems/'+family+'/'+role+'/'+field for role in ('actual','classification')for field in ('physical_input_sha256','services_sha256')}if family else set()
        assert changes==expected
    assert receipt['numeric_equipment_schedules_and_source_operands_unchanged']
    assert not receipt['project_saved']and not receipt['annual_calculation_performed']and not receipt['calculation_methods_accepted']
    exposed=client.get('/api/penb/pipeline/schema')
    assert exposed.status_code==200 and 'central_groups'in exposed.text and central.METHOD in exposed.text
