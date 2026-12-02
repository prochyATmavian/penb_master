"""Source-owned EN15316-2 corrections on one complete M2 zone network.

Both passes retain the complete shared physical building. All selected zone
targets change simultaneously; splitting adjacent rooms into isolated M2
calculations would discard their interaction. The original pass is still
the useful room need; the adjusted pass plus Eq20 is the emitter input.
"""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib,math
from pathlib import Path
import numpy as np
from . import epb_building as m2,penb_emission15316 as component
from . import penb_emission_main as single
from .penb_temperature_control import heating_attainment

METHOD='CSN-EN15316-2:2018-project-hourly-zone-network-v1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def specs(configuration):
    values=getattr(configuration,'heating_emissions_by_zone',None)
    if values is None:return None
    if not values or getattr(configuration,'heating_emission',None) is not None or getattr(configuration,'heating_emission_factor',None) is not None:
        raise ValueError('Select one nonempty zone-emission inventory, not simultaneous aggregate/single-zone correction methods.')
    if configuration.heating.kind=='none' or configuration.heating.emission_efficiency!=1.:
        raise ValueError('Zone emission replaces eta_em exactly once; heating must be enabled and aggregate eta_em=1.')
    required={zid for zid,use in configuration.zones.items() if use.heating_enabled}
    if set(values)!=required:
        raise ValueError('The source emission inventory must cover exactly every heating-enabled zone.')
    if configuration.pv.thermal_preheater is not None:
        raise ValueError('The coupled electrical preheater needs its own emission/service joint fixed point; it may not silently discard the native emission port.')
    normalized={}
    for zid,value in values.items():
        spec=single.HeatingEmission.model_validate(value.model_dump(mode='json') if hasattr(value,'model_dump') else value)
        use=configuration.zones[zid]
        if spec.zone_id!=zid or spec.method!=single.METHOD or spec.convective_fraction!=use.heating_convective_fraction:
            raise ValueError('Each hourly emission source must match its actual zone, hourly method and convective fraction.')
        selection=getattr(use,'temperature_control',None);kind=selection.kind if selection else 'operative'
        own=spec.equivalent_temperature_control
        if own is not None and own.kind!=kind or kind=='air' and own is None:
            raise ValueError('Each zone needs matching source-defined M2/equivalent temperature semantics; no air/operative offset is inferred.')
        normalized[zid]=spec
    return normalized


def _sha(value):
    def plain(v):
        if hasattr(v,'model_dump'):return v.model_dump(mode='json')
        if isinstance(v,dict):return {k:plain(x) for k,x in v.items()}
        if isinstance(v,(list,tuple)):return [plain(x) for x in v]
        return v
    return component.digest(plain(value))


def _without_targets(case):
    raw=case.model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:h.pop('heating_setpoint_c')
    return _sha(raw)


def prepare(case,configuration,*,fixed_active_supply=False):
    values=specs(configuration)
    if values is None:raise ValueError('An explicit zone-emission inventory is required.')
    if set(configuration.zones)!={z.id for z in case.zones}:
        raise ValueError('Emission configuration and native physical zone inventories differ.')
    requests={};adjustments={};raw=case.model_dump(mode='json');original_sha=single.bridge.native_sha(case)
    for z,rz in zip(case.zones,raw['zones']):
        if z.ground_source_packages is not None or (z.active_ahu_supply is not None and not fixed_active_supply):
            raise ValueError('Source-bound ground packages and active AHU supply require their own newly prepared paired boundary contexts.')
        if z.warmup_hours!=744 or len(z.hours)!=9504:
            raise ValueError('Every emission zone requires the complete8760+744 native clock.')
        annual=z.hours[744:]
        if any((h.month,h.hour_ending)!=(d.month,d.hour+1) for h,d in
                zip(annual,(datetime(2001,1,1)+timedelta(hours=i) for i in range(8760)))):
            raise ValueError('The emission clock must retain the canonical standard year.')
        if any(a.model_dump(mode='json')!=b.model_dump(mode='json') for a,b in zip(z.hours[:744],annual[-744:])):
            raise ValueError('Emission warmup must repeat the same year last744 source hours.')
        if z.id not in values:
            if z.heating_capacity_w>0:
                raise ValueError('A native heating-capable zone cannot be omitted from its emission inventory.')
            continue
        spec=values[z.id]
        if z.unconditioned or z.heating_capacity_w!=1000*spec.nominal_useful_output_kw or z.heating_convective_fraction!=spec.convective_fraction:
            raise ValueError('The native zone must retain its source finite emitter capacity and convective fraction.')
        request=component.HourlySetpointRequest(method='CSN-EN15316-2:2018-hourly-heating-Eq16-29',
            source_basis=spec.source_basis,zone_id=z.id,role='actual',period_id=spec.period_id,
            base_m2_input_sha256=original_sha,hours=list(range(1,8761)),
            original_heating_setpoint_c=[h.heating_setpoint_c for h in annual],corrections=spec.corrections,
            nominal_useful_output_kw=spec.nominal_useful_output_kw,convective_fraction=spec.convective_fraction,
            convective_fraction_basis=spec.convective_fraction_basis)
        adj=component.prepare_hourly_setpoint(request)
        # Eq20 consumes the adjusted ACTUAL M2 heating output. A warm
        # outdoor hour with zero heating is not a singular energy demand.
        # Its positive-denominator check therefore stays in complete_hourly
        # after the two physical solves, only where the useful output>0.
        # Positive heating in an inapplicable denominator domain still fails;
        # neither weather nor energy is clipped or replaced here.
        for i,h in enumerate(rz['hours']):h['heating_setpoint_c']=adj['heating_setpoint_c'][(i-744)%8760]
        requests[z.id]=request;adjustments[z.id]=adj
    adjusted=m2.Building.model_validate(raw)
    if _without_targets(case)!=_without_targets(adjusted):
        raise ValueError('A non-setpoint physical operand changed during coupled emission preparation.')
    return dict(original=case,adjusted=adjusted,requests=requests,adjustments=adjustments)


