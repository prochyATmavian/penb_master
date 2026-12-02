"""Two native M2 passes for selected EN15316-2 hourly heating emission.

Only an already-sourced one-zone outdoor heating case is supported. Original
and increased setpoints retain identical geometry, construction/storage,
weather, gains, airflow, control fractions and finite design capacity. This
is an optional component orchestration, not a new whole-PENB acceptance gate.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib
from pathlib import Path
from typing import Literal
from .models import Model
from .penb_normative import Basis
from . import epb_building as m2
from . import penb_emission15316 as emission

METHOD='CSN-EN15316-2:2018-two-pass-M2-one-zone-outdoor-heating-v1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Request(Model):
    method:Literal['CSN-EN15316-2:2018-two-pass-M2-one-zone-outdoor-heating-v1']
    source_basis:Basis
    physical:m2.Building
    emission:emission.HourlySetpointRequest
    auxiliary_absence_basis:Basis


def native_sha(case):
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def _without_heating_setpoints(case):
    raw=case.model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:h.pop('heating_setpoint_c')
    return emission.digest(raw)


def prepare(request:Request|dict):
    r=Request.model_validate(request.model_dump(mode='python') if hasattr(request,'model_dump') else request)
    physical=r.physical;spec=r.emission
    if (len(physical.zones)!=1 or physical.partitions or physical.internal_masses
            or physical.air_links or physical.thermal_links or physical.external_unconditioned
            or physical.directed_airflow is not None):
        raise ValueError('This selected emission composition requires one zone without additional networks.')
    z=physical.zones[0]
    if (z.id!=spec.zone_id or z.unconditioned or z.ground is not None
            or z.pressure_infiltration is not None or z.ventilation_heat_recovery is not None
            or z.reference_ventilation_recovery is not None or z.ventilation_supply_profile is not None
            or z.passive_balanced_heat_recovery is not None or z.active_ahu_supply is not None
            or any(s.boundary!='outdoors' for s in z.surfaces)):
        raise ValueError('Ground, other air/heat networks and non-outdoor boundaries need their own emission composition.')
    if (z.cooling_capacity_w!=0 or any(h.cooling_enabled for h in z.hours)
            or z.heating_capacity_w!=spec.nominal_useful_output_kw*1000.
            or z.heating_convective_fraction!=spec.convective_fraction):
        raise ValueError('Both M2 passes must already use this sourced finite emitter capacity/fraction, with no cooling.')
    if z.warmup_hours!=744 or len(z.hours)!=9504 or spec.hours!=list(range(1,8761)):
        raise ValueError('Use the exact8760-hour standard year with the same744-hour warmup.')
    annual=z.hours[744:]
    if any((h.month,h.hour_ending)!=(d.month,d.hour+1) for h,d in
            zip(annual,(datetime(2001,1,1)+timedelta(hours=i) for i in range(8760)))):
        raise ValueError('M2 weather/setpoints must retain the canonical non-leap standard-time clock.')
    if any(a.model_dump(mode='json')!=b.model_dump(mode='json') for a,b in zip(z.hours[:744],annual[-744:])):
        raise ValueError('Warmup must repeat the last744 source hours of the same physical year.')
    if [h.heating_setpoint_c for h in annual]!=spec.original_heating_setpoint_c:
        raise ValueError('Requested original setpoints differ from the actual M2 source input.')
    original_sha=native_sha(physical)
    if original_sha!=spec.base_m2_input_sha256:
        raise ValueError('Emission request belongs to a different physical source case.')
    prepared=emission.prepare_hourly_setpoint(spec)
    raw=physical.model_dump(mode='json')
    target=prepared['heating_setpoint_c']
    for i,h in enumerate(raw['zones'][0]['hours']):
        h['heating_setpoint_c']=target[(i-744)%8760]
    adjusted=m2.Building.model_validate(raw)
    identity=_without_heating_setpoints(physical)
    if _without_heating_setpoints(adjusted)!=identity:
        raise ValueError('A non-setpoint physical operand changed during emission preparation.')
    return dict(request=r,original=physical,adjusted=adjusted,adjustment=prepared,
        source_receipt=dict(original_physical_input_sha256=original_sha,
            adjusted_physical_input_sha256=native_sha(adjusted),
            unchanged_non_setpoint_operands_sha256=identity,
            adjustment_request_sha256=prepared['request_sha256'],
            only_heating_setpoints_changed=True,capacity_and_convective_fraction_inherited=True,
            source_norm_sha256=emission.SOURCE_SHA256,native_M2_calls=0))


def _port(r,physical,result,adjustment):
    if (result.get('input_sha256')!=native_sha(physical)
            or result.get('implementation_sha256')!=m2.IMPLEMENTATION_SHA256
            or result.get('hours_calculated')!=8760 or result.get('warmup_hours')!=744
            or not isinstance(result.get('hourly'),list) or len(result['hourly'])!=8760):
        raise ValueError('The current native M2 result does not bind the exact prepared input/runtime/clock.')
    zid=r.emission.zone_id
    if any(set(h['zones'])!={zid} for h in result['hourly']):
        raise ValueError('The M2 result changed the physical zone inventory.')
    return emission.ThermalLoadPort(source_basis=r.source_basis,zone_id=zid,
        role=r.emission.role,period_id=r.emission.period_id,hours=r.emission.hours,
        physical_input_sha256=native_sha(physical),applied_adjustment_sha256=adjustment,
        heating_output_kwh=[max(h['zones'][zid]['power_w'],0.)/1000. for h in result['hourly']])


def calculate(request:Request|dict):
    prepared=prepare(request);r=prepared['request']
    calculate=m2.calculate
    original=calculate(prepared['original'],include_hourly=True)
    if m2.calculate is not calculate:raise ValueError('Native M2 implementation changed between emission passes.')
    adjusted=calculate(prepared['adjusted'],include_hourly=True)
    ports=[_port(r,prepared['original'],original,None),
        _port(r,prepared['adjusted'],adjusted,prepared['adjustment']['request_sha256'])]
    exterior=[h.temperature_c for h in prepared['original'].zones[0].hours[744:]]
    completed=emission.complete_hourly(r.emission,*ports,outdoor_temperature_c=exterior,auxiliaries=[])
    zid=r.emission.zone_id
    # Report comfort shortfall separately: a capacity-limited M2 response is
    # an attained load, never proof that the higher target was maintained.
    from .penb_temperature_control import heating_attainment
    target_attainment=heating_attainment(prepared['adjusted'].zones[0],adjusted['hourly'])
    shortfall=target_attainment['hourly_shortfalls']
    receipt={**prepared['source_receipt'], 'native_M2_calls':2,
        'native_engine':m2.VERSION,'native_implementation_sha256':m2.IMPLEMENTATION_SHA256,
        'emission_implementation_sha256':emission.IMPLEMENTATION_SHA256,
        'orchestrator_implementation_sha256':IMPLEMENTATION_SHA256,
        'original_native_result_input_sha256':original['input_sha256'],
        'adjusted_native_result_input_sha256':adjusted['input_sha256'],
        'adjusted_target_not_attained_hours':len(shortfall),
        'maximum_adjusted_target_shortfall_k':max((v['shortfall_k'] for v in shortfall),default=0.),
        'auxiliary_electricity_absence_source':r.auxiliary_absence_basis.model_dump(mode='json')}
    return dict(method=METHOD,input_sha256=emission.digest(r),source_receipt=receipt,
        emission=completed,adjusted_target_shortfalls=shortfall,
        # Full native books are retained for independent replay rather than
        # replaced by a supplied annual total or a scalar efficiency.
        thermal_results=dict(original=original,adjusted=adjusted),
        physical_inputs=dict(original=prepared['original'].model_dump(mode='json'),
            adjusted=prepared['adjusted'].model_dump(mode='json')),
        upstream_M2_acceptance_is_separate=True,
        whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,source_norm_sha256=emission.SOURCE_SHA256,
        input=Request.model_json_schema(),native_M2_calls_per_calculation=2,
        supported='Source-bound one-zone outdoor heating, original finite emitter capacity/fraction; same8760+744 clock, no emission auxiliaries, explicit higher-setpoint M2 response and embedded loss.',
        unsupported=['Cooling, ground, multiple zones or additional room/air networks',
            'Active/passive AHU, pressure infiltration and emission auxiliary schedules',
            'Automatic national parameter selection or whole-PENB method acceptance'],
        default_assessment_changed=False,can_issue=False)
