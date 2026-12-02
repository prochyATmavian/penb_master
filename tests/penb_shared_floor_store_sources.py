"""New authored shared-source intake; never rewrites the earlier B7 witness."""
from copy import deepcopy
import hashlib
import json

from backend import penb, source_data, store, penb_workflow
from backend.penb_normative import Basis
from backend.penb_shared_supply import Supply
from backend.penb_shared_constant_gas_proof import SharedConstantGasEvidence, METHOD
from backend.penb_seasonal_gas import ReferenceHeatingEvidence, REFERENCE_METHOD
from backend.penb_auxiliary import Auxiliary
from backend.penb_equipment_metadata import EquipmentMetadata
from penb_floor_store_b7_sources import prepared_completed_BC_case


SOURCE_ID = 'AUTHORED_SHARED_GAS_30KW'
BASIS = dict(title='AUTHORED B7 shared H/TV source D before any output', edition='2026-10-29',
    locator='Fictional single 30kW boiler; service-specific seasonal net-fuel factors inherited from the preceding separate-source input, H operating-mean pump13.6W, continuous TV pump5W; zero source auxiliaries and no system room recovery. Not Vranov or a real product.')


def prepared_shared_case(tmp_path, monkeypatch):
    client, doc, body, prior = prepared_completed_BC_case(tmp_path, monkeypatch)
    old = penb_workflow.configuration(doc)
    records = deepcopy(list(penb.input_map(doc).values()))
    groups = {row['key']: row for row in records}
    heating = groups['heating']['value']['calculation']
    water = groups['dhw']['value']['calculation']['hot_water']
    eta_h, eta_w = old.heating.performance, old.hot_water.generator.performance
    source_basis = {**BASIS, 'sha256': hashlib.sha256(json.dumps(dict(
        source_id=SOURCE_ID, nominal_output_kw=30., eta_h=eta_h, eta_w=eta_w,
        heating_mean_pump_w=13.6, continuous_TV_pump_w=5.), sort_keys=True).encode()).hexdigest()}
    def aux(power, control, operation):
        return Auxiliary(source_basis=source_basis, pump_rated_power_w=power,
            pump_power_basis='control_adjusted_average', pump_control_factor=control,
            regulation_power_w=0., other_power_w=0., operating_fraction=[1.]*8760,
            operation=operation)
    haux = aux(13.6, .54, 'when_service_demand')
    waux = aux(5., 1., 'continuous')
    supply = Supply(method='declared_performance_shared_time_budget', source_basis=source_basis,
        service_priority='dhw_first', sources=[dict(id=SOURCE_ID, kind='boiler', carrier='gas',
            source_basis=source_basis, performance_basis='net_calorific_value',
            heating_performance=eta_h, dhw_performance=eta_w,
            heating_available_kw=30., dhw_available_kw=30., available_hours=1.,
            auxiliary_active_w=0., auxiliary_standby_w=0., standby_heating_fraction=0.)])
    def pump_facts(value):
        raw=value.model_dump(mode='json')
        raw.pop('source_basis')
        return dict(**raw, mean_power_basis=source_basis, control_basis=source_basis,
            operating_time_basis=source_basis)
    e = SharedConstantGasEvidence(method=METHOD, input_basis=source_basis, source_time_basis=source_basis,
        efficiencies=dict(source_basis=source_basis, operating_basis='documented_seasonal_service_average',
            energy_basis='net_calorific_value', heating=eta_h, dhw=eta_w),
        heating=dict(distribution_basis=source_basis, emission_basis=source_basis,
            distribution_efficiency=old.heating.distribution_efficiency,
            emission_efficiency=old.heating.emission_efficiency,
            reference_distribution_boundary='inside_system_boundary', reference_boundary_basis=source_basis),
        hot_water=dict(temperatures_basis=source_basis, water_capacity_basis=source_basis,
            tank_basis=source_basis, pipes_basis=source_basis, pipe_operating_time_basis=source_basis,
            water_capacity_kj_l_k=4.18, **{key:getattr(old.hot_water,key) for key in (
                'hot_c','cold_c','storage_l','storage_loss_wh_l_day','pipe_length_m',
                'pipe_loss_wh_m_day','pipe_loss_operation')}),
        heating_pump=pump_facts(haux), dhw_pump=pump_facts(waux))
    heating['heating'].update(performance=1., auxiliary_active_w=0., auxiliary_input=haux.model_dump(mode='json'))
    water['generator'].update(performance=1., auxiliary_active_w=0., auxiliary_input=waux.model_dump(mode='json'))
    heating['shared_heating_dhw_supply']=supply.model_dump(mode='json')
    heating['shared_constant_gas_evidence']=e.model_dump(mode='json')
    heating['reference_heating_evidence']={}
    for purpose in ('classification','requirement'):
        r=ReferenceHeatingEvidence(method=REFERENCE_METHOD, purpose=purpose, source_basis=source_basis,
            distribution_boundary='inside_system_boundary', distribution_boundary_basis=source_basis,
            pump_base_definition='same_documented_unregulated_equivalent_operating_mean_as_actual',
            unregulated_equivalent_operating_mean_pump_w=13.6/.54,
            pump_base_source_basis=source_basis, same_hydraulic_base_basis=source_basis,
            actual_control_factor=.54, actual_control_source_basis=source_basis,
            regulation_power_w=0., other_power_w=0., regulation_and_other_source_basis=source_basis,
            operating_fraction=[1.]*8760, operation='when_service_demand', operating_time_source_basis=source_basis)
        heating['reference_heating_evidence'][purpose]=r.model_dump(mode='json')
    # A single nameplate record owns both services; two30kW entries would
    # incorrectly describe two devices. Nameplate is a source fact, not a load.
    identity=groups['identity']['value']['calculation']['document_data']
    identity['equipment_metadata']=EquipmentMetadata(generators=[dict(
        branch='shared_heating_dhw_supply', source_id=SOURCE_ID, kind='boiler', carrier='gas',
        nominal_output_kw=30., source_basis=source_basis)]).model_dump(mode='json')
    identity['building_description'] += ' SourceD uses one shared30kW gas boiler; it is a new authored case.'
    source=dict(authored_hypothetical=True, source_id=SOURCE_ID, nominal_output_kw=30.,
        shared_supply=supply.model_dump(mode='json'), evidence=e.model_dump(mode='json'),
        heating=heating['heating'], hot_water=water,
        reference_heating_evidence=heating['reference_heating_evidence'],
        reporting_equipment=identity['equipment_metadata'],
        prior_BC_source_preserved=prior, original_heating_performance=eta_h,
        original_hot_water_performance=eta_w,
        unaltered='Geometry, zone selection, optics, actual water draw profile, water temperatures, retained losses, PV and160L preheater all retained from original B7BC source.')
    raw=('AUTHORED HYPOTHETICAL SHARED H/TV SOURCE D; no authenticated real building.\n'+
        json.dumps(source,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
    asset='B7-shared-H-TV-source-D'
    path=store.DATA/'evidence'/doc.id/asset/'source.txt'
    path.parent.mkdir(parents=True,exist_ok=False);path.write_bytes(raw)
    doc.evidence.append(dict(id=asset,filename='source.txt',kind='document',pages=1,
        sha256=hashlib.sha256(raw).hexdigest()))
    for key in ('heating','dhw','identity'):
        row=groups[key]
        row.update(status='documented',basis='document',source_refs=[*row.get('source_refs',[]),
            dict(asset_id=asset,page=1)],source_note='Authored sourceD: one shared physical boiler, independent seasonal service factors and explicit pump calendars; no vendor-output fitting.')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=records))
    positions={row['key']:i for i,row in enumerate(doc.penb['inputs'])}
    facts=[]
    for ident,prop,group,key in (
        ('shared-source','shared_heating_dhw_supply','heating','shared_heating_dhw_supply'),
        ('shared-source-evidence','shared_constant_gas_evidence','heating','shared_constant_gas_evidence'),
        ('reference-source-evidence','reference_heating_evidence','heating','reference_heating_evidence'),
        ('neutral-H-port','source_bound_heating','heating','heating'),
        ('neutral-TV-port','source_bound_hot_water','dhw','hot_water'),
        ('one-nameplate','shared_equipment_metadata','identity','document_data/equipment_metadata')):
        value=groups[group]['value']['calculation']
        for piece in key.split('/'):value=value[piece]
        facts.append(dict(id=ident,subject='Authored B7 shared source D',property=prop,status='documented',
            value=value,unit='record',scope='whole_building',element_ids=[],
            targets=[f'/penb/inputs/{positions[group]}/value/calculation/'+key],disposition='use',
            source_refs=[dict(asset_id=asset,page=1,method='text',locator='Explicit sourceD '+ident)],
            note='Facts prepared before calculation; cannot accept a method or authenticate the building.'))
    doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,pages=[dict(
        asset_id=asset,page=1,status='extracted',method='text',fact_ids=[f['id'] for f in facts],
        note='SourceD shared device, single time budget, neutral aggregate ports and role-specific external pump facts.')]))
    doc=store.save(doc,expected=doc.revision)
    return client,doc,{**body,'revision':doc.revision},dict(new_case='B7-shared-D',
        source_asset=asset,source_sha256=hashlib.sha256(raw).hexdigest(),
        actual_source_id=SOURCE_ID,source_nominal_kw=30.,
        inherited_eta_H=eta_h,inherited_eta_TV=eta_w,
        new_H_mean_pump_w=13.6,new_TV_continuous_mean_pump_w=5.,
        actual_geometry_or_weather_changed=False,original_case_modified=False,
        nominal_from_source_not_annual_load=True,annual_called=False)
