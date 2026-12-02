"""Physical source ledger for a standalone Method A domestic hot-water tank."""
from typing import Annotated, Literal
import math

import numpy as np
from pydantic import Field, model_validator

from . import penb_stratified_store15316 as tank, penb_heat_pump, penb_store_node_allocation
from .penb_distribution import series as hourly_series
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

YEAR = 8760
METHOD = 'CSN-EN15316-5:2026-MethodA-standalone-DHW-v1'
COMBINED_METHOD = 'CSN-EN15316-5:2026-MethodA-combined-heating-DHW-v1'
Fraction = Annotated[Number, Field(ge=0, le=1)]


class CyclingIntervalEvidence(Model):
    source_basis: Basis
    heat_to_store_kwh: Annotated[Number, Field(gt=0)]
    electricity_input_kwh: Annotated[Number, Field(gt=0)]
    nonrecoverable_generation_loss_kwh: Annotated[Number, Field(ge=0)]


class HeatPumpSubintervalConditions(Model):
    source_basis: Basis
    first: penb_heat_pump.Condition
    second: penb_heat_pump.Condition
    services: tuple[Literal['heating','dhw'],Literal['heating','dhw']] | None = Field(
        default=None, exclude_if=lambda value: value is None)

    first_cycling: CyclingIntervalEvidence | None = Field(default=None, exclude_if=lambda value: value is None)
    second_cycling: CyclingIntervalEvidence | None = Field(default=None, exclude_if=lambda value: value is None)


class ScheduledHeatPumpStep(Model):
    source_basis: Basis
    condition: penb_heat_pump.Condition
    service: Literal['heating','dhw','off']
    cycling: CyclingIntervalEvidence | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def powered_service(self):
        if self.condition.powered!=(self.service!='off'):
            raise ValueError('Napájení TČ musí odpovídat účelu dílčího kroku.')
        if self.cycling is not None and not self.condition.powered:
            raise ValueError('Doložené cyklování dílčího kroku vyžaduje zapnuté TČ.')
        return self


class StoreHeatPumpProfile(penb_heat_pump.Profile):
    scope: Literal['dedicated_dhw_store_continuous_modulation_no_cycling',
                   'dedicated_dhw_store_with_documented_cycling_intervals',
                   'combined_store_alternating_continuous_modulation_no_cycling',
                   'combined_store_alternating_with_documented_cycling_intervals']
    cycling_intervals: dict[int,CyclingIntervalEvidence] = Field(default_factory=dict,exclude_if=lambda v:not v)

    subinterval_conditions: dict[int, HeatPumpSubintervalConditions] = Field(
        default_factory=dict, exclude_if=lambda value: not value)

    scheduled_steps: dict[int,Annotated[list[ScheduledHeatPumpStep],Field(min_length=2,max_length=60)]] = Field(
        default_factory=dict,exclude_if=lambda value:not value)

    def subinterval_modes(self, hour):
        if hour in self.scheduled_steps:
            return tuple(step.service for step in self.scheduled_steps[hour])
        return self.subinterval_conditions[hour].services

    @model_validator(mode='after')
    def cycle_scope(self):
        cycling=bool(self.cycling_intervals) or any(c.first_cycling is not None or c.second_cycling is not None
            for c in self.subinterval_conditions.values()) or any(step.cycling is not None
                for steps in self.scheduled_steps.values() for step in steps)
        if cycling!=self.scope.endswith('_with_documented_cycling_intervals'):
            raise ValueError('Doložené cyklování vyžaduje výslovný režim a konkrétní časové úseky.')
        return self


