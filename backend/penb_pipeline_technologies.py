"""Fresh annual composition of the selected source-bound cooling components.

This module adds no generation equation or inferred priority controller. The
source owner explicitly supplies every pre-operation assignment and f_op;
native room sensible loads come from this exact Building/thermal result.
It returns energy ports for the main ledger, before PV or any legal weighting.
"""
from __future__ import annotations

import calendar
import hashlib
import math
from numbers import Real
from pathlib import Path
import sys
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from . import epb_building
from . import penb_cooling_network as network
from . import penb_cooling_generation as generation
from .penb_cooling_heat_reuse import Design as HeatReuseDesign

METHOD='source-bound-annual-cooling-network-generation-1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
YEAR,WARMUP=8760,744
Role=Literal['actual','classification','requirement']
Clock=Literal['hourly_nonleap_local_standard_time_no_DST']
Vector=Annotated[list[network.Energy],Field(min_length=YEAR,max_length=YEAR)]


class AnnualCoolingRoom(Model):
    zone_id: network.Identifier
    source_basis: Basis
    emission_basis: Basis
    emission_loss_kwh: Vector
    emission_auxiliary_kwh: Vector


class CoolingOperation(Model):
    hour_of_year: int=Field(strict=True,ge=1,le=YEAR)
    source_basis: Basis
    dispatch_basis: Basis
    operation_basis: Basis
    assigned_before_operation_kwh: network.Energy
    operation_fraction: network.Fraction
    auxiliary: generation.ExternalControls


class ExternalAHUHour(Model):
    hour_of_year: int=Field(strict=True,ge=1,le=YEAR)
    required_thermal_kwh: network.Energy


class ExternalAHUCoolingResult(Model):
    """Explicit actual M5-8 exchange, never substituted by room sensible need."""
    ahu_id: network.Identifier
    source_basis: Basis
    source_calculation_method: str=Field(min_length=5,max_length=500)
    thermal_coupling_basis: Basis
    load_boundary: Literal['actual_AHU_cooling_exchange_from_M5_8_not_room_need']
    role: Role
    physical_input_sha256: network.Digest
    services_sha256: network.Digest
    period_id: network.Identifier
    calendar: Clock
    interval_seconds: Literal[3600]
    served_zone_ids: list[network.Identifier]=Field(min_length=1,max_length=20)
    hourly: list[ExternalAHUHour]=Field(min_length=YEAR,max_length=YEAR)

    @model_validator(mode='after')
    def clock(self):
        if [r.hour_of_year for r in self.hourly]!=list(range(1,YEAR+1)):
            raise ValueError('AHU exchange must have its own exact continuous8760 hourly clock.')
        if len(set(self.served_zone_ids))!=len(self.served_zone_ids):
            raise ValueError('An AHU served zone may not be listed twice.')
        return self


class AnnualCooling(Model):
    method: Literal['source-bound-annual-cooling-network-generation-1']
    system_id: network.Identifier
    source_basis: Basis
    network_method_selection_basis: Basis
    generation_method_selection_basis: Basis
    role: Role
    physical_input_sha256: network.Digest
    services_sha256: network.Digest
    period_id: network.Identifier
    calendar: Clock
    clock_basis: Basis
    warmup: Literal['repeat_final_744_hours_of_same_year']
    network: network.Network
    compressor: generation.Compressor
    rooms: list[AnnualCoolingRoom]=Field(max_length=20)
    # Each key requires the complete matching external result, not a label
    # approving an AHU or a conversion of room load to coil extraction.
    AHU_result_sha256: dict[network.Identifier,network.Digest]
    operations: list[CoolingOperation]=Field(min_length=YEAR,max_length=YEAR)
    heat_reuse: HeatReuseDesign | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def scope(self):
        if self.heat_reuse is not None and (self.role != 'actual' or self.heat_reuse.source_system_id != self.system_id):
            raise ValueError('Odpadní teplo se váže na vlastní hodnocený chladicí zdroj; do reference se nekopíruje.')
        if len({r.zone_id for r in self.rooms})!=len(self.rooms):
            raise ValueError('Cooling room loads must have unique zone identities.')
        if [r.hour_of_year for r in self.operations]!=list(range(1,YEAR+1)):
            raise ValueError('Cooling operation needs all8760 explicit ordered hours, with no repeated/omitted interval.')
        if not self.rooms and not self.AHU_result_sha256:
            raise ValueError('Declare the actual room or AHU even for an all-zero year.')
        if isinstance(self.network,network.DXRoom) and (len(self.rooms)!=1 or self.AHU_result_sha256):
            raise ValueError('Annual DXroom supports exactly one room and no AHU.')
        if isinstance(self.network,network.DXAHU) and (len(self.AHU_result_sha256)!=1 or self.rooms):
            raise ValueError('Annual DXAHU supports exactly one bound actual AHU exchange and no room substitution.')
        return self