def _check_native(case,result):
    # The dispatcher deliberately retains D2's separate engine fingerprint;
    # compare its exact current identity, never weaken this to 'any engine'.
    expected=m2.IMPLEMENTATION_SHA256
    if case.partition_coupling=='annex_d_previous_surface':
        from . import penb_surface_lag
        expected=hashlib.sha256(m2.IMPLEMENTATION_SHA256.encode()+Path(penb_surface_lag.__file__).read_bytes()).hexdigest()
    if (result.get('input_sha256')!=single.bridge.native_sha(case) or result.get('implementation_sha256')!=expected
            or result.get('hours_calculated')!=8760 or result.get('warmup_hours')!=744
            or len(result.get('hourly',[]))!=8760
            or any(set(h.get('zones',{}))!={z.id for z in case.zones} for h in result['hourly'])):
        raise ValueError('The zone emission port needs both complete current native network books.')


def _complete(prepared,native):
    for key in ['original','adjusted']:_check_native(prepared[key],native[key])
    completed={}
    zones={z.id:z for z in prepared['original'].zones}
    for zid,request in prepared['requests'].items():
        ports=[]
        for key in ['original','adjusted']:
            ports.append(component.ThermalLoadPort(source_basis=request.source_basis,zone_id=zid,role='actual',period_id=request.period_id,
                hours=list(range(1,8761)),physical_input_sha256=single.bridge.native_sha(prepared[key]),
                applied_adjustment_sha256=None if key=='original' else prepared['adjustments'][zid]['request_sha256'],
                heating_output_kwh=[max(h['zones'][zid]['power_w'],0.)/1000 for h in native[key]['hourly']]))
        completed[zid]=component.complete_hourly(request,*ports,
            outdoor_temperature_c=[h.temperature_c for h in zones[zid].hours[744:]],auxiliaries=[])
    rows=[dict(hour_of_year=i+1,**{k:math.fsum(v['hourly'][i][k] for v in completed.values())
        for k in next(iter(completed.values()))['totals']}) for i in range(8760)]
    return dict(by_zone=completed,hourly=rows,totals={k:math.fsum(h[k] for h in rows)
        for k in next(iter(completed.values()))['totals']})


def calculate(case,configuration,*,fixed_active_supply=False):
    prepared=prepare(case,configuration,fixed_active_supply=fixed_active_supply);calculate=m2.calculate
    native={key:calculate(prepared[key],include_hourly=True) for key in ['original','adjusted']}
    if calculate is not m2.calculate:raise ValueError('Native M2 implementation changed between network emission passes.')
    return dict(method=METHOD,physical_inputs={key:prepared[key].model_dump(mode='json') for key in native},
        thermal_results=native,emission=_complete(prepared,native),
        binding=dict(configuration_sha256=_sha(specs(configuration)),native_M2_calls=2,
            native_implementation_sha256=m2.IMPLEMENTATION_SHA256,implementation_sha256=IMPLEMENTATION_SHA256,
            native_results_sha256={key:_sha(v) for key,v in native.items()}),
        whole_PENB_accepted=False,can_issue=False)


