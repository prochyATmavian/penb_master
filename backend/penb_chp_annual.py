"""Source-bound annual heat-led mCHP dispatch and physical electricity bus.

This is an opt-in composition of the existing EN15316-4-4 product method.
It does not change that method, choose a national reference generator or turn
CHP electricity into PV. The complete production fuel, useful heat, gross or
NET product electricity, external auxiliaries and grid ports stay separate.
The caller supplies CURRENT downstream generator-side requirements and the
electrical service book before this generator/PV/storage allocation. Czech
Edel/EPnren accounting is a separate operator, not this physical balance.
"""
from __future__ import annotations

import calendar
import hashlib
import math
from numbers import Real
from pathlib import Path
import sys
from typing import Annotated,Literal

from pydantic import Field,model_validator

from .models import Model
from .penb_normative import Basis
from . import epb_building,penb_chp,penb_fuel_basis
from .epb_workbench import canonical

METHOD='source-bound-annual-heat-led-mCHP-physical-ports-1'
YEAR,WARMUP=8760,744
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Role=Literal['actual','classification','requirement']
HeatUse=Literal['heating','dhw','humidity']
ElectricUse=Literal['heating','dhw','cooling','ventilation','lighting','humidity']
USES={'heating','dhw','cooling','ventilation','lighting','humidity'}
Digest=Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]


def digest(value):return hashlib.sha256(canonical(value)).hexdigest()


class AnnualCHP(Model):
    method: Literal['source-bound-annual-heat-led-mCHP-physical-ports-1']
    system_id: str=Field(min_length=1,max_length=100)
    source_basis: Basis
    role: Role
    physical_input_sha256: Digest
    services_sha256: Digest
    period_id: str=Field(min_length=1,max_length=100)
    calendar: Literal['hourly_nonleap_local_standard_time_no_DST']
    clock_basis: Basis
    warmup: Literal['repeat_final_744_hours_of_same_year']
    profile: penb_chp.DemandProfile
    availability: list[Annotated[bool,Field(strict=True)]]=Field(min_length=YEAR,max_length=YEAR,strict=True)
    availability_basis: Basis
    # The selected controller is explicit M10-8 input, not an inferred norm
    # default, a result-fitted duty cycle, a heat dump or an accumulator.
    controller: Literal['heat_led_continuous_standby_below_minimum_no_heat_store']
    controller_basis: Basis
    heat_service_priority: list[HeatUse]=Field(min_length=1,max_length=3)
    generator_heat_boundary: Literal['current_generator_side_after_emission_distribution_and_storage']
    heat_requirements_basis: Basis
    all_heat_recipients_inside_assessed_building_basis: Basis
    electrical_service_priority: list[ElectricUse]=Field(min_length=6,max_length=6)
    electrical_dispatch_basis: Basis
    electrical_dispatch_stage: Literal['usable_NET_CHP_before_PV_or_electric_storage']
    electrical_load_boundary: Literal['EPB_services_excluding_this_CHP_internal_auxiliaries']
    fuel_carrier: str=Field(min_length=1,max_length=100)
    fuel_carrier_basis: Basis
    fuel_hhv_lhv_ratio: float | None=Field(default=None,strict=True,ge=1,le=1.5,allow_inf_nan=False)
    fuel_conversion_basis: Basis | None=None

    @model_validator(mode='after')
    def boundaries(self):
        expected={'actual':'actual','classification':'classification_reference','requirement':'requirement_reference'}[self.role]
        if self.profile.role!=expected:
            raise ValueError('Annual CHP role requires its own actual/classification/requirement product profile.')
        if len(set(self.heat_service_priority))!=len(self.heat_service_priority):
            raise ValueError('Thermal services must have unique explicit dispatch priorities.')
        if len(set(self.electrical_service_priority))!=6 or set(self.electrical_service_priority)!=USES:
            raise ValueError('All six EPB electric end uses need an exact unique dispatch priority.')
        if any(type(v) is not bool for v in self.availability):
            raise ValueError('Every availability slot must be a real boolean.')
        gross=self.profile.fuel_energy_basis=='gross_calorific_value'
        if gross!=(self.fuel_hhv_lhv_ratio is not None and self.fuel_conversion_basis is not None):
            raise ValueError('HHV fuel needs its sourced HHV/LHV ratio; LHV fuel must not be converted twice.')
        if not gross and (self.fuel_hhv_lhv_ratio is not None or self.fuel_conversion_basis is not None):
            raise ValueError('LHV fuel must not declare an extra fuel conversion.')
        return self