def _number(value,label):
    if isinstance(value,bool) or not isinstance(value,Real) or not math.isfinite(float(value)):
        raise ValueError(label+' must be a current finite numeric operand.')
    return float(value)


def _close(a,b,label):
    a,b=_number(a,label),_number(b,label)
    # Native annual totals accumulate up to8760 positive hourly terms;
    # this is a floating-point accumulation budget, not a normative tolerance.
    if abs(a-b)>16*YEAR*sys.float_info.epsilon*max(1.,abs(a),abs(b)):
        raise ValueError(label+' is inconsistent with the current native thermal rows.')


def _current_case(c,case,thermal,services,role):
    if role!=c.role:
        raise ValueError('Cooling profile is not the current server-selected actual/reference role.')
    if not isinstance(case,epb_building.Building):
        raise ValueError('Annual cooling needs the current typed native Building, not a cached summary.')
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    native=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if native!=c.physical_input_sha256 or thermal.get('input_sha256')!=native:
        raise ValueError('Annual cooling profile and thermal result must bind this exact current physical input.')
    if thermal.get('engine')!=epb_building.VERSION or thermal.get('implementation_sha256')!=epb_building.IMPLEMENTATION_SHA256:
        raise ValueError('Annual cooling requires the current native thermal engine and implementation revision.')
    if type(thermal.get('hours_calculated')) is not int or thermal['hours_calculated']!=YEAR or thermal.get('warmup_hours')!=WARMUP:
        raise ValueError('Native thermal result needs8760 evaluation and744 warmup hours.')
    if not isinstance(services,dict) or network.digest(services)!=c.services_sha256:
        raise ValueError('Annual cooling service hash does not match the current service input.')
    zone_map={z.id:z for z in case.zones}
    if not isinstance(services.get('zones'),dict) or set(services['zones'])!=set(zone_map):
        raise ValueError('Annual cooling services must preserve all actual physical zone identities.')
    expected=[(m,h) for m in range(1,13) for _ in range(calendar.monthrange(2001,m)[1]) for h in range(1,25)]
    annual={}
    for z in case.zones:
        hours=z.hours[WARMUP:]
        if z.warmup_hours!=WARMUP or len(z.hours)!=YEAR+WARMUP or len(hours)!=YEAR:
            raise ValueError('Each native zone needs its own9504-hour initialized input.')
        if [(h.month,h.hour_ending) for h in hours]!=expected:
            raise ValueError('Native cooling input must preserve all8760 nonleap standard-time calendar slots.')
        if any(a.model_dump(mode='python')!=b.model_dump(mode='python') for a,b in zip(z.hours[:WARMUP],hours[-WARMUP:])):
            raise ValueError('Cooling warmup must repeat the final744 hours of this same annual input.')
        annual[z.id]=hours
    rooms={r.zone_id:r for r in c.rooms}
    if set(rooms)-set(zone_map):raise ValueError('Cooling profile names a room absent from the physical case.')
    if any(zone_map[zid].unconditioned or zone_map[zid].cooling_capacity_w<=0 for zid in rooms):
        raise ValueError('A served cooling room requires active physical cooling capacity.')
    rows=thermal.get('hourly')
    if not isinstance(rows,list) or len(rows)!=YEAR:
        raise ValueError('Annual cooling requires the complete native8760 hourly thermal output.')
    needs={key:[] for key in zone_map}
    for i,row in enumerate(rows):
        if not isinstance(row,dict) or not isinstance(row.get('zones'),dict) or set(row['zones'])!=set(zone_map):
            raise ValueError('Each thermal row must retain the actual physical zone set.')
        for zid,z in zone_map.items():
            if not isinstance(row['zones'][zid],dict):
                raise ValueError('A native thermal room result must be a current operand mapping.')
            power=_number(row['zones'][zid].get('power_w'),'Hourly native room power')
            if power<0 and (not annual[zid][i].cooling_enabled or -power>z.cooling_capacity_w+1e-6):
                raise ValueError('Native room cooling exceeds the explicit service schedule or physical room capacity.')
            needs[zid].append(-power/1000 if power<0 else 0.)
    totals={zid:math.fsum(q) for zid,q in needs.items()}
    reports=thermal.get('zones')
    if not isinstance(reports,list) or len(reports)!=len(zone_map) or any(not isinstance(r,dict) for r in reports) or {r.get('id') for r in reports}!=set(zone_map):
        raise ValueError('Native annual thermal report must preserve the same zone identities.')
    for row in reports:_close(row.get('annual_cooling_need_kwh'),totals[row['id']],'Annual zonal cooling need')
    _close(thermal.get('annual_cooling_need_kwh'),math.fsum(totals.values()),'Annual whole-building cooling need')
    if isinstance(c.network,network.DXRoom):
        zid=c.rooms[0].zone_id
        if any(h.cooling_setpoint_c!=c.network.room_cooling_setpoint_c for h in annual[zid]):
            raise ValueError('Constant DXroom network setpoint must match the actual hourly room controller.')
    return case,zone_map,annual,needs


