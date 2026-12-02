"""Source-bound EN15316-2 port in the ordinary annual heating pipeline.

The paired native M2 component remains owned by its existing implementation.
The ordinary useful-need result is the ORIGINAL M2 pass.  The adjusted pass
plus its separately calculated embedded loss replaces eta_em at the service
boundary; it is never added to the room gains or divided by eta_em again.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from .models import Model
from .penb_normative import Basis
from . import epb_building as m2
from . import penb_emission15316 as emission
from . import penb_emission_m2 as bridge
from .penb_temperature_control import TemperatureControl


METHOD = 'CSN-EN15316-2:2018-project-hourly-heating-v1'
PERIOD_METHOD = 'CSN-EN15316-2:2018-project-monthly-heating-v1'
REFERENCE_POLICY = 'CZ264-2024-prescribed-emission-efficiency'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class HeatingEmission(Model):
    method: Literal['CSN-EN15316-2:2018-project-hourly-heating-v1',
        'CSN-EN15316-2:2018-project-monthly-heating-v1']
    source_basis: Basis
    zone_id: emission.Identifier
    period_id: emission.Identifier
    corrections: emission.HeatingCorrections
    nominal_useful_output_kw: Annotated[emission.Number, Field(gt=0)]
    convective_fraction: Annotated[emission.Number, Field(ge=0, le=1)]
    convective_fraction_basis: Basis
    auxiliary_absence_basis: Basis
    reference_policy: Literal['CZ264-2024-prescribed-emission-efficiency']
    reference_policy_basis: Basis
    equivalent_temperature_control: TemperatureControl | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Source-defined meaning of the EN15316 equivalent indoor-temperature correction. Air control requires an explicit matching air basis; no empirical operative/air offset is inferred.')


def validate_configuration(configuration):
    value = getattr(configuration, 'heating_emission', None)
    if value is None:
        return None
    c = configuration
    spec = HeatingEmission.model_validate(value.model_dump(mode='json') if hasattr(value, 'model_dump') else value)
    if set(c.zones) != {spec.zone_id}:
        raise ValueError('The selected heating-emission composition requires exactly its one source zone.')
    use = c.zones[spec.zone_id]
    selected=getattr(use,'temperature_control',None)
    kind=selected.kind if selected is not None else 'operative'
    if spec.equivalent_temperature_control is not None and spec.equivalent_temperature_control.kind!=kind:
        raise ValueError('The source equivalent-temperature correction and the controlled M2 temperature have different meanings.')
    if kind=='air' and (spec.equivalent_temperature_control is None or spec.method==PERIOD_METHOD):
        raise ValueError('Air-controlled hourly emission needs an explicit matching equivalent_temperature_control source; the selected period composition remains separate.')
    if not use.heating_enabled or c.heating.kind == 'none' or use.cooling_enabled:
        raise ValueError('The selected emission port needs an enabled heating-only zone.')
    if c.heating.emission_efficiency != 1:
        raise ValueError('Hourly EN15316-2 replaces the actual aggregate emission efficiency; eta_em must be1.')
    if use.heating_convective_fraction != spec.convective_fraction:
        raise ValueError('The sourced emitter convective fraction differs from the physical zone input.')
    for name in ('pressure_infiltration', 'ventilation_supply_profile', 'passive_balanced_heat_recovery'):
        if getattr(use, name, None) is not None:
            raise ValueError('The selected emission port does not support '+name+'.')
    if getattr(use, 'heat_recovery_efficiency', 0):
        raise ValueError('Scalar ventilation heat recovery needs a separate emission composition.')
    if getattr(use, 'mechanical_ventilation', False):
        raise ValueError('Mechanical ventilation needs its own source-bound emission composition.')
    if getattr(c, 'directed_airflow', None) is not None:
        raise ValueError('Directed air networks need a separate emission composition.')
    for name in ('ground_slabs','ground_assemblies','ground_basements','ground_hourly_interfaces'):
        if getattr(c, name, None):
            raise ValueError('The selected outdoor emission composition does not support '+name+'.')
    if getattr(c.pv, 'thermal_preheater', None) is not None:
        raise ValueError('Thermal preheating recursion needs its own paired emission composition.')
    if spec.method == PERIOD_METHOD:
        from . import penb_emission_period_main
        penb_emission_period_main.validate_linear_scope(c)
    return spec


def prepare_request(case, configuration):
    """Source and physical-boundary preflight; this never runs a thermal PDE."""
    spec = validate_configuration(configuration)
    if spec is None:
        raise ValueError('An explicit project heating-emission selection is required.')
    if spec.method == PERIOD_METHOD:
        from . import penb_emission_period_main
        return penb_emission_period_main.prepare_request(case, configuration)
    if len(case.zones) != 1 or case.zones[0].id != spec.zone_id:
        raise ValueError('Emission physical input belongs to a different zone inventory.')
    zone = case.zones[0]
    request = bridge.Request(method=bridge.METHOD, source_basis=spec.source_basis,
        physical=case, auxiliary_absence_basis=spec.auxiliary_absence_basis,
        emission=emission.HourlySetpointRequest(
            method='CSN-EN15316-2:2018-hourly-heating-Eq16-29', source_basis=spec.source_basis,
            zone_id=spec.zone_id, role='actual', period_id=spec.period_id,
            base_m2_input_sha256=bridge.native_sha(case), hours=list(range(1,8761)),
            original_heating_setpoint_c=[h.heating_setpoint_c for h in zone.hours[744:]],
            corrections=spec.corrections, nominal_useful_output_kw=spec.nominal_useful_output_kw,
            convective_fraction=spec.convective_fraction,
            convective_fraction_basis=spec.convective_fraction_basis))
    prepared=bridge.prepare(request)
    if spec.corrections.embedded_k:
        # This is a conservative boundary of this MAIN annual composition,
        # not a claim that EN15316-2 imposes a universal positive-denominator
        # requirement. The unchanged component's Eq20 warm/singular domain
        # has not been independently adjudicated here. Reject before M2 work
        # rather than clamp a denominator or alter an actual weather hour.
        increased=prepared['adjustment']['heating_setpoint_c']
        if any(hour.heating_enabled and target<=hour.temperature_c
                for hour,target in zip(zone.hours[744:],increased)):
            raise ValueError('Nonzero embedded Eq20 outside currently supported main annual domain; a free radiator has separately sourced embedded0.')
    return request


def _bind_pair(pair, request, configuration, origin):
    spec = validate_configuration(configuration)
    pair['project_binding'] = dict(method=METHOD,
        configuration_emission_sha256=emission.digest(spec),
        original_physical_input_sha256=bridge.native_sha(request.physical),
        origin_before_service_recoveries_sha256=bridge.native_sha(origin),
        component_request_sha256=emission.digest(request),
        native_results_sha256={key:emission.digest(value) for key,value in pair['thermal_results'].items()},
        orchestrator_implementation_sha256=IMPLEMENTATION_SHA256,
        canonical_useful_need='original_native_M2',
        emission_input_owner='adjusted_native_M2_plus_embedded_loss',
        reference_policy=spec.reference_policy)
    return pair


def _check_native(physical, result, zone_id):
    if (result.get('input_sha256') != bridge.native_sha(physical)
            or result.get('implementation_sha256') != m2.IMPLEMENTATION_SHA256
            or result.get('hours_calculated') != 8760 or result.get('warmup_hours') != 744
            or not isinstance(result.get('hourly'), list) or len(result['hourly']) != 8760):
        raise ValueError('Emission service needs the exact current native8760+744 M2 result.')
    if any(set(row.get('zones', {})) != {zone_id} for row in result['hourly']):
        raise ValueError('Emission native results have a different physical zone inventory.')


def _attainment(physical, thermal):
    from .penb_temperature_control import heating_attainment
    return heating_attainment(physical.zones[0],thermal['hourly'])


def _check_recovered_case(original,current,gains):
    """Only the existing room-recovery quantity and mixture may change."""
    a,b=(value.model_dump(mode='json') for value in (original,current))
    for raw,reference in zip(b['zones'],a['zones']):
        if raw['id']!=reference['id'] or len(raw['hours'])!=len(reference['hours']):
            raise ValueError('Service recovery changed the emission source inventory or clock.')
        for i,(hour,base) in enumerate(zip(raw['hours'],reference['hours'])):
            expected=base['internal_gains_w']+float(gains[raw['id']][(i-744)%8760])*1000.
            if hour['internal_gains_w']!=expected:
                raise ValueError('Emission room recovery amount differs from the current service vector.')
            for row in (hour,base):
                row.pop('internal_gains_w',None)
                row.pop('internal_convective_fraction',None)
    if emission.digest(a)!=emission.digest(b):
        raise ValueError('Service recovery changed a non-recovery physical emission operand.')


def service_input(thermal, configuration, pair):
    """Reconstruct and check the paired service port, never replay a scalar eta.

    Native books are generated internally by this coupling, not accepted as a
    client parameter. Stored result digests detect changed native books, while
    the existing source component independently recomputes every emission row.
    """
    spec = validate_configuration(configuration)
    if spec is None or not isinstance(pair, dict):
        raise ValueError('A source-selected project emission port and native pair are required.')
    if spec.method == PERIOD_METHOD:
        from . import penb_emission_period_main
        return penb_emission_period_main.service_input(thermal, configuration, pair)
    try:
        binding = pair['project_binding']
        if pair['method'] != bridge.METHOD:
            raise ValueError('A different native emission orchestration cannot replace this selected method.')
        original = m2.Building.model_validate(pair['physical_inputs']['original'])
        adjusted = m2.Building.model_validate(pair['physical_inputs']['adjusted'])
        request = prepare_request(original, configuration)
        prepared = bridge.prepare(request)
        if (binding['method'] != METHOD
                or binding['configuration_emission_sha256'] != emission.digest(spec)
                or binding['orchestrator_implementation_sha256'] != IMPLEMENTATION_SHA256
                or binding['component_request_sha256'] != emission.digest(request)
                or pair['input_sha256'] != emission.digest(request)
                or binding['original_physical_input_sha256'] != bridge.native_sha(original)
                or bridge.native_sha(adjusted) != bridge.native_sha(prepared['adjusted'])):
            raise ValueError('Emission pair belongs to different source inputs or implementation.')
        native = pair['thermal_results']
        receipt=pair['source_receipt']
        if (receipt['native_M2_calls']!=2 or receipt['native_engine']!=m2.VERSION
                or receipt['native_implementation_sha256']!=m2.IMPLEMENTATION_SHA256
                or receipt['emission_implementation_sha256']!=emission.IMPLEMENTATION_SHA256
                or receipt['orchestrator_implementation_sha256']!=bridge.IMPLEMENTATION_SHA256
                or receipt['original_physical_input_sha256']!=bridge.native_sha(original)
                or receipt['adjusted_physical_input_sha256']!=bridge.native_sha(adjusted)):
            raise ValueError('The native paired-emission receipt has a different source/runtime.')
        for key,physical in (('original',original),('adjusted',adjusted)):
            _check_native(physical,native[key],spec.zone_id)
            if binding['native_results_sha256'][key] != emission.digest(native[key]):
                raise ValueError('The stored native emission book was changed.')
        if emission.digest(thermal) != emission.digest(native['original']):
            raise ValueError('Canonical useful heating need must remain the original native M2 book.')
        adjustment_sha = prepared['adjustment']['request_sha256']
        ports=[]
        for key,physical,applied in (('original',original,None),('adjusted',adjusted,adjustment_sha)):
            ports.append(emission.ThermalLoadPort(source_basis=request.source_basis,
                zone_id=spec.zone_id,role='actual',period_id=spec.period_id,
                hours=list(range(1,8761)),physical_input_sha256=bridge.native_sha(physical),
                applied_adjustment_sha256=applied,
                heating_output_kwh=[max(row['zones'][spec.zone_id]['power_w'],0.)/1000.
                    for row in native[key]['hourly']]))
        completed = emission.complete_hourly(request.emission,*ports,
            outdoor_temperature_c=[h.temperature_c for h in original.zones[0].hours[744:]],auxiliaries=[])
        if emission.digest(completed) != emission.digest(pair['emission']):
            raise ValueError('Emission rows/totals do not equal the independently reconstructed native ports.')
        rows=completed['hourly'];values=[r['required_emission_input_kwh'] for r in rows]
        if any(not math.isfinite(v) or v<0 for v in values):
            raise ValueError('An emission input port must be finite and nonnegative.')
        totals=completed['totals'];need=totals['original_M2_output_kwh'];required=totals['required_emission_input_kwh']
        audit=dict(method=METHOD,source_norm_sha256=emission.SOURCE_SHA256,
            implementation_sha256=IMPLEMENTATION_SHA256,
            physical_input_sha256=bridge.native_sha(original),
            original_native_result_input_sha256=native['original']['input_sha256'],
            adjusted_native_result_input_sha256=native['adjusted']['input_sha256'],
            configuration_emission_sha256=emission.digest(spec),zone_id=spec.zone_id,
            role='actual',period_id=spec.period_id,original_need_kwh=need,
            adjusted_M2_output_kwh=totals['adjusted_M2_output_kwh'],
            required_emission_input_kwh=required,emission_loss_kwh=totals['emission_loss_kwh'],
            embedded_loss_kwh=totals['embedded_loss_kwh'],
            equivalent_efficiency=need/required if required else None,
            totals=dict(totals),
            adjustment_increment_k=completed['adjustment']['increment_k'],
            legacy_eta_replaced=True,legacy_eta_em_used=False,
            complete8760clock_verified=True,native_pair_rows_recomputed=True,
            original_target_attainment=_attainment(original,native['original']),
            adjusted_target_attainment=_attainment(adjusted,native['adjusted']),
            emission_loss_added_as_room_gain=False,
            source_basis=spec.source_basis.model_dump(mode='json'),
            auxiliary_electricity_absence_basis=spec.auxiliary_absence_basis.model_dump(mode='json'),
            whole_PENB_accepted=False,can_issue=False)
        return dict(emitter_input_kwh={spec.zone_id:values},audit=audit)
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError('Incomplete or malformed native project-emission port.') from exc


def coupled_systems(case, services, configuration, *, legacy_calculator,
        recoverable_case, recovery_audit, is_reference=False, reference_purpose=None,
        progress=None, service_calculator=None):
    spec = validate_configuration(configuration)
    if spec is None:
        return legacy_calculator(case,services,configuration,is_reference=is_reference,
            reference_purpose=reference_purpose,progress=progress)
    if is_reference:
        if reference_purpose not in ('classification','requirement'):
            raise ValueError('A reference emission policy needs its explicit reference purpose.')
        result=legacy_calculator(case,services,configuration,is_reference=True,
            reference_purpose=reference_purpose,progress=progress)
        policy=dict(method=REFERENCE_POLICY,purpose=reference_purpose,
            prescribed_emission_efficiency=.88,actual_corrections_applied=False,
            source_basis=spec.reference_policy_basis.model_dump(mode='json'),
            actual_component_not_inherited=True,can_issue=False)
        result['heating_emission_reference_policy']=policy
        result['systems']['heating_emission_reference_policy']=policy
        return result
    if reference_purpose is not None:
        raise ValueError('An actual heating-emission port cannot use a reference purpose.')
    if spec.method == PERIOD_METHOD:
        if service_calculator is not None:
            raise ValueError('Monthly allocation is not a physical load port for a different hourly service kernel.')
        from . import penb_emission_period_main
        return penb_emission_period_main.coupled_systems(case, services, configuration,
            recovery_audit=recovery_audit, progress=progress)
    # Validate the unmodified source case before spending annual-solver work.
    prepare_request(case,configuration)
    from . import penb_systems
    calculator = service_calculator or penb_systems.calculate
    origin_sha=bridge.native_sha(case)
    gains={z.id:np.zeros(8760) for z in case.zones}
    for iteration in range(14):
        if progress:progress(iteration)
        current=recoverable_case(case,gains,configuration)
        if bridge.native_sha(case)!=origin_sha:
            raise ValueError('Service recovery mutated the original emission source case.')
        _check_recovered_case(case,current,gains)
        request=prepare_request(current,configuration)
        pair=_bind_pair(bridge.calculate(request),request,configuration,case)
        thermal=pair['thermal_results']['original']
        port=service_input(thermal,configuration,pair)
        systems=calculator(thermal,services,configuration,
            reference=False,reference_purpose=None,heating_emission=pair)
        supplied=systems['recoverable_zone_kwh']
        if set(supplied)!=set(gains):
            raise ValueError('Service recovery changed the selected emission zone inventory.')
        next_gains={z:np.asarray(supplied[z],dtype=float) for z in gains}
        if any(v.shape!=(8760,) or not np.all(np.isfinite(v)) for v in next_gains.values()):
            raise ValueError('The paired emission feedback needs complete finite8760 recovery vectors.')
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        if error<1e-6:
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=recovery_audit(case,current,gains),
                applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=iteration+1,
                maximum_recoverable_iteration_difference_kwh=error,
                heating_emission_pair=pair,heating_emission_audit=port['audit'])
        gains=next_gains
    raise ArithmeticError('Paired emission and service recoverable heat did not reach the existing fixed-point tolerance.')