def _number(value,label):
    if isinstance(value,bool) or not isinstance(value,Real) or not math.isfinite(float(value)):
        raise ValueError(label+' must be finite numeric source data, not text or boolean.')
    return float(value)


def _vector(value,label):
    if not isinstance(value,(list,tuple)) or len(value)!=YEAR:
        raise ValueError(label+' must contain all8760 source-bound hourly values.')
    values=[_number(v,label) for v in value]
    if any(v<0 for v in values):raise ValueError(label+' cannot contain negative energy.')
    return values


def _close(a,b,label):
    a,b=_number(a,label),_number(b,label)
    if abs(a-b)>16*YEAR*sys.float_info.epsilon*max(1.,abs(a),abs(b)):
        raise ValueError(label+' violates the current annual/physical energy balance.')


def allocate_electric_terminal(source, loads, non_epb_load):
    """Allocate one committed terminal interval; loads are in source priority order."""
    electric=source['electric_output_kwh'];aux=source['auxiliary_electricity_kwh']
    usable=max(source['net_electric_terminal_kwh'],0.)
    aux_grid=max(-source['net_electric_terminal_kwh'],0.)
    remaining=usable;own={};grid={}
    for use, demand in loads.items():
        own[use]=min(demand,remaining);remaining-=own[use]
        grid[use]=demand-own[use]
    other_own=min(non_epb_load,remaining);remaining-=other_own
    other_grid=non_epb_load-other_own
    epb_grid=math.fsum(grid.values());epb_own=math.fsum(own.values())
    total_grid=math.fsum([epb_grid,other_grid,aux_grid])
    residual=math.fsum([electric,total_grid])-math.fsum([
        math.fsum(loads.values()),non_epb_load,aux,remaining])
    _close(residual,0.,'CHP product-electricity/import/load/aux/export bus')
    return dict(external_generator_auxiliary_kwh=aux,usable_NET_electricity_kwh=usable,
        generator_auxiliary_grid_input_kwh=aux_grid,EPB_self_use_kwh=epb_own,
        non_EPB_self_use_kwh=other_own,physical_grid_export_kwh=remaining,
        EPB_grid_input_kwh=epb_grid,non_EPB_grid_input_kwh=other_grid,total_grid_input_kwh=total_grid,
        electric_self_use_by_service_kwh=own,residual_EPBelectric_by_service_kwh=grid,
        electric_bus_balance_residual_kwh=residual)