def _current_ahus(c,reports,zone_map):
    if not isinstance(reports,list):raise ValueError('AHU exchange results must be an explicit typed list, including an empty list.')
    typed=[ExternalAHUCoolingResult.model_validate(r.model_dump(mode='python')
        if isinstance(r,ExternalAHUCoolingResult) else r) for r in reports]
    if len({r.ahu_id for r in typed})!=len(typed) or {r.ahu_id for r in typed}!=set(c.AHU_result_sha256):
        raise ValueError('Every declared AHU requires its own unique actual exchange result; no missing or extra AHU.')
    for r in typed:
        if any(getattr(c,key)!=getattr(r,key) for key in ('role','physical_input_sha256','services_sha256','period_id','calendar')):
            raise ValueError('AHU exchange belongs to another role, physical input, services or calendar period.')
        if network.digest(r.model_dump(mode='json'))!=c.AHU_result_sha256[r.ahu_id]:
            raise ValueError('AHU exchange does not match its exact declared current result hash.')
        if set(r.served_zone_ids)-set(zone_map):raise ValueError('AHU exchange serves a zone outside the native physical case.')
    return typed


def calculate_annual_cooling(profile: AnnualCooling | dict, *, case: epb_building.Building,
        thermal: dict, services: dict, role: Role,
        ahu_results: list[ExternalAHUCoolingResult | dict] | None=None):
    """8760 exact network→actual compressor→network energy-port composition.

    ``role`` comes from the server's current calculation context. Missing
    assignments, f_op, controls or AHU exchange never fall back to a scalar.
    External AHU output is hash/clock bound; its own M5-8 physics is not
    calculated or endorsed here. No legal reference suppression is inferred.
    """
    c=AnnualCooling.model_validate(profile.model_dump(mode='python') if isinstance(profile,AnnualCooling) else profile)
    if not isinstance(thermal,dict):raise ValueError('Annual cooling needs a native thermal result mapping.')
    physical,zones,annual,needs=_current_case(c,case,thermal,services,role)
    ahus=_current_ahus(c,[] if ahu_results is None else ahu_results,zones)
    first_annual=annual[physical.zones[0].id]
    context=dict(system_id=c.system_id,role=c.role,physical_input_sha256=c.physical_input_sha256,
        services_sha256=c.services_sha256,period_id=c.period_id,calendar=c.calendar,interval_seconds=3600)
    rows=[]
    for i,operation in enumerate(c.operations):
        nr=network.HourRequest(method=network.METHOD,**context,hour_of_year=i+1,
            source_basis=c.source_basis,method_selection_basis=c.network_method_selection_basis,
            clock_basis=c.clock_basis,distribution_count=1,cooling_storage='absent',network=c.network,
            rooms=[network.RoomLoad(zone_id=r.zone_id,source_basis=r.source_basis,emission_basis=r.emission_basis,
                sensible_need_kwh=needs[r.zone_id][i],emission_loss_kwh=r.emission_loss_kwh[i],
                emission_auxiliary_kwh=r.emission_auxiliary_kwh[i]) for r in c.rooms],
            ahus=[network.AHULoad(ahu_id=r.ahu_id,source_basis=r.source_basis,
                required_thermal_kwh=r.hourly[i].required_thermal_kwh,load_boundary=r.load_boundary) for r in ahus])
        prepared=network.prepare(nr)
        gi=generation.GenerationInterval(method=generation.METHOD,**context,hour_of_year=i+1,
            method_selection_basis=c.generation_method_selection_basis,network_request_sha256=prepared['request_sha256'],
            compressor=c.compressor,operating=generation.OperatingInterval(source_basis=operation.source_basis,
                dispatch_basis=operation.dispatch_basis,operation_basis=operation.operation_basis,
                ambient_dry_bulb_c=first_annual[i].temperature_c,
                required_generator_outlet_c=prepared['generator_required_outlet_c'],
                assigned_before_operation_kwh=operation.assigned_before_operation_kwh,
                assignment_boundary='generator_extraction_before_single_f_op_multiplier_not_delivered_room_energy',
                operation_fraction=operation.operation_fraction,free_cooling='absent',heat_reuse='absent',source_count=1),
            auxiliary=operation.auxiliary)
        composed=generation.network_response(nr,gi)
        complete=composed['network'];gen=composed['generation'];electric=complete['electricity_components_kwh']
        rows.append(dict(hour_of_year=i+1,month=first_annual[i].month,hour_ending=first_annual[i].hour_ending,
            room_need_kwh=prepared['requested_room_sensible_kwh'],AHU_need_kwh=prepared['requested_AHU_thermal_kwh'],
            emission_loss_kwh=prepared['upstream_emission_loss_kwh'],distribution_loss_kwh=prepared['distribution_loss_kwh'],
            auxiliary_heat_to_water_kwh=prepared['auxiliary_heat_to_water_kwh'],
            generator_required_heat_kwh=prepared['generator_required_heat_kwh'],
            assigned_before_operation_kwh=operation.assigned_before_operation_kwh,operation_fraction=operation.operation_fraction,
            generator_removed_heat_kwh=gen['removed_heat_kwh'],compressor_electricity_kwh=electric['generator'],
            external_generation_auxiliary_kwh=electric['external_generation_auxiliary'],
            distribution_auxiliary_kwh=electric['distribution_auxiliary'],emission_auxiliary_kwh=electric['emission_auxiliary'],
            electricity_kwh=complete['total_external_electricity_kwh'],rejected_heat_kwh=gen['rejected_heat_kwh'],
            zone_extracted_kwh=complete['zone_extracted_kwh'],unmet_zone_sensible_kwh=complete['unmet_zone_sensible_kwh'],
            AHU_extracted_kwh=complete['AHU_extracted_kwh'],unmet_AHU_thermal_kwh=complete['unmet_AHU_thermal_kwh'],
            unmet_room_need_kwh=math.fsum(complete['unmet_zone_sensible_kwh'].values()),
            unmet_AHU_need_kwh=math.fsum(complete['unmet_AHU_thermal_kwh'].values()),
            capacity_shortfall=complete['capacity_shortfall'],eer=gen['eer'],
            maximum_before_operation_kwh=gen['maximum_before_operation_kwh'],
            network_request_sha256=prepared['request_sha256'],generation_input_sha256=gen['input_sha256']))
    keys=[k for k,v in rows[0].items() if k.endswith('_kwh') and not isinstance(v,dict)
        and k!='maximum_before_operation_kwh']
    total={key:math.fsum(r[key] for r in rows) for key in keys}
    monthly=[dict(month=m,**{key:math.fsum(r[key] for r in rows if r['month']==m) for key in keys}) for m in range(1,13)]
    return dict(method=METHOD,role=c.role,system_id=c.system_id,period_id=c.period_id,calendar=c.calendar,
        hourly=rows,annual=total,monthly=monthly,
        **(dict(heat_reuse_design=c.heat_reuse.model_dump(mode='json')) if c.heat_reuse is not None else {}),
        zones={r.zone_id:dict(room_need_kwh=math.fsum(needs[r.zone_id]),
            extracted_kwh=math.fsum(row['zone_extracted_kwh'][r.zone_id] for row in rows),
            unmet_kwh=math.fsum(row['unmet_zone_sensible_kwh'][r.zone_id] for row in rows)) for r in c.rooms},
        binding=dict(profile_sha256=network.digest(c.model_dump(mode='json')),physical_input_sha256=c.physical_input_sha256,
            services_sha256=c.services_sha256,thermal_hourly_sha256=network.digest(thermal['hourly']),
            implementation_sha256=IMPLEMENTATION_SHA256,
            network_implementation_sha256=network.IMPLEMENTATION_SHA256,
            generation_implementation_sha256=generation.IMPLEMENTATION_SHA256,
            native_engine=thermal['engine'],native_implementation_sha256=thermal['implementation_sha256'],
            AHU_result_sha256=c.AHU_result_sha256),
        audit=dict(evaluated_hours=YEAR,warmup_hours_checked=WARMUP,source_native_input_hours=YEAR+WARMUP,
            operation_assignment='external_source_prescribed_before_single_operation_fraction',
            method_sequence=['network.prepare','generation.network_response','network.complete'],
            network_source=network.SOURCE,generation_source=generation.SOURCE,
            source_methods=dict(network=network.METHOD,generation=generation.METHOD),
            capacity_shortfall_hours=sum(r['capacity_shortfall'] for r in rows),
            unserved_physical_zone_ids=sorted(set(zones)-{r.zone_id for r in c.rooms}),
            electricity_owner='Cooling generator plus external generation/distribution/emission auxiliaries; pre-PV',
            source_facts='Explicit declared operands; authenticity is handled by the upstream source-review pipeline.',
            limitations=['No inferred dispatch/priority or cycling controller.','No legal Czech reference selection or residential suppression.',
                'No predicted room/AHU attained temperatures or redistribution of losses under capacity limitation.',
                'External AHU exchange is context/hash bound; its M5-8 physics and active-supply thermal coupling remain external.',
                'No recovered-heat credit, storage, PV, legal carrier factors or issuing decision.']))


def contract():
    return dict(method=METHOD,profile=AnnualCooling.model_json_schema(),external_AHU=ExternalAHUCoolingResult.model_json_schema(),
        required_runtime_inputs=['current typed epb_building.Building','fresh native thermal8760 result',
            'exact current services','server-selected role','external AHU exchange results when declared'],
        selected_components=dict(network=network.METHOD,generation=generation.METHOD))