class StoreInput(Model):
    method: Literal['CSN-EN15316-5:2026-MethodA-standalone-DHW-v1']
    layout: tank.Layout
    initialization: tank.MethodAInitialization
    interval_basis: Basis
    availability_basis: Basis
    ambient_basis: Basis
    ambient_temperature_c: Annotated[list[tank.Ambient], Field(min_length=YEAR,max_length=YEAR)]
    available_fraction: dict[str,Annotated[list[Fraction],Field(min_length=YEAR,max_length=YEAR)]]
    conversions: dict[str,tank.SourceConversion]
    heat_pump_profiles: dict[str,StoreHeatPumpProfile] = Field(default_factory=dict,
        exclude_if=lambda v:not v)
    draw_circulation_splits: dict[int,tank.DrawCirculationSplit] = Field(
        default_factory=dict, exclude_if=lambda v: not v)

    interval_schedules: dict[int,tank.StoreIntervalSchedule] = Field(
        default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def source_ports(self):
        heaters = self.layout.heaters_in_priority_order
        ids = {heater.physical_source_id for heater in heaters}
        if self.method==COMBINED_METHOD:
            if not any(h.serves_heating for h in heaters) or not any(h.serves_dhw for h in heaters):
                raise ValueError('Společný zásobník vyžaduje fyzické zdroje pro vytápění i TV.')
        elif not heaters or any(heater.serves_heating or not heater.serves_dhw for heater in heaters):
            raise ValueError('Samostatný zásobník TV vyžaduje výhradně zdroje přípravy TV.')
        if (ids != self.available_fraction.keys() or ids != self.conversions.keys() | self.heat_pump_profiles.keys()
                or self.conversions.keys() & self.heat_pump_profiles.keys()):
            raise ValueError('Dostupnost a energonositele doložte právě pro fyzické zdroje zásobníku.')
        if any(not 1<=hour<=YEAR for hour in self.interval_schedules):
            raise ValueError('Rozpis zásobníku odkazuje na hodinu mimo roční výpočet.')
        for sid,profile in self.heat_pump_profiles.items():
            if profile.scope.startswith('combined_store_') != (self.method==COMBINED_METHOD):
                raise ValueError('Rozsah provozního profilu TČ musí odpovídat typu zásobníku.')
            if self.method!=COMBINED_METHOD and any(c.services is not None for c in profile.subinterval_conditions.values()):
                raise ValueError('Přepnutí mezi vytápěním a TV vyžaduje společný zásobník.')
            if (profile.performance_map is None or not isinstance(profile.operating_conditions,list)
                    or any(v not in (0.,1.) for v in self.available_fraction[sid])):
                raise ValueError('TČ zásobníku vyžaduje výkonovou mapu, 8 760 provozních stavů a hodinové stavy dostupnosti.')
            if (profile.scheduled_steps.keys()!=self.interval_schedules.keys()
                    or any(len(steps)!=len(self.interval_schedules[hour].steps)
                           for hour,steps in profile.scheduled_steps.items())):
                raise ValueError('Každý rozpis zásobníku vyžaduje stejně dlouhý rozpis provozních bodů TČ.')
            if self.method!=COMBINED_METHOD and any(step.service=='heating'
                    for steps in profile.scheduled_steps.values() for step in steps):
                raise ValueError('Samostatný zásobník TV nepřijímá provozní krok vytápění.')
            if set(profile.subinterval_conditions)-self.draw_circulation_splits.keys():
                raise ValueError('Dílčí provozní body TČ vyžadují doložené rozdělení stejné hodiny zásobníku.')
            if (profile.subinterval_conditions.keys() | profile.scheduled_steps.keys()) & profile.cycling_intervals.keys():
                raise ValueError('Dílčí provozní body TČ nelze kombinovat s doloženým hodinovým cyklováním.')
            if any(bool(v)!=profile.at(i).powered for i,v in enumerate(self.available_fraction[sid])):
                raise ValueError('Stav napájení TČ odporuje doložené hodinové dostupnosti.')
        if self.layout.store.recoverable_fraction:
            raise ValueError('Vratné teplo zásobníku vyžaduje skutečný port tepelné zóny.')
        self.initialization.temperatures(self.layout)
        return self


class ParallelCharge(Model):
    heating_kwh: Annotated[Number, Field(gt=0)]
    dhw_kwh: Annotated[Number, Field(gt=0)]


class HeatingHumidityHeader(Model):
    method: Literal['EN15316-1:2018-6.8.3-common-heating-humidity-header']
    source_basis: Basis
    ahu_device_ids: list[str] = Field(min_length=1,max_length=100)
    no_withdrawal_charge_service: Literal['heating']

    @model_validator(mode='after')
    def own_devices(self):
        if len(set(self.ahu_device_ids))!=len(self.ahu_device_ids) or any(not s.strip() for s in self.ahu_device_ids):
            raise ValueError('Společný výstup zásobníku vyžaduje vlastní jedinečné registry VZT.')
        return self


class CombinedStoreInput(StoreInput):
    method: Literal['CSN-EN15316-5:2026-MethodA-combined-heating-DHW-v1']
    parallel_node_allocation: penb_store_node_allocation.ParallelNodeAllocation | None = Field(
        default=None, exclude_if=lambda value: value is None)
    heating_humidity_header: HeatingHumidityHeader | None = Field(default=None,exclude_if=lambda value:value is None)
    charge_control_basis: Basis | None = Field(default=None,exclude_if=lambda v:v is None)
    charge_service_by_source: dict[str, Annotated[list[Literal['heating','dhw','off','parallel','switching']],
        Field(min_length=YEAR,max_length=YEAR)]] = Field(default_factory=dict,exclude_if=lambda v:not v)
    parallel_charge_by_source: dict[str,dict[int,ParallelCharge]] = Field(
        default_factory=dict,exclude_if=lambda v:not v)

    @model_validator(mode='after')
    def charge_services(self):
        schedule=self.charge_service_by_source
        if self.parallel_node_allocation is not None:
            if schedule or self.charge_control_basis is not None or self.parallel_charge_by_source:
                raise ValueError('Uzlové rozdělení nelze zdvojit s doloženým rozpisem nabíjení.')
            if self.heat_pump_profiles:
                raise ValueError('Uzlové rozdělení společného zásobníku vyžaduje doložený konstantní převod; TČ používá vlastní provozní body a střídání služeb.')
            if any(split.purpose=='service_switch' for split in self.draw_circulation_splits.values()):
                raise ValueError('Přepnutí služeb nelze nahradit souběžným uzlovým rozdělením.')
            return self
        if bool(schedule)!=(self.charge_control_basis is not None):
            raise ValueError('Rozdělení nabíjení vyžaduje doložený řídicí rozpis.')
        for hour,split in self.draw_circulation_splits.items():
            if split.purpose=='service_switch' and not (1<=hour<=YEAR and any(
                    modes[hour-1]=='switching' for modes in schedule.values())):
                raise ValueError('Dílčí krok pro přepnutí služeb musí odpovídat rozpisu tepelného čerpadla.')
        if not schedule:
            if self.heat_pump_profiles:
                raise ValueError('Společný zásobník s TČ vyžaduje doložený střídavý rozpis služeb.')
            if self.parallel_charge_by_source:
                raise ValueError('Souběžné nabíjení vyžaduje řídicí rozpis.')
            return self
        if schedule.keys()!=self.available_fraction.keys():
            raise ValueError('Rozdělení nabíjení musí pokrýt všechny fyzické zdroje.')
        expected={sid:{hour for hour,mode in enumerate(modes,1) if mode=='parallel'}
                  for sid,modes in schedule.items() if 'parallel' in modes}
        if self.parallel_charge_by_source.keys()!=expected.keys() or any(
                set(self.parallel_charge_by_source[sid])!=hours for sid,hours in expected.items()):
            raise ValueError('Souběžné nabíjení vyžaduje doložené teplo pro právě označené zdroje a hodiny.')
        for heater in self.layout.heaters_in_priority_order:
            sid=heater.physical_source_id
            allowed={'off'}
            if heater.serves_heating:
                allowed.add('heating')
            if heater.serves_dhw:
                allowed.add('dhw')
            if heater.serves_heating and heater.serves_dhw:
                allowed.add('parallel')
            profile=self.heat_pump_profiles.get(sid)
            if profile is not None:
                allowed.discard('parallel')
                if heater.serves_heating and heater.serves_dhw:
                    allowed.add('switching')
                switching={hour for hour,mode in enumerate(schedule[sid],1) if mode=='switching'}
                detailed={hour:conditions for hour,conditions in profile.subinterval_conditions.items()
                          if conditions.services is not None}
                scheduled_switching=set()
                for hour,steps in profile.scheduled_steps.items():
                    used={step.service for step in steps}-{'off'}
                    if used-allowed:
                        raise ValueError('Dílčí služba TČ odporuje fyzickým portům zdroje.')
                    if used=={'heating','dhw'}:
                        scheduled_switching.add(hour)
                    elif used and used!={schedule[sid][hour-1]}:
                        raise ValueError('Dílčí služba TČ odporuje hodinovému rozpisu zdroje.')
                if switching!=(detailed.keys() | scheduled_switching) or any(
                        set(conditions.services)!={'heating','dhw'} or not (conditions.first.powered and conditions.second.powered)
                        for conditions in detailed.values()):
                    raise ValueError('Přepnutí TČ vyžaduje dva doložené aktivní úseky nebo vícekrokový rozpis pro vytápění a TV.')
            if set(schedule[sid])-allowed or any(
                    service=='off' and fraction>0
                    for service,fraction in zip(schedule[sid],self.available_fraction[sid])):
                raise ValueError('Režim nabíjení odporuje fyzickým portům nebo dostupnosti zdroje '+sid+'.')
        return self


def validate_heating_humidity_header(specification, device_ids):
    header=specification.heating_humidity_header
    if header is None or not device_ids or set(header.ahu_device_ids)!=set(device_ids):
        raise ValueError('Společný zásobník nemá doložené rozdělení tepla pro zvlhčování nebo odvlhčování a vlastní registry VZT.')
    return dict(header.model_dump(mode='json'),source_boundary='common_store_heating_output_before_receiver_distribution',
        allocation='parallel_current_heating_and_humidity_generator_side_requirements',
        storage_charging_is_not_useful_draw_coverage=True)


def draw_origin(specification, rows):
    """Trace only source identities proved by the order of Method A operations."""
    direct = dict.fromkeys((h.physical_source_id for h in specification.layout.heaters_in_priority_order), 0.)
    exclusive = dict.fromkeys(direct, 0.)
    owners = set(specification.initialization.heater_id_by_layer.values())
    unresolved = 0.
    for hour in rows:
        for interval in hour.get('subintervals', (hour,)):
            correction = math.fsum(h['simultaneous_dhw_heat_kwh'] for h in interval['heaters'])
            stored = interval['dhw_output_kwh'] - correction
            if stored < -1e-9:
                raise ArithmeticError('Přímý dohřev převyšuje fyzický výstup odběru TV.')
            stored = max(0.,stored)
            known=interval.get('exclusive_draw_by_source')
            if known is not None:
                attributed = math.fsum(known.values())
                if attributed > stored + 1e-9:
                    raise ArithmeticError('Přiřazené teplo ze zásoby převyšuje fyzický odběr TV.')
                for sid,heat in known.items():
                    exclusive[sid] += heat
                unresolved += max(0.,stored-attributed)
            elif len(owners)==1 and None not in owners:
                exclusive[next(iter(owners))] += stored
            else:
                unresolved += stored
            # Recharge and ambient exchange happen after draw. A mixed stock
            # stays unresolved until a future explicit layer provenance model.
            for heater in interval['heaters']:
                sid=heater['physical_source_id']
                direct[sid] += heater['simultaneous_dhw_heat_kwh']
                if heater['stored_input_heat_kwh']>0:
                    owners.add(sid)
            if interval['ambient_heat_gain_kwh'] > 0 or interval.get('solar_input_kwh', 0.) > 0:
                owners.add(None)
    return dict(direct_correction_kwh_by_source=direct,exclusive_stock_kwh_by_source=exclusive,
                unresolved_stock_kwh=unresolved)


def _evaluate_store_heat_pump(profile, heat):
    cycling={i+1 for i,q in enumerate(heat) if
             0<q<(profile.at(i).minimum_continuous_load_ratio-1e-12)*profile.at(i).full_load_output_kw}
    if profile.cycling_intervals and profile.cycling_intervals.keys()!=cycling:
        raise ValueError('Doložené cyklování musí pokrýt právě všechny hodiny pod minimem modulace.')
    if not profile.cycling_intervals:
        return penb_heat_pump.evaluate(profile,heat)
    normal=[0. if i in cycling else q for i,q in enumerate(heat,1)]
    result=penb_heat_pump.evaluate(profile,normal)
    for hour, evidence in profile.cycling_intervals.items():
        i=hour-1
        q=heat[i]
        if (not profile.at(i).powered or not math.isclose(evidence.heat_to_store_kwh,q,rel_tol=1e-9,abs_tol=1e-8)
                or evidence.electricity_input_kwh>q+evidence.nonrecoverable_generation_loss_kwh):
            raise ValueError(f'Doložená energie cyklování neodpovídá fyzické dodávce TČ v hodině {hour}.')
        result['electricity_input_kwh'][i]=evidence.electricity_input_kwh
        loss=evidence.nonrecoverable_generation_loss_kwh
        result['source_heat_kwh'][i]=q+loss-evidence.electricity_input_kwh
        result['generation_loss_kwh'][i]=loss
        result['modes'][i]='documented_cycling_interval'
    return result


def _evaluate_heat_pump_subinterval(point, heat, duration, hour_index, evidence):
    if evidence is None:
        return penb_heat_pump.evaluate_operating_interval(point,heat,duration,hour_index)
    ratio=heat/(point.full_load_output_kw*duration)
    electricity=evidence.electricity_input_kwh
    loss=evidence.nonrecoverable_generation_loss_kwh
    if (not point.powered or not 0 < ratio < point.minimum_continuous_load_ratio-1e-12
            or not math.isclose(evidence.heat_to_store_kwh,heat,rel_tol=1e-9,abs_tol=1e-8)
            or electricity>heat+loss):
        raise ValueError(f'Doložená energie cyklování neodpovídá fyzické dodávce TČ v dílčím kroku hodiny {hour_index+1}.')
    return electricity,None,heat+loss-electricity,loss,'documented_cycling_subinterval',ratio


def _alternating_heat_pump_inputs(total, heating, water, mode, sid, hour):
    if (heating > 0 and mode != 'heating' or water > 0 and mode != 'dhw'
            or mode == 'parallel' or (mode == 'off' and total['carrier_input_kwh'] > 0)):
        raise ValueError(f'TČ {sid} vyžaduje oddělený hodinový provoz vytápění a TV; nesoulad v hodině {hour}.')
    # The declared service owns the whole operating point, including
    # powered standby and any source-documented cycling loss.
    fields = ('carrier_input_kwh','auxiliary_electricity_kwh','environment_kwh','generation_loss_kwh')
    return {use:{field:total[field] if use==mode else 0. for field in fields}
            | {'thermal_output_kwh':heat} for use,heat in [('heating',heating),('dhw',water)]}


def _switched_heat_pump_inputs(physical, total, index, modes, sid, hour):
    fields=('carrier_input_kwh','auxiliary_electricity_kwh','environment_kwh','generation_loss_kwh','thermal_output_kwh')
    assigned={use:dict.fromkeys(fields,0.) for use in ('heating','dhw')}
    storage=dict.fromkeys(assigned,0.)
    for interval,energy,mode in zip(physical['subintervals'],total['heat_pump_subintervals'],modes,strict=True):
        port=interval['heaters'][index]
        stored=port['stored_input_heat_kwh']
        energy=energy|{'auxiliary_electricity_kwh':0.}
        heating=stored if mode=='heating' else 0.
        water=port['simultaneous_dhw_heat_kwh']+(stored if mode=='dhw' else 0.)
        split=_alternating_heat_pump_inputs(energy,heating,water,mode,sid,hour)
        for use,row in split.items():
            for field,value in row.items():
                assigned[use][field]+=value
        if mode in storage:
            storage[mode]+=stored
    return assigned,storage


def _combined_service_accounting(specification, book):
    """Assign committed inputs by declared charging mode and the direct DHW port."""
    services=('heating','dhw')
    outputs={}
    for index,heater in enumerate(specification.layout.heaters_in_priority_order):
        sid=heater.physical_source_id
        conversion=specification.conversions.get(sid)
        source=book['source_carrier_accounting'][sid]
        rows=[]
        node=specification.parallel_node_allocation
        modes=specification.charge_service_by_source.get(sid)
        if node is not None:
            purpose='parallel' if heater.serves_heating and heater.serves_dhw else 'heating' if heater.serves_heating else 'dhw'
            modes=[purpose if available else 'off' for available in specification.available_fraction[sid]]
        for hour,(physical,total,mode) in enumerate(zip(book['hourly'],source['intervals'],
                modes, strict=True),1):
            port=physical['heaters'][index]
            if physical['interval']!=hour or port['physical_source_id']!=sid:
                raise ValueError('Rozdělení služeb vyžaduje původní pořadí hodin a fyzických zdrojů.')
            stored=port['stored_input_heat_kwh']
            heating=stored if mode=='heating' else 0.
            dhw_charge=stored if mode=='dhw' else 0.
            node_audit=None
            if mode=='parallel':
                if node is not None:
                    heating,dhw_charge,node_audit=penb_store_node_allocation.allocate(physical,port,node)
                else:
                    split=specification.parallel_charge_by_source[sid][hour]
                    heating,dhw_charge=split.heating_kwh,split.dhw_kwh
                if not math.isclose(heating+dhw_charge,stored,rel_tol=1e-9,abs_tol=1e-10):
                    raise ValueError(f'Doložené souběžné nabíjení zdroje {sid} nesouhlasí v hodině {hour}.')
            water=port['simultaneous_dhw_heat_kwh']+dhw_charge
            if mode=='switching':
                modes=specification.heat_pump_profiles[sid].subinterval_modes(hour)
                assigned,storage=_switched_heat_pump_inputs(physical,total,index,modes,sid,hour)
                heating,dhw_charge=storage['heating'],storage['dhw']
            elif conversion is None:
                assigned=_alternating_heat_pump_inputs(total,heating,water,mode,sid,hour)
            else:
                assigned={use:tank.convert_source_heat(q,heater.thermal_power_kw,conversion)
                          for use,q in zip(services,(heating,water))}
            for field in next(iter(assigned.values())):
                if not math.isclose(math.fsum(row[field] for row in assigned.values()),total[field],
                                    rel_tol=1e-9,abs_tol=1e-10):
                    raise ArithmeticError('Rozdělení služeb neuzavírá vstup společného zdroje '+sid+'.')
            rows.append(dict(interval=hour,storage_charge_service=mode,by_service=assigned,
                             storage_charge_kwh_by_service=dict(heating=heating,dhw=dhw_charge),
                             **(dict(parallel_node_allocation=node_audit) if node_audit is not None else {})))
        outputs[sid]=dict(carrier=source['carrier'],intervals=rows)
    node=specification.parallel_node_allocation
    return dict(control_basis=(node.source_basis if node else specification.charge_control_basis).model_dump(mode='json'),
                scope='parallel_node_requirements_and_separate_direct_DHW' if node else 'declared_storage_charging_and_direct_DHW_input_ownership',
                useful_draw_source_share_inferred=False,sources=outputs)


def evaluate(specification, demand_kwh, *, circulation_kwh=None, heating_kwh=None):
    input_type = StoreInput if heating_kwh is None else CombinedStoreInput
    raw=specification.model_dump(mode='python') if isinstance(specification,StoreInput) else specification
    s = input_type.model_validate(raw)
    if len(demand_kwh) != YEAR:
        raise ValueError('Potřeba TV musí pokrývat 8 760 hodin.')
    zeros = [0.]*YEAR
    heating = zeros if heating_kwh is None else list(heating_kwh)
    circulation = zeros if circulation_kwh is None else list(circulation_kwh)
    overlap = {i for i,(q,draw) in enumerate(zip(circulation,demand_kwh),1) if q > 0 and draw > 0}
    switches={hour for hour,split in s.draw_circulation_splits.items()
              if split.purpose=='service_switch' and isinstance(s,CombinedStoreInput)}
    if (len(circulation) != YEAR
            or not overlap <= s.draw_circulation_splits.keys() | s.interval_schedules.keys()
            or not s.draw_circulation_splits.keys() <= overlap | switches):
        raise ValueError('Samostatný cirkulační port podle rovnice 23 vyžaduje 8 760 hodin a doložený rozpis každé hodiny souběhu; rovnice 23 platí mimo odběr.')
    opening_owners = [{sid} if (sid:=s.initialization.heater_id_by_layer.get(i)) is not None else set()
                      for i in range(1,len(s.layout.store.layers_bottom_to_top)+1)]
    available={}
    split_points={}
    for heater in s.layout.heaters_in_priority_order:
        sid=heater.physical_source_id
        profile=s.heat_pump_profiles.get(sid)
        available[sid]=[fraction*min(heater.thermal_power_kw,profile.at(i).full_load_output_kw)
                        if profile is not None else fraction*heater.thermal_power_kw
                        for i,fraction in enumerate(s.available_fraction[sid])]
        if profile is None:
            continue
        for hour,split in s.draw_circulation_splits.items():
            conditions=profile.subinterval_conditions.get(hour)
            if conditions is None:
                point=profile.at(hour-1)
                points=(point,point)
            else:
                points=tuple(penb_heat_pump.OperatingPoint.model_validate(
                    penb_heat_pump.interpolate(profile.performance_map,condition)[0])
                    for condition in (conditions.first,conditions.second))
                if any(point.powered for point in points)!=bool(s.available_fraction[sid][hour-1]):
                    raise ValueError('Dílčí provozní body TČ odporují hodinové dostupnosti.')
            fractions=(split.first_duration_fraction,1.-split.first_duration_fraction)
            first_capacity,second_capacity=(duration*min(heater.thermal_power_kw,point.full_load_output_kw)
                if point.powered else 0. for duration,point in zip(fractions,points))
            first=split.first_available_heat_kwh[sid]
            available[sid][hour-1]=first_capacity+second_capacity
            if first>first_capacity+1e-9 or available[sid][hour-1]-first>second_capacity+1e-9:
                raise ValueError('Rozpis dílčích kroků překračuje dostupný výkon TČ.')
            split_points[sid,hour]=points
        for hour,steps in profile.scheduled_steps.items():
            points=tuple(penb_heat_pump.OperatingPoint.model_validate(
                penb_heat_pump.interpolate(profile.performance_map,step.condition)[0]) for step in steps)
            if any(point.powered for point in points)!=bool(s.available_fraction[sid][hour-1]):
                raise ValueError('Dílčí provozní body TČ odporují hodinové dostupnosti.')
            portions=s.interval_schedules[hour].steps
            if any(sid not in portion.available_source_heat_kwh for portion in portions):
                raise ValueError('Rozpis dílčích kroků neuvádí fyzický zdroj TČ '+sid+'.')
            budgets=[portion.available_source_heat_kwh[sid] for portion in portions]
            for point,portion,budget in zip(points,portions,budgets,strict=True):
                maximum=point.full_load_output_kw*portion.duration_fraction if point.powered else 0.
                if budget>maximum+1e-9:
                    raise ValueError('Rozpis dílčích kroků překračuje dostupný výkon TČ.')
            available[sid][hour-1]=math.fsum(budgets)
            split_points[sid,hour]=points
    calculated = tank.calculate(tank.Request(method=tank.METHOD,layout=s.layout,
        draw_circulation_splits=s.draw_circulation_splits,interval_schedules=s.interval_schedules,
        interval_basis=s.interval_basis,availability_basis=s.availability_basis,
        boundary_basis=s.initialization.source_basis,time_step_hours=1.,
        required_dhw_heat_kwh=list(demand_kwh),required_heating_heat_kwh=heating,
        circulation_no_draw_heat_kwh=circulation,solar_heat_kwh=zeros,
        available_source_heat_kwh=available,
        ambient_c=s.ambient_temperature_c,state_boundary='prescribed_initial_temperatures',
        initial_layer_temperatures_c=s.initialization.temperatures(s.layout),source_conversions=None if s.heat_pump_profiles else s.conversions),
        opening_owners=opening_owners)
    for index, hour in enumerate(calculated['hourly'], start=1):
        if hour['dhw_shortfall_kwh'] > 1e-8:
            raise ValueError('Doložený zásobník a jeho zdroje nepokryly celou hodinovou potřebu TV. '
                f'Hodina {index}: potřeba {demand_kwh[index-1]:.6g} kWh, '
                f'dodáno {hour["dhw_output_kwh"]:.6g} kWh.')
        if hour['heating_shortfall_kwh'] > 1e-8:
            raise ValueError('Společný zásobník a jeho zdroje nepokryly celou hodinovou potřebu vytápění. '
                f'Hodina {index}: potřeba {heating[index-1]:.6g} kWh, '
                f'dodáno {hour["heating_output_kwh"]:.6g} kWh.')
    if heating_kwh is not None:
        calculated['combined_heat_ports']=dict(method=COMBINED_METHOD,
            heating_output_kwh=calculated['totals']['heating_output_kwh'],
            dhw_output_kwh=calculated['totals']['dhw_output_kwh'],
            carrier_input_allocated_between_services=False)
    if s.heat_pump_profiles:
        accounting={}
        for index,heater in enumerate(s.layout.heaters_in_priority_order):
            sid=heater.physical_source_id
            heat=[row['heaters'][index]['total_source_heat_kwh'] for row in calculated['hourly']]
            profile=s.heat_pump_profiles.get(sid)
            if profile is not None:
                hourly_heat=heat.copy()
                split_operands={}
                for i,row in enumerate(calculated['hourly']):
                    point=profile.at(i)
                    intervals=row.get('subintervals',(row,))
                    points=split_points.get((sid,i+1),(point,))
                    for interval,operating_point in zip(intervals,points,strict=True):
                        port=interval['heaters'][index]
                        required=max(port['source_mean_fluid_c'] if port['stored_input_heat_kwh'] else 0.,
                                     s.layout.required_dhw_c if port['simultaneous_dhw_heat_kwh'] else 0.)
                        if port['total_source_heat_kwh']>0 and operating_point.condenser_outlet_c<required-1e-8:
                            raise ValueError('Doložená výstupní teplota TČ je nižší než teplota portu zásobníku.')
                    if 'subintervals' in row:
                        if i+1 in profile.cycling_intervals:
                            raise ValueError('Doložené hodinové cyklování TČ nelze použít pro dílčí kroky zásobníku.')
                        hourly_heat[i]=0.
                        conditions=profile.subinterval_conditions.get(i+1)
                        if i+1 in profile.scheduled_steps:
                            evidence=tuple(step.cycling for step in profile.scheduled_steps[i+1])
                        else:
                            evidence=(conditions.first_cycling,conditions.second_cycling) if conditions else (None,None)
                        split_operands[i]=[
                            _evaluate_heat_pump_subinterval(operating_point,
                                interval['heaters'][index]['total_source_heat_kwh'],interval['duration_h'],i,cycle)
                            for interval,operating_point,cycle in zip(intervals,points,evidence,strict=True)]
                result=_evaluate_store_heat_pump(profile,hourly_heat)
                for i,steps in split_operands.items():
                    for j,key in ((0,'electricity_input_kwh'),(2,'source_heat_kwh'),(3,'generation_loss_kwh')):
                        result[key][i]=math.fsum(step[j] for step in steps)
                    result['modes'][i]=('subinterval_with_documented_cycling' if any(
                        step[4]=='documented_cycling_subinterval' for step in steps) else 'subinterval_continuous_or_idle')
                carrier='electricity'
                rows=[dict(interval=i+1,carrier_input_kwh=float(e),auxiliary_electricity_kwh=0.,
                           environment_kwh=float(a),thermal_output_kwh=heat[i],operation_mode=result['modes'][i],
                           generation_loss_kwh=float(result['generation_loss_kwh'][i]))
                      for i,(e,a) in enumerate(zip(result['electricity_input_kwh'],result['source_heat_kwh']))]
                for i,steps in split_operands.items():
                    points=split_points[sid,i+1]
                    intervals=calculated['hourly'][i]['subintervals']
                    rows[i]['heat_pump_subintervals']=[
                        dict(duration_h=interval['duration_h'],operating_point=point.model_dump(mode='json'),
                             carrier_input_kwh=step[0],included_auxiliary_kwh=step[1],
                             environment_kwh=step[2],generation_loss_kwh=step[3],operation_mode=step[4])
                        for interval,point,step in zip(intervals,points,steps,strict=True)]
            else:
                conversion=s.conversions[sid]
                carrier=conversion.carrier
                rows=[dict(interval=i+1,**tank.convert_source_heat(q,heater.thermal_power_kw,conversion))
                      for i,q in enumerate(heat)]
            accounting[sid]=dict(carrier=carrier,intervals=rows,
                carrier_input_kwh=math.fsum(r['carrier_input_kwh'] for r in rows),
                auxiliary_electricity_kwh=math.fsum(r['auxiliary_electricity_kwh'] for r in rows),
                environment_kwh=math.fsum(r.get('environment_kwh',0.) for r in rows))
        calculated['source_carrier_accounting']=accounting
        calculated['documented_cycling_hours_by_source']={
            sid:sorted(profile.cycling_intervals) for sid,profile in s.heat_pump_profiles.items()
            if profile.cycling_intervals}
        documented_subintervals={}
        for sid in s.heat_pump_profiles:
            hours={}
            for row in accounting[sid]['intervals']:
                cycling=[index for index,step in enumerate(row.get('heat_pump_subintervals',()),1)
                         if step['operation_mode']=='documented_cycling_subinterval']
                if cycling:
                    hours[row['interval']]=cycling
            if hours:
                documented_subintervals[sid]=hours
        if documented_subintervals:
            calculated['documented_cycling_subintervals_by_source']=documented_subintervals
    carriers = {}
    environment = np.zeros(YEAR)
    auxiliary = np.zeros(YEAR)
    for source in calculated['source_carrier_accounting'].values():
        rows = source['intervals']
        carriers.setdefault(source['carrier'],np.zeros(YEAR))
        carriers[source['carrier']] += [row['carrier_input_kwh'] for row in rows]
        auxiliary += [row['auxiliary_electricity_kwh'] for row in rows]
        environment += [row.get('environment_kwh',0.) for row in rows]
    if isinstance(s,CombinedStoreInput) and (s.charge_service_by_source or s.parallel_node_allocation is not None):
        calculated['combined_source_service_accounting']=_combined_service_accounting(s,calculated)
        calculated['combined_heat_ports']['carrier_input_allocated_between_services']=True
    origin = draw_origin(s, calculated['hourly'])
    attributed = math.fsum([*origin['direct_correction_kwh_by_source'].values(),
        *origin['exclusive_stock_kwh_by_source'].values(), origin['unresolved_stock_kwh']])
    if not math.isclose(attributed,calculated['totals']['dhw_output_kwh'],rel_tol=1e-10,abs_tol=1e-8):
        raise ArithmeticError('Původ výstupu TV neuzavírá bilanci odběru.')
    calculated['draw_origin'] = origin
    calculated['opening_storage_kwh'] = float(s.layout.store.capacities() @ (
        np.asarray(calculated['initial_layer_temperatures_c']) - s.layout.cold_c))
    calculated['closing_storage_kwh'] = float(s.layout.store.capacities() @ (
        np.asarray(calculated['final_layer_temperatures_c']) - s.layout.cold_c))
    return dict(carriers=carriers,auxiliary=auxiliary,ambient=environment,physical_book=calculated)


def validate_configuration(configuration):
    combined=configuration.combined_stratified_store
    s=combined if combined is not None else configuration.stratified_dhw_store
    if s is None:
        return
    if combined is not None:
        heating=configuration.heating
        if (configuration.stratified_dhw_store is not None or configuration.heating_supply is not None
                or not (combined.charge_service_by_source or combined.parallel_node_allocation is not None)
                or heating.kind=='none' or heating.performance!=1 or heating.auxiliary_active_w
                or heating.auxiliary_input is not None or heating.seasonal_heat_pump is not None
                or heating.seasonal_gas_heating is not None):
            raise ValueError('Společný vrstvený zásobník vyžaduje jedinou doloženou bilanci zdrojů a řízení.')
    water = configuration.hot_water
    generator = water.generator
    if (not water.enabled or water.hot_c != s.layout.required_dhw_c
            or water.cold_c != s.layout.cold_c
            or not np.isclose(water.storage_l,s.layout.store.volumes().sum(),rtol=0.,atol=1e-8)):
        raise ValueError('Vrstvený zásobník musí odpovídat zapnuté TV, teplotám a doloženému objemu.')
    if (generator.performance != 1 or generator.auxiliary_active_w
            or generator.auxiliary_input is not None or generator.seasonal_heat_pump is not None
            or configuration.dedicated_dhw_supply is not None
            or configuration.shared_heating_dhw_supply is not None):
        raise ValueError('Vrstvený zásobník nahrazuje souhrnnou výrobu a pomocný příkon TV.')
    network = configuration.dhw_distribution
    if network is not None and network.hot_water_c != water.hot_c:
        raise ValueError('Rozvod a vrstvený zásobník musí mít shodnou zadanou teplotu TV.')
    if network is not None and (s.draw_circulation_splits or s.interval_schedules):
        scheduled = [hourly_series(pipe.operating_hours,YEAR) for pipe in network.circulation]
        if network.pump is not None:
            scheduled.append(hourly_series(network.pump.operating_hours,YEAR))
        durations={hour:1.-split.first_duration_fraction if split.draw_first else split.first_duration_fraction
                   for hour,split in s.draw_circulation_splits.items()}
        durations.update({hour:math.fsum(step.duration_fraction for step in schedule.steps if step.circulation_kwh>0)
                          for hour,schedule in s.interval_schedules.items()})
        for hour,duration in durations.items():
            if not 1 <= hour <= YEAR:
                raise ValueError('Rozpis cirkulace odkazuje na hodinu mimo roční výpočet.')
            if any(hours[hour-1] > duration+1e-10 for hours in scheduled):
                raise ValueError('Doložený chod cirkulace přesahuje délku dílčího kroku bez odběru.')
    if configuration.pv.immersion_kw or configuration.pv.thermal_preheater is not None:
        raise ValueError('Vrstvený zásobník vyžaduje vlastní společný model s přebytkovým ohřevem.')
    if configuration.heating_supply is not None and (
            (s.conversions.keys() | s.heat_pump_profiles.keys()) & {source.id for source in configuration.heating_supply.sources}):
        raise ValueError('Fyzický zdroj nesmí být započten ve vytápění i ve vrstveném zásobníku.')


def _water_ports(demand_kwh, distribution):
    circulation = None
    if distribution is not None:
        series = distribution['series']
        useful = series['downstream_heat_kwh']
        stub_losses = series['stub_loss_kwh']
        if np.any((useful == 0) & (stub_losses > 0)):
            raise ValueError('Odběrová ztráta slepé větve vyžaduje souběžný odběr TV.')
        # The Method A draw port supplies non-circulating distribution (3.3).
        # Equation 23 handles the separate net loop only outside draw steps.
        demand_kwh = useful + stub_losses
        net_loop = series['generator_required_kwh'] - demand_kwh
        if np.any((useful > 0) & (net_loop < -1e-10)):
            raise ValueError('Čisté teplo dodané cirkulací do odběru TV vyžaduje samostatné rozdělení mezi dílčí kroky.')
        circulation = np.where(net_loop > 1e-10, net_loop, 0.)
    return demand_kwh,circulation


def service_supply(specification, demand_kwh, *, distribution=None):
    demand_kwh,circulation=_water_ports(demand_kwh,distribution)
    result = evaluate(specification, demand_kwh, circulation_kwh=circulation)
    book = result['physical_book']
    return dict(carriers=result['carriers'],auxiliary=result['auxiliary'],
        ambient=result['ambient'],recoverable={},generator_input=sum(result['carriers'].values()),
        sources=[dict(id=sid,carrier=source['carrier'],carrier_input_kwh=source['carrier_input_kwh'],
            auxiliary_kwh=source['auxiliary_electricity_kwh'],useful_output_kwh=book['source_heat_totals_kwh'][sid])
            for sid,source in book['source_carrier_accounting'].items()],
        maximum_balance_error_kwh=book['maximum_balance_residual_kwh'],
        physical_book=book)



def combined_service_supply(specification, heating_need, water_need, *, distribution=None):
    demand,circulation=_water_ports(water_need,distribution)
    book=evaluate(specification,demand,heating_kwh=heating_need,circulation_kwh=circulation)['physical_book']
    account=book['combined_source_service_accounting']
    result={}
    for use in ('heating','dhw'):
        carriers={}
        auxiliary=np.zeros(YEAR)
        ambient=np.zeros(YEAR)
        for source in account['sources'].values():
            rows=[row['by_service'][use] for row in source['intervals']]
            carriers.setdefault(source['carrier'],np.zeros(YEAR))
            carriers[source['carrier']]+=[row['carrier_input_kwh'] for row in rows]
            auxiliary += [row['auxiliary_electricity_kwh'] for row in rows]
            ambient += [row.get('environment_kwh',0.) for row in rows]
        total=sum(carriers.values())
        result[use]=dict(carriers=carriers,auxiliary=auxiliary,ambient=ambient,
            recoverable={},generator_input=total,delivered=total,dispatch_mode='combined_stratified_store',
            maximum_balance_error_kwh=book['maximum_balance_residual_kwh'],maximum_unmet_kwh=0.,sources=[])
    return result['heating'],result['dhw'],book