def service_input(thermal,configuration,pair,*,fixed_active_supply=False):
    try:
        if pair['method']!=METHOD:raise ValueError('A different emission method cannot replace the network port.')
        physical=m2.Building.model_validate(pair['physical_inputs']['original'])
        prepared=prepare(physical,configuration,fixed_active_supply=fixed_active_supply)
        binding=pair['binding'];native=pair['thermal_results']
        if (binding['configuration_sha256']!=_sha(specs(configuration)) or binding['native_M2_calls']!=2
                or binding['native_implementation_sha256']!=m2.IMPLEMENTATION_SHA256 or binding['implementation_sha256']!=IMPLEMENTATION_SHA256
                or _sha(pair['physical_inputs']['adjusted'])!=_sha(prepared['adjusted'])
                or any(binding['native_results_sha256'][key]!=_sha(native[key]) for key in ['original','adjusted'])
                or _sha(thermal)!=_sha(native['original'])):
            raise ValueError('Changed source configuration, paired physical case or native emission book.')
        completed=_complete(prepared,native)
        if _sha(completed)!=_sha(pair['emission']):raise ValueError('The zone emission rows differ from their independently reconstructed native ports.')
        inputs={z.id:([r['required_emission_input_kwh'] for r in completed['by_zone'][z.id]['hourly']]
            if z.id in completed['by_zone'] else [0.]*8760) for z in physical.zones}
        if any(not math.isfinite(v) or v<0 for row in inputs.values() for v in row):
            raise ValueError('An emitter input must remain finite and nonnegative.')
        return dict(emitter_input_kwh=inputs,audit=dict(method=METHOD,totals=completed['totals'],
            zone_totals={zid:v['totals'] for zid,v in completed['by_zone'].items()},
            target_attainment={key:{z.id:heating_attainment(z,native[key]['hourly']) for z in prepared[key].zones}
                for key in ['original','adjusted']},
            full_network_retained=True,simultaneous_zone_target_changes=True,legacy_eta_replaced=True,
            emission_loss_added_as_room_gain=False,source_authenticity_verified=False,
            independent_normative_validation_complete=False,whole_PENB_accepted=False,can_issue=False))
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError('Incomplete network emission port.') from exc


def coupled_systems(case,services,configuration,*,legacy_calculator,recoverable_case,recovery_audit,
        is_reference=False,reference_purpose=None,progress=None,service_calculator=None):
    values=specs(configuration)
    if is_reference:
        result=legacy_calculator(case,services,configuration,is_reference=True,reference_purpose=reference_purpose,progress=progress)
        policy=dict(method=single.REFERENCE_POLICY,purpose=reference_purpose,prescribed_emission_efficiency=.88,
            actual_corrections_applied=False,actual_component_not_inherited=True,
            source_bases={zid:s.reference_policy_basis.model_dump(mode='json') for zid,s in values.items()})
        result['heating_emission_reference_policy']=policy;result['systems']['heating_emission_reference_policy']=policy
        return result
    if reference_purpose is not None:raise ValueError('An actual emission network cannot have a reference purpose.')
    prepare(case,configuration)
    from . import penb_systems
    gains={z.id:np.zeros(8760) for z in case.zones};origin=single.bridge.native_sha(case)
    for iteration in range(14):
        if progress:progress(iteration)
        current=recoverable_case(case,gains,configuration)
        if origin!=single.bridge.native_sha(case):raise ValueError('Service recovery mutated the original source case.')
        single._check_recovered_case(case,current,gains)
        pair=calculate(current,configuration);thermal=pair['thermal_results']['original']
        port=service_input(thermal,configuration,pair)
        systems=(service_calculator or penb_systems.calculate)(thermal,services,configuration,reference=False,heating_emission=pair)
        next_gains={z:np.asarray(v,dtype=float) for z,v in systems['recoverable_zone_kwh'].items()}
        if set(next_gains)!=set(gains) or any(v.shape!=(8760,) or not np.all(np.isfinite(v)) for v in next_gains.values()):
            raise ValueError('The emission/service feedback changed the complete zone/recovery inventory.')
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        if error<1e-6:
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=recovery_audit(case,current,gains),applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error,
                heating_emission_pair=pair,heating_emission_audit=port['audit'])
        gains=next_gains
    raise ArithmeticError('Network emission/service recovery did not converge; no substitute efficiency is used.')