def _current_case(profile,case,thermal,services,role):
    if role!=profile.role:raise ValueError('Annual CHP is not this server-selected assessment role.')
    if not isinstance(thermal,dict):raise ValueError('CHP needs the complete current native thermal result mapping.')
    if not isinstance(case,epb_building.Building):raise ValueError('CHP needs the current typed native Building.')
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    native=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if native!=profile.physical_input_sha256 or thermal.get('input_sha256')!=native:
        raise ValueError('CHP profile and current native thermal result have different physical input hashes.')
    if thermal.get('engine')!=epb_building.VERSION or thermal.get('implementation_sha256')!=epb_building.IMPLEMENTATION_SHA256:
        raise ValueError('Annual CHP requires the current native thermal engine revision.')
    if type(thermal.get('hours_calculated')) is not int or thermal['hours_calculated']!=YEAR or thermal.get('warmup_hours')!=WARMUP:
        raise ValueError('Native result must contain8760 evaluation and744 warmup hours.')
    zones={z.id:z for z in case.zones}
    if not isinstance(services,dict) or digest(services)!=profile.services_sha256:
        raise ValueError('Annual CHP services are not the declared current source input.')
    if not isinstance(services.get('zones'),dict) or set(services['zones'])!=set(zones):
        raise ValueError('CHP service input must preserve the complete physical zone inventory.')
    expected=[(m,h) for m in range(1,13) for _ in range(calendar.monthrange(2001,m)[1]) for h in range(1,25)]
    for zone in case.zones:
        hours=zone.hours[WARMUP:]
        if zone.warmup_hours!=WARMUP or len(zone.hours)!=YEAR+WARMUP or [(h.month,h.hour_ending) for h in hours]!=expected:
            raise ValueError('Each CHP physical room needs the exact initialized9504-hour nonleap clock.')
        if any(a.model_dump(mode='python')!=b.model_dump(mode='python') for a,b in zip(zone.hours[:WARMUP],hours[-WARMUP:])):
            raise ValueError('CHP warmup must repeat the final744 input hours of the same year.')
    if profile.profile.recoverable_zone_id is not None and profile.profile.recoverable_zone_id not in zones:
        raise ValueError('Recoverable CHP losses need an actually present receiving physical room.')
    rows=thermal.get('hourly')
    if not isinstance(rows,list) or len(rows)!=YEAR:raise ValueError('Missing current native8760 thermal rows.')
    heating={z:0. for z in zones};cooling={z:0. for z in zones}
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get('zones'),dict) or set(row['zones'])!=set(zones):
            raise ValueError('Every current native result row must preserve all physical zones.')
        for zid in zones:
            if not isinstance(row['zones'][zid],dict):raise ValueError('Every native CHP room result must be an operand mapping.')
            power=_number(row['zones'][zid].get('power_w'),'Native zone power')
            heating[zid]+=max(power,0.)/1000;cooling[zid]+=max(-power,0.)/1000
    reports=thermal.get('zones')
    if not isinstance(reports,list) or len(reports)!=len(zones) or any(not isinstance(r,dict) for r in reports) or {r.get('id') for r in reports}!=set(zones):
        raise ValueError('Native annual report has a different physical room inventory.')
    for report in reports:
        _close(report.get('annual_heating_need_kwh'),heating[report['id']],'Native annual room heating')
        _close(report.get('annual_cooling_need_kwh'),cooling[report['id']],'Native annual room cooling')
    _close(thermal.get('annual_heating_need_kwh'),math.fsum(heating.values()),'Native annual building heating')
    _close(thermal.get('annual_cooling_need_kwh'),math.fsum(cooling.values()),'Native annual building cooling')
    return case


