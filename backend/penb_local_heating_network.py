"""Several independently owned local heaters in one physical M2 network.

Each source retains its own one-hour operating budget and source equations.
Priority applies to remaining room heat, not to a multiplied annual coverage
fraction. Original partitions, temperatures, pressure and local mass remain
in the same physical building; only the downstream source books are split.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
import numpy as np
from .models import Model
from .penb_normative import Basis
from .penb_auxiliary import Auxiliary
from . import penb_local_cold_main as local

METHOD='source-owned-multizone-priority-local-generation-v1'


class ReferencePolicy(Model):
    method:Literal['CZ264-2024-independent-local-network-heating-reference-v1']
    source_basis:Basis
    heating_generation_efficiency:Literal[.92]
    heating_distribution_efficiency:Literal[.90]
    heating_emission_efficiency:Literal[.88]
    heating_carrier:Literal['gas']
    actual_source_inherited:Literal[False]
    reference_auxiliary:Auxiliary
    reference_auxiliary_topology_basis:Basis
    reference_auxiliary_topology:Literal['independently_source_declared_reference_not_actual_local_devices']


def selected(active):return bool(getattr(active,'local_generation_network',None))


def validate_configuration(active,c,*,role='actual'):
    if not selected(active):raise ValueError('A source-owned local heating network is required.')
    if set(active.local_generation_network)!={'actual'}:
        raise ValueError('Actual local heaters must not be copied to prescribed reference roles.')
    if active.local_generation or active.cold_storage or active.ahu or active.chp:
        raise ValueError('The local-heater network needs its own joint source composition before active AHU/CHP/cold-storage sharing.')
    if (c.heating.performance!=1. or c.heating.distribution_efficiency!=1. or c.heating.emission_efficiency!=1.
            or c.heating.auxiliary_active_w!=0. or c.heating.auxiliary_input is not None
            or c.heating.recoverable_distribution_fraction!=0. or c.heating.seasonal_heat_pump is not None
            or c.heating.seasonal_gas_heating is not None or c.heating_supply is not None
            or c.shared_heating_dhw_supply is not None or c.heating_circuits):
        raise ValueError('Local network replaces actual generation/distribution/aggregate auxiliaries; no duplicate source/circuit factor is allowed.')
    if c.pv.thermal_preheater is not None or c.pv.battery_kwh or c.pv.immersion_kw or c.pv.grid_export_evidence is not None or c.pv.export_credit:
        raise ValueError('Local-network legacy storage, preheating or credited export needs its explicit downstream shared controller composition.')
    devices=active.local_generation_network['actual'];ids=[d.system_id for d in devices]
    if not devices or len(set(ids))!=len(ids):raise ValueError('Each physical local device must own one unique operating budget across the building.')
    heating={zid for zid,use in c.zones.items()if use.heating_enabled}
    if {d.zone_id for d in devices}!=heating:
        raise ValueError('Local devices must cover exactly all current heating-enabled zones; no hidden default source serves a remainder.')
    if active.local_network_dispatch_basis is None:
        raise ValueError('Ordered local-source priority needs its own source/control basis.')
    for d in devices:
        if d.role!='actual' or d.profile.fuel_carrier not in {'gas','wood','pellets','other'}:
            raise ValueError('Actual local fuel/profile role is not valid for this network.')
    if role!='actual' and (role not in active.local_network_reference or not isinstance(active.local_network_reference[role],ReferencePolicy)):
        raise ValueError('Every applicable local-network reference needs its own prescribed H and independent auxiliary source.')
    return devices


def validate_role_origins(active,c,compiled,references):
    devices=validate_configuration(active,c);services=compiled.get('pipeline_active_original_services',compiled['services'])
    for device in devices:local.validate_origin(device,case=compiled['actual'],services=services,role='actual')
    required={'classification'}|({'requirement'}if references.get('requirement')is not None else set())
    if set(active.local_network_reference)!=required:
        raise ValueError('Source-owned local-network policies must cover exactly all applicable independent reference roles.')


def service_ports(context,*,configuration,thermal,services,heating_required_by_zone,
        useful_cooling_by_zone,reference=False,reference_purpose=None):
    if not isinstance(context,local.RuntimeContext)or reference or reference_purpose is not None or context.role!='actual':
        raise ValueError('Local-network source ports require the current server-owned actual physical context.')
    active=context.designs;devices=validate_configuration(active,configuration)
    ids=list(services['zones']);required=np.asarray(heating_required_by_zone,dtype=float)
    if required.shape!=(len(ids),8760)or not np.isfinite(required).all()or np.any(required<0):
        raise ValueError('Local network needs complete current nonnegative8760 zonal generator heat.')
    needs=local.native_loads(context.current,thermal,services,allow_previous_surface=True)
    cool=np.asarray(useful_cooling_by_zone,dtype=float)
    if cool.shape!=required.shape or not np.isfinite(cool).all()or np.any(cool<0)or any(not np.allclose(cool[i],needs[z]['cooling'],rtol=0.,atol=1e-12)for i,z in enumerate(ids)):
        raise ValueError('Local heating network must preserve every unchanged current native cooling port.')
    remaining={zid:required[i].copy()for i,zid in enumerate(ids)}
    fuel_by_zone={z:np.zeros(8760)for z in ids};recoverable={z:np.zeros(8760)for z in ids}
    auxiliary=np.zeros(8760);carriers={};books=[];source_rows=[]
    for device in devices:
        current_device,binding=local.bind_current(device,origin=context.origin,current=context.current,services=services,role='actual')
        binding['current_design_sha256']=local.digest(current_device)
        supply,book=local.calculate_local_generation(current_device,case=context.current,thermal=thermal,services=services,
            required_by_zone=remaining,allow_multizone=True,allow_unmet=True,allow_previous_surface=True)
        book['source_binding']=binding
        zid=device.zone_id;served=np.array([row['useful_heat_delivered_kwh']for row in book['hourly']])
        residual=remaining[zid]-served
        if np.any(residual<-1e-9):raise ArithmeticError('Local priority source served heat already assigned to another device.')
        # Exact constrained delivered output comes from the native interval;
        # only floating-point cancellation below its source tolerance is zero.
        remaining[zid]=np.maximum(residual,0.)
        fuel_by_zone[zid]+=supply['generator_input'];auxiliary+=supply['auxiliary'];recoverable[zid]+=supply['recoverable'][zid]
        for carrier,values in supply['carriers'].items():carriers.setdefault(carrier,np.zeros(8760));carriers[carrier]+=values
        source_rows.extend(dict(row,served_zone_ids=[zid],priority_in_zone=sum(b['zone_id']==zid for b in books)+1)for row in supply['sources'])
        books.append(book)
    if any(np.max(v)>1e-8 for v in remaining.values()):
        zid=max(remaining,key=lambda z:np.max(remaining[z]));i=int(np.argmax(remaining[zid]))
        raise ValueError(f'Local source priorities cannot cover zone {zid}, hour {i+1}: {remaining[zid][i]:.9g}kWh remains; no fictitious source is added.')
    total=sum(fuel_by_zone.values(),np.zeros(8760))
    supply=dict(carriers=carriers,ambient=np.zeros(8760),auxiliary=auxiliary,recoverable=recoverable,
        generator_input=total,generator_input_by_zone=fuel_by_zone,delivered=total,
        delivered_by_zone=fuel_by_zone,
        maximum_balance_error_kwh=max(float(np.max(v))for v in remaining.values()),
        maximum_unmet_kwh=max(float(np.max(v))for v in remaining.values()),sources=source_rows,
        dispatch_mode='source_owned_priority_per_room_no_shared_device_budget_duplication')
    audit=dict(method=METHOD,source_design_sha256=local.digest(active),physical_input_sha256=local.physical_sha(context.current),
        original_physical_input_sha256=local.physical_sha(context.origin),services_sha256=local.digest(services),
        original_whole_physical_network_retained=True,dispatch_basis=local.plain(active.local_network_dispatch_basis),
        devices=books,generator_input_by_zone_kwh={z:v.tolist()for z,v in fuel_by_zone.items()},
        actual_device_budgets_unique=True,all_required_rooms_served=True,independent_normative_validation_complete=False,
        whole_PENB_accepted=False,can_issue=False)
    return dict(heating_supply=supply,cooling_electricity_by_zone=None,room_recovery_by_zone={},
        audit=dict(method=METHOD,role='actual',source_design=local.plain(active),source_design_sha256=local.digest(active),local_heating_network=audit))


def reference_configuration(c,policy):
    own=c.model_copy(deep=True);own.reference_heating_evidence=None
    own.heating.auxiliary_active_w=0.;own.heating.auxiliary_input=policy.reference_auxiliary.model_copy(deep=True)
    return own


def coupled_systems(case,services,configuration,*,designs,compiled,is_reference=False,reference_purpose=None,progress=None):
    from . import penb_assessment_calc as existing,penb_systems
    role=reference_purpose if is_reference else 'actual';validate_configuration(designs,configuration,role=role)
    if is_reference:
        from .penb_project_adapter import reference_service_flows
        policy=designs.local_network_reference[role];own=reference_configuration(configuration,policy)
        out=existing.coupled_systems(case,reference_service_flows(services),own,is_reference=True,reference_purpose=reference_purpose,progress=progress)
        out['systems']['local_network_reference_policy']=dict(role=role,**local.plain(policy),actual_local_devices_inherited=False,
            physical_input_sha256=local.physical_sha(out['physical_input']))
        return out
    def calculator(thermal,source_services,config,**kwargs):
        pair=kwargs.get('heating_emission')
        if pair is None:raise ValueError('Local-network emission composition needs both current native M2 results.')
        from .epb_building import Building
        current=Building.model_validate(pair['physical_inputs']['original'])
        return penb_systems.calculate(thermal,source_services,config,**kwargs,
            local_cold_context=local.RuntimeContext(designs,case,current,'actual'))
    if configuration.heating_emissions_by_zone is not None:
        from . import penb_emission_network
        return penb_emission_network.coupled_systems(case,services,configuration,
            legacy_calculator=existing._coupled_systems_legacy,recoverable_case=local.recoverable_case,
            recovery_audit=local.recovery_audit,progress=progress,service_calculator=calculator)
    if configuration.heating_emission is not None:
        from . import penb_emission_main
        return penb_emission_main.coupled_systems(case,services,configuration,
            legacy_calculator=existing._coupled_systems_legacy,recoverable_case=local.recoverable_case,
            recovery_audit=local.recovery_audit,progress=progress,service_calculator=calculator)
    from . import epb_building
    gains={z.id:np.zeros(8760)for z in case.zones}
    for iteration in range(14):
        if progress:progress(iteration)
        current=local.recoverable_case(case,gains,configuration);thermal=epb_building.calculate(current,include_hourly=True)
        systems=penb_systems.calculate(thermal,services,configuration,local_cold_context=local.RuntimeContext(designs,case,current,'actual'))
        following={z:np.asarray(systems['recoverable_zone_kwh'][z])for z in gains}
        error=max(float(np.max(abs(following[z]-gains[z])))for z in gains)
        if error<1e-6:
            return dict(thermal=thermal,systems=systems,physical_input=current,
                applied_recoveries_kwh={z:v.tolist()for z,v in gains.items()},internal_gain_recovery_audit=local.recovery_audit(case,current,gains),
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error)
        gains=following
    raise ArithmeticError('Local-network room recovery did not converge; no mean efficiency replaces the physical feedback.')


def recalculate_bound(configuration,compiled,case,*,reference=False,purpose=None):
    from . import penb_active_systems,penb_systems
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    role=purpose if reference else 'actual';validate_configuration(active,configuration,role=role)
    services=compiled.get('pipeline_active_original_services',compiled['services'])
    if reference:
        from .penb_project_adapter import reference_service_flows
        policy=active.local_network_reference[role];own=reference_configuration(configuration,policy)
        out=penb_systems.calculate(case['thermal'],reference_service_flows(services),own,reference=True,reference_purpose=purpose)
        out['local_network_reference_policy']=dict(role=role,**local.plain(policy),actual_local_devices_inherited=False,
            physical_input_sha256=local.physical_sha(case['physical_input']))
        if configuration.heating_emissions_by_zone is not None:
            from . import penb_emission_main as emission,penb_emission_network
            values=penb_emission_network.specs(configuration)
            out['heating_emission_reference_policy']=dict(method=emission.REFERENCE_POLICY,purpose=purpose,
                prescribed_emission_efficiency=.88,actual_corrections_applied=False,actual_component_not_inherited=True,
                source_bases={zid:s.reference_policy_basis.model_dump(mode='json')for zid,s in values.items()})
        elif configuration.heating_emission is not None:
            from . import penb_emission_main as emission
            spec=emission.validate_configuration(configuration)
            out['heating_emission_reference_policy']=dict(method=emission.REFERENCE_POLICY,purpose=purpose,
                prescribed_emission_efficiency=.88,actual_corrections_applied=False,actual_component_not_inherited=True,
                source_basis=local.plain(spec.reference_policy_basis),can_issue=False)
        return out
    kwargs={}
    if configuration.heating_emission is not None or configuration.heating_emissions_by_zone is not None:
        if not isinstance(case.get('heating_emission_pair'),dict):raise ValueError('Local-network source replay needs its actual current two-pass emission port.')
        kwargs['heating_emission']=case['heating_emission_pair']
    return penb_systems.calculate(case['thermal'],services,configuration,**kwargs,
        local_cold_context=local.RuntimeContext(active,compiled['actual'],case['physical_input'],'actual'))


def evaluate(configuration,compiled,system_cases=None,*,source_document=None):
    from . import penb_active_systems,penb_reference_calculation,penb_assessment_calc,penb_recovery_binding
    out=dict(method=METHOD,verified=False,role_books={},source_records_verified=False,
        source_methods_accepted=False,whole_PENB_accepted=False,can_issue=False,reasons=[])
    try:
        active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
        if source_document is None:raise ValueError('Fresh local-network review requires the original registered source document.')
        current,bindings=penb_active_systems.selection(source_document,None)
        if current is None or local.digest(current)!=local.digest(active):raise ValueError('Registered source devices differ from the current local-network book.')
        if compiled.get('configuration_sha256')!=local.digest(configuration):raise ValueError('Local-network configuration source hash mismatch.')
        plan=penb_assessment_calc.reference_plan(compiled,configuration)
        refs=penb_reference_calculation.build_references(deepcopy(compiled),configuration,
            requirement_regime=plan['requirement_regime']or'nzeb_2022',requirement_applicable=plan['requirement_applicable'],
            selection_policy=configuration.reference_selection_policy,boundary_contexts=configuration.reference_boundary_contexts)
        validate_role_origins(active,configuration,compiled,refs)
        roles={'actual':'actual','classification':'reference'}
        if refs.get('requirement')is not None:roles['requirement']='reference_requirement'
        for role,key in roles.items():
            case=(system_cases or {}).get(key)
            if not isinstance(case,dict):raise ValueError('Missing local-network physical role: '+role)
            origin=compiled['actual']if role=='actual'else refs[role]['case'];bound=dict(compiled,actual=origin)
            services=compiled.get('pipeline_active_original_services',compiled['services'])
            local.native_loads(case['physical_input'],case['thermal'],services,allow_previous_surface=True)
            fresh=recalculate_bound(configuration,bound,case,reference=role!='actual',purpose=role if role!='actual'else None)
            if local.digest(fresh)!=local.digest(case['systems']):raise ValueError('Fresh local-network service book differs in role '+role)
            recovery=penb_recovery_binding.evaluate(configuration,bound,case,reference=role!='actual',purpose=role if role!='actual'else None)
            if not recovery['verified']:raise ValueError('Local-network room feedback is not bound in '+role+': '+str(recovery['reasons']))
            out['role_books'][role]=dict(native_input_sha256=case['thermal']['input_sha256'],
                service_book_sha256=local.digest(fresh),recovery_binding=recovery,source_book_recomputed=True)
        out.update(verified=True,source_records_verified=True,source_bindings=bindings,source_design_sha256=local.digest(active))
    except (ValueError,KeyError,TypeError,AttributeError)as exc:out['reasons'].append(str(exc))
    return out


def scope_overlay(base,configuration,compiled,system_cases=None,*,source_document=None):
    out=deepcopy(base);proof=evaluate(configuration,compiled,system_cases,source_document=source_document)
    rows={r['id']:r for r in out['components']}
    rows['local_generation_network_main']=dict(id='local_generation_network_main',applicability='present',
        status='method_evidence_missing',scope='native_multizone_priority_local_device_generation',
        reason=('Source-owned devices, current per-zone fuel and feedback books are freshly bound; independent normative/reference acceptance remains separate.'
            if proof['verified']else'Local-network physical/source review failed: '+'; '.join(proof['reasons'])),
        evidence=[METHOD,proof.get('source_design_sha256','missing_source_binding')])
    out.update(components=list(rows.values()),local_network_main_review=proof,
        active_systems_method_extension=dict(method=METHOD,updated_component_ids=['local_generation_network_main'],
            fresh_source_binding_verified=proof['verified'],all_system_components_verified=False,whole_PENB_accepted=False,can_issue=False))
    return out


def systems_table(result,closed_table):
    from . import penb_active_systems
    table=deepcopy(closed_table);systems=result['cases']['actual']['systems'];ports=systems['local_cold_source_ports']
    active=penb_active_systems.ActiveSystems.model_validate(ports['source_design'])
    if ports['role']!='actual'or local.digest(active)!=ports['source_design_sha256']:
        raise ValueError('Local-network documentary source differs from the source consumed by its physical book.')
    books={b['system_id']:b for b in ports['local_heating_network']['devices']}
    devices=active.local_generation_network['actual']
    if set(books)!={d.system_id for d in devices}:raise ValueError('Local-network documentary device inventory is incomplete.')
    equipment=[]
    for row in table.get('equipment_sources',[]):
        kept=[u for u in row.get('services',[])if u!='heating']
        if kept:equipment.append(dict(row,services=kept))
    new=[]
    for device in devices:
        book=books[device.system_id]
        binding=book.get('source_binding',{})
        if binding.get('source_design_sha256')!=local.digest(device)or binding.get('current_design_sha256')!=book['source_profile_sha256']:
            raise ValueError('Local-device G data belong to another source or a different server-derived room-recovery binding.')
        row=dict(binding_id='local_network:'+device.system_id,branch='local_generation_network',source_id=device.system_id,
            served_zone_ids=[device.zone_id],kind=device.profile.loss_factors.equipment_kind,carrier=device.profile.fuel_carrier,
            services=['heating'],nominal_output_kw=device.nominal_useful_output_kw,
            nominal_output_origin='explicit_documentary_nameplate_not_dispatch_capacity',source_basis=local.plain(device.nameplate_basis),
            generation_method=device.profile.method,generation_factors={'heating':None},
            generation_factor_origin='source_derived_hourly_physical_local_device_ports',annual_physical=deepcopy(book['annual']),
            source_profile_sha256=book['source_profile_sha256'],source_review=deepcopy(book['source_review']),missing_fields=[])
        equipment.append(row);new.append(deepcopy(row))
    for summary in table.get('services',[]):
        if summary['service']=='heating':summary.update(present=True,kind='source_owned_local_heating_network',carrier='mixed'if len({d.profile.fuel_carrier for d in devices})>1 else devices[0].profile.fuel_carrier,
            nominal_output_kw=sum(d.nominal_useful_output_kw for d in devices),generation_factor=None,
            generation_factor_origin='separate_source_derived_local_device_books',equipment_binding_ids=[r['binding_id']for r in new],
            neutral_aggregate_generation_placeholder_not_reported=True,missing_fields=[])
    table.update(equipment_sources=equipment,local_generation_network=new)
    return table


IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