def calculate_annual_chp(profile:AnnualCHP|dict,*,case:epb_building.Building,thermal:dict,
        services:dict,role:Role,generator_heat_by_service:dict,electrical_load_by_service:dict,
        non_epb_load_kwh:list):
    """Current downstream ports → continuous/standby source → physical bus.

    A nonzero backup port is an unmet CHP share, never a fabricated boiler
    result. The main composition must actually supply it or report unmet
    demand. No weighted credit, Edel, primary energy or national reference
    substitution is calculated here.
    """
    c=AnnualCHP.model_validate(profile.model_dump(mode='python') if isinstance(profile,AnnualCHP) else profile)
    _current_case(c,case,thermal,services,role)
    if not isinstance(generator_heat_by_service,dict) or set(generator_heat_by_service)!=set(c.heat_service_priority):
        raise ValueError('Actual generator heat requirements must exactly match the selected thermal service inventory.')
    if not isinstance(electrical_load_by_service,dict) or set(electrical_load_by_service)!=USES:
        raise ValueError('An explicit current electric load book for all six services is required.')
    heat={key:_vector(generator_heat_by_service[key],'Generator heat/'+key) for key in c.heat_service_priority}
    loads={key:_vector(electrical_load_by_service[key],'Electric service/'+key) for key in c.electrical_service_priority}
    other=_vector(non_epb_load_kwh,'Non-EPB electrical load')
    component_role={'actual':'actual','classification':'classification_reference','requirement':'requirement_reference'}[role]
    intervals=[];needs=[];controller_modes=[]
    for i in range(YEAR):
        need=math.fsum(row[i] for row in heat.values());needs.append(need)
        if not math.isfinite(need):raise ValueError('CHP combined thermal requirement is not finite.')
        enabled=c.availability[i]
        below=0<need<c.profile.minimum_continuous_thermal_output_kw
        assigned=0. if below else need
        standby=1. if enabled and assigned==0 else 0.
        intervals.append(penb_chp.DemandInterval(id=str(i+1),duration_hours=1.,requested_heat_kwh=assigned,
            demand_basis=c.heat_requirements_basis,available=enabled,availability_basis=c.availability_basis,
            standby_hours=standby,standby_time_basis=c.controller_basis))
        controller_modes.append('deenergized' if not enabled else 'below_minimum_standby_backup' if below else 'standby' if not need else 'continuous')
    component=penb_chp.calculate_demand(penb_chp.DemandRequest(method=penb_chp.DEMAND_METHOD,
        role=component_role,profile=c.profile,intervals=intervals))
    source_fuel=[r['fuel_input_kwh'] for r in component['intervals']]
    fuel_lhv,conversion=penb_fuel_basis.to_net(source_fuel,c.profile.fuel_energy_basis,c.fuel_hhv_lhv_ratio)
    rows=[];series={k:[] for k in ['fuel_input_source_basis_kwh','fuel_input_lhv_kwh','useful_heat_output_kwh',
        'backup_heat_required_kwh','gross_or_NET_product_electricity_kwh','external_generator_auxiliary_kwh',
        'usable_NET_electricity_kwh','generator_auxiliary_grid_input_kwh','EPB_self_use_kwh',
        'non_EPB_self_use_kwh','physical_grid_export_kwh','EPB_grid_input_kwh','non_EPB_grid_input_kwh',
        'total_grid_input_kwh','recoverable_generation_loss_kwh','source_generation_loss_kwh']}
    heat_by_use={s:[] for s in heat};backup_by_use={s:[] for s in heat}
    own_by_use={s:[] for s in loads};grid_by_use={s:[] for s in loads}
    for i,source in enumerate(component['intervals']):
        remaining=source['useful_heat_output_kwh'];allocated={};backup={}
        # When the source supplied the exact summed request, retain every
        # original service operand. Repeated subtraction otherwise creates
        # a fictitious one-ULP backup demand after a smaller first service.
        # This is an exact equality branch, not a tolerance that can conceal
        # an actually capacity-limited or below-minimum unmet requirement.
        all_served=remaining==needs[i]
        for use in c.heat_service_priority:
            assigned=heat[use][i] if all_served else min(heat[use][i],remaining)
            if not all_served:remaining-=assigned
            allocated[use]=assigned;backup[use]=heat[use][i]-assigned
            heat_by_use[use].append(assigned);backup_by_use[use].append(backup[use])
        if all_served:remaining-=math.fsum(allocated.values())
        _close(remaining,0.,'CHP useful heat with no hidden dump/storage')
        electricity=allocate_electric_terminal(source,{use:row[i] for use,row in loads.items()},other[i])
        own=electricity.pop('electric_self_use_by_service_kwh')
        grid=electricity.pop('residual_EPBelectric_by_service_kwh')
        physical_residual=electricity.pop('electric_bus_balance_residual_kwh')
        for use in c.electrical_service_priority:
            own_by_use[use].append(own[use]);grid_by_use[use].append(grid[use])
        heat_residual=needs[i]-math.fsum(allocated.values())-math.fsum(backup.values())
        _close(heat_residual,0.,'CHP allocated source heat and backup requirement')
        row=dict(hour_of_year=i+1,controller_mode=controller_modes[i],
            requested_generator_heat_kwh=needs[i],fuel_input_source_basis_kwh=source_fuel[i],
            fuel_input_lhv_kwh=float(fuel_lhv[i]),useful_heat_output_kwh=source['useful_heat_output_kwh'],
            backup_heat_required_kwh=math.fsum(backup.values()),
            gross_or_NET_product_electricity_kwh=source['electric_output_kwh'],
            gross_electric_output_kwh=source['gross_electric_output_kwh'],
            net_product_electric_output_kwh=source['net_product_electric_output_kwh'],
            **electricity,
            recoverable_generation_loss_kwh=source['recoverable_generation_loss_kwh'],
            source_generation_loss_kwh=source['generation_loss_kwh'],
            heat_by_service_kwh=allocated,backup_by_service_kwh=backup,
            electric_self_use_by_service_kwh=own,residual_EPBelectric_by_service_kwh=grid,
            electric_bus_balance_residual_kwh=physical_residual,heat_dispatch_balance_residual_kwh=heat_residual,
            fuel_generation_balance_residual_kwh=source['fuel_generation_balance_residual_kwh'])
        rows.append(row)
        for key in series:series[key].append(row[key])
    totals={key:math.fsum(value) for key,value in series.items()}
    recoverable={c.profile.recoverable_zone_id:[v*1000 for v in series['recoverable_generation_loss_kwh']]} if c.profile.recoverable_zone_id is not None else {}
    ports=dict(generator_heat_by_service=heat,electrical_load_by_service=loads,non_epb_load_kwh=other)
    return dict(method=METHOD,role=role,system_id=c.system_id,period_id=c.period_id,calendar=c.calendar,
        source_profile_sha256=digest(c.model_dump(mode='json')),physical_input_sha256=c.physical_input_sha256,
        services_sha256=c.services_sha256,current_downstream_ports_sha256=digest(ports),current_downstream_ports=ports,
        implementation_sha256=IMPLEMENTATION_SHA256,
        component_method=component['method'],component_source=component['source'],
        source_fuel_code=c.profile.fuel_code,declared_fuel_carrier=c.fuel_carrier,
        original_fuel_energy_basis=c.profile.fuel_energy_basis,delivered_fuel_energy_basis='net_calorific_value',
        fuel_conversion=conversion,electrical_output_boundary=c.profile.electrical_output_boundary,
        generator_auxiliary_boundary='Separate external input only; active auxiliary already inside NET product data is not added again.',
        downstream_heat_boundary=c.generator_heat_boundary,electrical_dispatch_stage=c.electrical_dispatch_stage,
        heat_service_priority=c.heat_service_priority,electrical_service_priority=c.electrical_service_priority,
        CHP_heat_by_service_kwh=heat_by_use,backup_heat_by_service_kwh=backup_by_use,
        CHP_electricity_by_service_kwh=own_by_use,residual_EPBelectric_by_service_kwh=grid_by_use,
        recoverable_generation_gain_w_by_zone=recoverable,series=series,annual=totals,hourly=rows,
        annual_heat_by_service_kwh={k:math.fsum(v) for k,v in heat_by_use.items()},
        annual_backup_by_service_kwh={k:math.fsum(v) for k,v in backup_by_use.items()},
        gross_electric_output_kwh=math.fsum(r['gross_electric_output_kwh'] for r in rows) if c.profile.electrical_output_boundary=='gross_product_output_with_separate_auxiliary' else None,
        net_product_electric_output_kwh=math.fsum(r['net_product_electric_output_kwh'] for r in rows) if c.profile.electrical_output_boundary=='net_product_output_active_aux_already_included' else None,
        audit=dict(intervals=YEAR,interval_seconds=3600,actual_component_call_intervals=len(component['intervals']),
            full_thermal_clock_verified=True,physical_current_input_verified=True,
            source_downstream_book_derivation_revalidated=False,
            no_heat_dump=True,no_inferred_cycling=True,no_heat_store=True,
            all_CHP_fuel_retained_once=True,electricity_is_not_PV=True,
            electricity_source_does_not_set_Czech_Edel=True,
            weighted_export_credit_applied=False,backup_ports_are_requirements_not_fabricated_generator_results=True,
            INT_room_gain_is_separate_from_useful_generator_heat=True),
        Czech_delivered_energy_index=None,Czech_primary_energy_index=None,
        reference_source_selection=None,whole_PENB_verified=False,can_issue=False)


def verify_annual_result(profile,*,result,**operands):
    """Fresh source/clock/physical recalculation, never a cached approval flag."""
    fresh=calculate_annual_chp(profile,**operands)
    if digest(fresh)!=digest(result):raise ValueError('Current annual CHP physical book differs from fresh operands.')
    return dict(physical_annual_result_reproduced=True,result_sha256=digest(fresh),
        source_profile_sha256=fresh['source_profile_sha256'],
        downstream_ports_sha256=fresh['current_downstream_ports_sha256'],
        national_accounting_or_complete_PENB_accepted=False,can_issue=False)
