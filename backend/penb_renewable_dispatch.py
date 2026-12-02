"""Explicit multi-producer hourly bus and thermal priority allocation.

ISO 52000-1 9.5/9.6, 11.6 and Annex E define boundaries, matching and
resource allocation. Device/control inputs remain explicit (they are not
invented national defaults). Storage uses a first-law sensible-energy book;
the original device/storage methods remain responsible for predicting their
available production. CHP input resources are never relabelled solar.
"""
from copy import deepcopy
import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis, CZ_NREN
from . import penb_stratified_store15316 as store_core

METHOD = 'ISO52000-multi-producer-hourly-priority-bus-v1'
Energy = Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]
Efficiency = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False, strict=True)]
Series = Annotated[list[Energy], Field(min_length=1, max_length=8760)]
USES = ('heating', 'dhw', 'cooling', 'ventilation', 'humidity', 'lighting', 'auxiliary')
SOURCE_REVIEW = dict(
    standard='ČSN EN ISO 52000-1:2018 + Opr.1:2023',
    clauses=['9.5', '9.6.6', '11.6.2', 'Annex E.2'],
    source_sha256='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e',
    control='Declared producer priorities; not a prescribed CSN dispatch equation',
    storage='Conservation of stored energy; device thermal production is a separate method',
    vendor_scope=['ENERGETIKA 8.0.0 direct OZE heat / multiple TVsys',
                  'ENERGETIKA 8.0.8 batteries at PV/CHP/other generators'],
    vendor_control_mapping=dict(
        evidence='artifacts/penb-renewable-deksoft-2026-11-12/normalization-review.json',
        scope='Source-port dispatch, not independent building or reference prediction',
        surplus_path='Explicit AC bypass or AC/DC/AC path; losses remain in the physical book',
        first_sample='Explicit interval or opening-stock sample; never an inferred CSN default'),
    whole_PENB_accepted=False)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class Battery(Model):
    capacity_kwh: Energy
    charge_kw: Energy
    discharge_kw: Energy
    charge_efficiency: Efficiency
    discharge_efficiency: Efficiency
    ac_dc_efficiency: Efficiency
    dc_ac_efficiency: Efficiency
    self_discharge_per_hour: float = Field(ge=0, le=1, allow_inf_nan=False)
    boundary: Literal['periodic', 'prescribed']
    initial_kwh: Energy | None = None
    initial_resource_factor: Energy | None = None
    source_basis: Basis
    # Explicit electrical topology and sample convention. These are controls,
    # not Czech national defaults or fitted energy multipliers. A hybrid DC bus
    # can convert un-stored AC surplus too; an AC-coupled bypass does not.
    surplus_path: Literal['AC_bypass', 'through_AC_DC_and_DC_AC'] = 'AC_bypass'
    first_sample: Literal['dispatch_interval', 'opening_state_only'] = 'dispatch_interval'

    @model_validator(mode='after')
    def initial(self):
        if self.boundary == 'periodic':
            if self.first_sample != 'dispatch_interval':
                raise ValueError('Periodická baterie nemá zvláštní první otevírací vzorek.')
            if self.initial_kwh is not None or self.initial_resource_factor is not None:
                raise ValueError('Periodická baterie nemá předepsanou počáteční energii ani její zdroje.')
        elif self.initial_kwh is None or self.initial_resource_factor is None:
            raise ValueError('Počáteční stav baterie potřebuje energii i doložený zdrojový faktor.')
        elif self.initial_kwh > self.capacity_kwh:
            raise ValueError('Počáteční stav překračuje kapacitu baterie.')
        return self


class Producer(Model):
    id: str = Field(min_length=1, max_length=100)
    kind: Literal['pv', 'chp', 'other_electric_renewable', 'solar_thermal', 'waste_heat']
    source_basis: Basis
    electricity_kwh: Series
    electricity_boundary: Literal['DC_before_inverter', 'AC_NET_after_internal_auxiliaries']
    inverter_efficiency: Efficiency
    available_heat_kwh: Series
    direct_heat_sinks: list[str] = Field(default_factory=list)
    heat_service_priority:list[Literal['dhw','heating','humidity']]=Field(default_factory=lambda:['dhw','heating','humidity'])
    direct_electric_heat: bool = False
    direct_heat_tap: Literal['DC_before_inverter', 'AC_after_inverter'] = 'AC_after_inverter'
    electricity_to_heat_efficiency: Efficiency = 1.
    direct_heat_power_kw: Energy = 0.
    heat_position: Literal['before_electricity', 'after_electricity'] = 'after_electricity'
    battery: Battery | None = None
    thermal_store_id: str | None = None
    # fA is an independently derived source-resource factor, not a fitted
    # tariff or the grid factor. In particular CHP must supply its own fA.
    electricity_resource_factor: Energy | Series
    heat_resource_factor: Energy | Series
    fuel_carrier: str | None = None
    fuel_input_lhv_kwh: Series | None = None
    thermal_resource_fraction: float | Series | None = None
    zero_output_heat_weights: dict[Literal['heating','dhw','humidity'], Energy] | None = None
    nominal_heat_output_kw:Energy|None=None
    nominal_electric_output_kw:Energy|None=None
    external_generator_auxiliary_kwh:Series|None=None
    generator_auxiliary_deficit_kwh:Series|None=None

    @model_validator(mode='after')
    def source(self):
        if (self.battery and self.battery.surplus_path == 'through_AC_DC_and_DC_AC'
                and self.electricity_boundary != 'AC_NET_after_internal_auxiliaries'):
            raise ValueError('AC/DC/AC cesta exportu potřebuje primární AC zdroj.')
        if self.kind=='chp':
            if self.electricity_boundary!='AC_NET_after_internal_auxiliaries':
                raise ValueError('KVET vyžaduje doložený čistý AC terminál; vnitřní vlastní spotřeba se nesmí přičíst znovu.')
            if self.fuel_input_lhv_kwh is None or self.fuel_carrier not in CZ_NREN or CZ_NREN[self.fuel_carrier]<=0 or self.thermal_resource_fraction is None:
                raise ValueError('KVET potřebuje vlastní palivový vstup LHV a doloženou alokaci zdrojů mezi teplo a elektřinu.')
        elif any(v is not None for v in [self.fuel_input_lhv_kwh,self.fuel_carrier,self.thermal_resource_fraction,self.zero_output_heat_weights]):
            raise ValueError('Palivový rozpočet KVET nelze přiřadit bezpalivovému OZE.')
        if (self.external_generator_auxiliary_kwh is None)!=(self.generator_auxiliary_deficit_kwh is None):
            raise ValueError('Vnější vlastní spotřeba KVET potřebuje oddělený úplný účet a deficit na svorkách.')
        if self.kind!='chp'and self.external_generator_auxiliary_kwh is not None:
            raise ValueError('Vlastní spotřeba tohoto rozhraní patří výlučně doložené výrobně KVET.')
        if len(set(self.direct_heat_sinks)) != len(self.direct_heat_sinks):
            raise ValueError('Příjemce tepla se nesmí opakovat.')
        if len(self.heat_service_priority)!=3 or set(self.heat_service_priority)!={'dhw','heating','humidity'}:
            raise ValueError('Pořadí tepelných služeb musí obsahovat každou službu právě jednou.')
        if self.direct_heat_tap == 'DC_before_inverter' and self.electricity_boundary != 'DC_before_inverter':
            raise ValueError('DC odběr nelze připojit za doložený AC výstup zdroje.')
        if self.electricity_boundary == 'AC_NET_after_internal_auxiliaries' and self.inverter_efficiency != 1:
            raise ValueError('Čistý AC vstup již obsahuje konverzi; druhý měnič by ztrátu zdvojil.')
        if self.kind in {'solar_thermal', 'waste_heat'} and (any(self.electricity_kwh) or self.battery):
            raise ValueError('Tepelný zdroj nesmí vytvořit vlastní elektrickou výrobu či baterii.')
        if self.thermal_store_id is not None and self.direct_heat_sinks:
            raise ValueError('Zdroj společného zásobníku předává teplo přes jeho výstupy, nikoli druhým přímým portem.')
        if self.direct_electric_heat and (not(self.direct_heat_sinks or self.thermal_store_id) or self.direct_heat_power_kw <= 0):
            raise ValueError('Přímé elektrické teplo vyžaduje příjemce i příkon.')
        return self


class HeatSink(Model):
    id: str = Field(min_length=1, max_length=100)
    service: Literal['heating', 'dhw', 'humidity']
    required_kwh: Series
    source_basis: Basis


class ThermalStore(Model):
    id:str=Field(min_length=1,max_length=100)
    layout:store_core.Layout
    source_basis:Basis
    sink_ids:list[str]=Field(min_length=1)
    ambient_c:list[float]=Field(min_length=1,max_length=8760)
    room_zone_id:str|None=None
    stage:Literal['before_electricity','after_electricity']
    boundary:Literal['periodic_temperatures','prescribed_initial_temperatures']
    initial_c:list[float]|None=None

    @model_validator(mode='after')
    def physical(self):
        if len(set(self.sink_ids))!=len(self.sink_ids):raise ValueError('Příjemce zásobníku se nesmí opakovat.')
        if self.layout.store.physical_store_id!=self.id:
            raise ValueError('Společná akumulace musí zachovat identitu fyzického zásobníku.')
        if any(not math.isfinite(v)or not -40<=v<=100 for v in self.ambient_c):
            raise ValueError('Zásobník vyžaduje konečné skutečné okolní teploty.')
        if (self.boundary=='prescribed_initial_temperatures')!=(self.initial_c is not None):
            raise ValueError('Předepsaný a periodický stav zásobníku mají odlišný vstupní kontrakt.')
        if self.initial_c is not None and(len(self.initial_c)!=len(self.layout.store.layers_bottom_to_top)
                or any(not math.isfinite(v)or not 0<=v<=self.layout.store.maximum_c for v in self.initial_c)):
            raise ValueError('Neplatné počáteční teploty fyzických vrstev.')
        if self.layout.store.recoverable_fraction and self.room_zone_id is None:
            raise ValueError('Vratné ztráty zásobníku potřebují jedinou pojmenovanou zónu.')
        return self


class Request(Model):
    method: Literal['ISO52000-multi-producer-hourly-priority-bus-v1'] = METHOD
    source_basis: Basis
    producers: list[Producer] = Field(min_length=1, max_length=100)
    electricity_priority: list[str]
    heat_priority: list[str]
    electrical_loads_kwh: dict[str, Series]
    non_epb_load_kwh: Series
    heat_sinks: list[HeatSink] = Field(default_factory=list)
    thermal_stores:list[ThermalStore]=Field(default_factory=list)
    grid_export_benefit: bool = False

    @model_validator(mode='after')
    def inventories(self):
        ids = [p.id for p in self.producers]
        if len(set(ids)) != len(ids):
            raise ValueError('Fyzický výrobce má právě jedno ID.')
        for priority in [self.electricity_priority, self.heat_priority]:
            if len(priority) != len(ids) or set(priority) != set(ids):
                raise ValueError('Pořadí musí obsahovat právě jednou každého výrobce.')
        sinks = [s.id for s in self.heat_sinks]
        if len(set(sinks)) != len(sinks):
            raise ValueError('Tepelný příjemce má právě jedno ID.')
        if set(self.electrical_loads_kwh) - set(USES):
            raise ValueError('Neznámá služba elektrické bilance.')
        n = len(self.non_epb_load_kwh)
        stores={s.id:s for s in self.thermal_stores}
        if len(stores)!=len(self.thermal_stores):raise ValueError('Fyzický zásobník smí být v bilanci jen jednou.')
        owned_sinks=[]
        for s in self.thermal_stores:
            if set(s.sink_ids)-set(sinks):raise ValueError('Zásobník odkazuje na neexistující odběr.')
            owned_sinks.extend(s.sink_ids)
            if len(s.ambient_c)!=n:raise ValueError('Okolí zásobníku má jinou hodinovou osu.')
            owners=[p.id for p in self.producers if p.thermal_store_id==s.id]
            ids=[h.physical_source_id for h in s.layout.heaters_in_priority_order]
            if ids!=[p for p in self.heat_priority if p in owners]or set(ids)!=set(owners):
                raise ValueError('Zásobník musí mít totožné fyzické zdroje i jejich tepelnou prioritu.')
            if any(p.heat_position!=s.stage for p in self.producers if p.id in owners):
                raise ValueError('Zdroje jedné fyzické zásoby vyžadují shodné pořadí vůči elektrickému využití.')
        if len(set(owned_sinks))!=len(owned_sinks):raise ValueError('Týž tepelný příjemce nemůže patřit dvěma fyzickým zásobníkům.')
        series = [*self.electrical_loads_kwh.values(), *[s.required_kwh for s in self.heat_sinks]]
        for p in self.producers:
            if p.thermal_store_id is not None and p.thermal_store_id not in stores:
                raise ValueError('Zdroj odkazuje na chybějící fyzický zásobník.')
            if set(p.direct_heat_sinks) - set(sinks):
                raise ValueError('Zdroj odkazuje na neexistující tepelný příjemce.')
            series.extend([p.electricity_kwh, p.available_heat_kwh])
            series.extend(v for v in [p.electricity_resource_factor, p.heat_resource_factor] if isinstance(v, list))
            series.extend(v for v in [p.fuel_input_lhv_kwh,p.thermal_resource_fraction]if isinstance(v,list))
            series.extend(v for v in [p.external_generator_auxiliary_kwh,p.generator_auxiliary_deficit_kwh]if v is not None)
        if any(len(v) != n for v in series):
            raise ValueError('Všechny fyzické porty musejí mít stejnou hodinovou osu.')
        for p in self.producers:
            if p.kind=='chp':
                for i in range(n):
                    fraction=_factor(p.thermal_resource_fraction,i)
                    if not 0<=fraction<=1:raise ValueError('Alokační podíl KVET musí být mezi nulou a jednou.')
                    resource=p.fuel_input_lhv_kwh[i]*CZ_NREN[p.fuel_carrier]
                    if p.electricity_kwh[i]+p.available_heat_kwh[i]>p.fuel_input_lhv_kwh[i]+1e-9:
                        raise ValueError('Čistá elektřina a využitelné teplo KVET překračují doložený palivový vstup LHV.')
                    _close(p.electricity_kwh[i]*_factor(p.electricity_resource_factor,i),resource*(1-fraction),'KVET elektrické zdroje')
                    if p.available_heat_kwh[i]:
                        _close(p.available_heat_kwh[i]*_factor(p.heat_resource_factor,i),resource*fraction,'KVET tepelné zdroje')
                    elif resource*fraction and not p.zero_output_heat_weights:
                        raise ValueError('Pohotovostní palivo vyžaduje doložené referenční tepelné váhy.')
                    if p.external_generator_auxiliary_kwh is not None:
                        if p.generator_auxiliary_deficit_kwh[i]>p.external_generator_auxiliary_kwh[i]+1e-10:
                            raise ValueError('Deficit vlastní spotřeby překračuje skutečnou vlastní spotřebu výrobny.')
        return self


def _factor(value, i):
    return value[i] if isinstance(value, list) else value


def _close(a, b, label):
    if not math.isfinite(a + b) or abs(a-b) > 2e-10 * max(1., abs(a), abs(b)):
        raise ArithmeticError('Neuzavřená bilance ' + label)


def _heat_allocate(q, targets, sinks, remaining,priority):
    allocated = {}
    # ENERGETIKA's declared rule: TVsys first, within a service in proportion
    # to current source-side need (emission/distribution already included).
    for service in priority:
        group = [s for s in targets if sinks[s].service == service]
        total = math.fsum(remaining[s] for s in group)
        used = min(q, total)
        for s in group:
            part = used * remaining[s] / total if total else 0.
            allocated[s] = part
            remaining[s] = max(0., remaining[s]-part)
        q -= used
    return allocated, q


def _run(c, initial, capture):
    sources = {p.id:p for p in c.producers}
    sinks = {s.id:s for s in c.heat_sinks}
    state = deepcopy(initial)
    rows = []
    for i in range(len(c.non_epb_load_kwh)):
        need = {s.id:s.required_kwh[i] for s in c.heat_sinks}
        electric = dict((u, v[i]) for u, v in c.electrical_loads_kwh.items())
        for p in c.producers:
            if p.generator_auxiliary_deficit_kwh is None:continue
            deficit=p.generator_auxiliary_deficit_kwh[i]
            weights={s.service:0. for s in c.heat_sinks}
            for s in c.heat_sinks:
                if s.id in p.direct_heat_sinks:weights[s.service]+=s.required_kwh[i]
            total=math.fsum(weights.values())
            if not total and deficit:
                weights=p.zero_output_heat_weights
                if not weights or not math.fsum(weights.values()):raise ValueError('Pomocná energie výrobny bez výstupu potřebuje referenční váhy.')
                total=math.fsum(weights.values())
            if total:
                for u,w in weights.items():electric[u]=electric.get(u,0.)+deficit*w/total
        gross_electric=dict(electric)
        non_epb = c.non_epb_load_kwh[i]
        producers = {}
        store_rows={}
        for p in c.producers:
            native = p.electricity_kwh[i]
            ef = _factor(p.electricity_resource_factor, i)
            battery = p.battery
            b0, r0 = state[p.id]
            standing = b0*battery.self_discharge_per_hour if battery else 0.
            rloss = r0*standing/b0 if b0 else 0.
            state[p.id] = (b0-standing, r0-rloss)
            producers[p.id] = dict(
                production_native_kwh=native, available_native_kwh=native,
                generation_resource_kwh=native*ef, production_resource_factor=ef,
                storage_start_kwh=b0, storage_start_resource_kwh=r0,
                storage_standing_loss_kwh=standing, storage_resource_loss_kwh=rloss,
                conversion_loss_kwh=0., heat_by_sink_kwh={},
                physical_heat_by_sink_kwh={},electric_heat_by_sink_kwh={},
                direct_electricity_by_service_kwh={}, battery_electricity_by_service_kwh={},
                direct_non_epb_kwh=0., battery_non_epb_kwh=0.,
                battery_charge_input_kwh=0., battery_discharge_output_kwh=0.,
                battery_charge_loss_kwh=0., battery_discharge_loss_kwh=0.,
                electricity_to_heat_input_kwh=0., electricity_to_heat_output_kwh=0.,
                heat_to_store_kwh=0.,
                direct_heat_resource_kwh=0., export_kwh=0., export_resource_kwh=0.,
                physical_heat_production_kwh=p.available_heat_kwh[i], unused_heat_kwh=p.available_heat_kwh[i])

        def heat_source(p, electricity=False):
            if p.thermal_store_id is not None:return
            r = producers[p.id]
            if not electricity:
                alloc, unused = _heat_allocate(p.available_heat_kwh[i], p.direct_heat_sinks, sinks, need,p.heat_service_priority)
                r['unused_heat_kwh'] = unused
                r['direct_heat_resource_kwh'] += (p.available_heat_kwh[i]-unused)*_factor(p.heat_resource_factor, i)
            else:
                if not p.direct_electric_heat:
                    return
                conv = p.inverter_efficiency if p.electricity_boundary == 'DC_before_inverter' and p.direct_heat_tap == 'AC_after_inverter' else 1.
                available = min(r['available_native_kwh']*conv, p.direct_heat_power_kw)
                alloc, unused = _heat_allocate(available*p.electricity_to_heat_efficiency, p.direct_heat_sinks, sinks, need,p.heat_service_priority)
                useful = available*p.electricity_to_heat_efficiency-unused
                input_energy = useful/p.electricity_to_heat_efficiency
                native = input_energy/conv
                r['available_native_kwh'] = max(0., r['available_native_kwh']-native)
                r['conversion_loss_kwh'] += native-input_energy
                r['electricity_to_heat_input_kwh'] += input_energy
                r['electricity_to_heat_output_kwh'] += useful
                r['direct_heat_resource_kwh'] += native*r['production_resource_factor']
            for s, q in alloc.items():
                r['heat_by_sink_kwh'][s] = r['heat_by_sink_kwh'].get(s, 0.)+q
                book=r['electric_heat_by_sink_kwh']if electricity else r['physical_heat_by_sink_kwh']
                book[s]=book.get(s,0.)+q

        def stored_heat(stage):
            for s in c.thermal_stores:
                if s.stage!=stage:continue
                available={}
                for heater in s.layout.heaters_in_priority_order:
                    p=sources[heater.physical_source_id];r=producers[p.id]
                    conv=p.inverter_efficiency if p.direct_heat_tap=='AC_after_inverter'else 1.
                    electric=min(r['available_native_kwh']*conv,p.direct_heat_power_kw)*p.electricity_to_heat_efficiency if p.direct_electric_heat else 0.
                    available[p.id]=p.available_heat_kwh[i]+electric
                by_service={u:math.fsum(need[k]for k in s.sink_ids if sinks[k].service==u or
                    u=='heating'and sinks[k].service=='humidity')for u in ['heating','dhw']}
                record=store_core.step(s.layout,state[('thermal',s.id)],dt=1.,dhw=by_service['dhw'],
                    heating=by_service['heating'],circulation=0.,solar=0.,available=available,ambient=s.ambient_c[i])
                state[('thermal',s.id)]=tuple(record['layer_temperatures_end_c'])
                delivered={}
                for u,key in [('dhw','dhw_output_kwh'),('heating','heating_output_kwh')]:
                    q=record[key];den=by_service[u]
                    for k in s.sink_ids:
                        if sinks[k].service!=u and not(u=='heating'and sinks[k].service=='humidity'):continue
                        amount=q*need[k]/den if den else 0.
                        delivered[k]=amount;need[k]=max(0.,need[k]-amount)
                for port in record['heaters']:
                    p=sources[port['physical_source_id']];r=producers[p.id]
                    used=port['total_source_heat_kwh']
                    physical=min(p.available_heat_kwh[i],used);electric=used-physical
                    conv=p.inverter_efficiency if p.direct_heat_tap=='AC_after_inverter'else 1.
                    ac=electric/p.electricity_to_heat_efficiency
                    native=ac/conv
                    r['available_native_kwh']=max(0.,r['available_native_kwh']-native)
                    r['conversion_loss_kwh']+=native-ac
                    r['electricity_to_heat_input_kwh']+=ac
                    r['electricity_to_heat_output_kwh']+=electric
                    r['heat_to_store_kwh']+=used
                    r['unused_heat_kwh']=p.available_heat_kwh[i]-physical
                    r['direct_heat_resource_kwh']+=native*r['production_resource_factor']+physical*_factor(p.heat_resource_factor,i)
                store_rows[s.id]=dict(calculation=record,output_by_sink_kwh=delivered,
                    room_zone_id=s.room_zone_id,physical_stock_count=1)

        for ident in c.heat_priority:
            p = sources[ident]
            heat_source(p)
            if p.heat_position == 'before_electricity':
                heat_source(p, True)
        stored_heat('before_electricity')

        for ident in c.electricity_priority:
            p = sources[ident]
            r = producers[ident]
            inv = p.inverter_efficiency
            ac = r['available_native_kwh']*inv
            total = math.fsum(electric.values())
            used = min(ac, total)
            for use, value in electric.items():
                share = used*value/total if total else 0.
                r['direct_electricity_by_service_kwh'][use] = share
                electric[use] = max(0., value-share)
            other = min(ac-used, non_epb)
            r['direct_non_epb_kwh'] = other
            non_epb -= other
            drawn = (used+other)/inv
            r['available_native_kwh'] = max(0., r['available_native_kwh']-drawn)
            r['conversion_loss_kwh'] += drawn-used-other
            b = p.battery
            if b:
                soc, resources = state[ident]
                eta = b.discharge_efficiency*b.dc_ac_efficiency
                total = math.fsum(electric.values())
                active = not(i == 0 and b.first_sample == 'opening_state_only')
                output = min(total+non_epb, b.discharge_kw, soc*eta) if active else 0.
                epb = min(total, output)
                for use, value in electric.items():
                    part = epb*value/total if total else 0.
                    r['battery_electricity_by_service_kwh'][use] = part
                    electric[use] = max(0., value-part)
                r['battery_non_epb_kwh'] = output-epb
                non_epb -= output-epb
                consumed = output/eta
                consumed_resource = resources*consumed/soc if soc else 0.
                # The bounded discharge can leave a few negative ulps after
                # (soc * eta) / eta. Such a residual must not become negative
                # generation in the next hour or a negative M6 carrier cell.
                # All actual flows remain subject to the balance checks below.
                soc = max(0., soc-consumed)
                resources = max(0., resources-consumed_resource)
                r['battery_delivered_resource_kwh'] = consumed_resource
                r['battery_discharge_output_kwh'] = output
                r['battery_discharge_loss_kwh'] = consumed-output
                eta = b.charge_efficiency*(1. if p.electricity_boundary == 'DC_before_inverter' else b.ac_dc_efficiency)
                # DC charging occurs before the PV inverter. AC sources use
                # their own AC/DC charger. charge_kw is native-side input.
                charge = min(r['available_native_kwh'], b.charge_kw, max(0., b.capacity_kwh-soc)/eta) if active else 0.
                stored = charge*eta
                soc += stored
                resources += charge*r['production_resource_factor']
                r['available_native_kwh'] = max(0., r['available_native_kwh']-charge)
                r['battery_charge_input_kwh'] = charge
                r['battery_charge_loss_kwh'] = charge-stored
                state[ident] = (soc, resources)

        for ident in c.heat_priority:
            p = sources[ident]
            if p.heat_position == 'after_electricity':
                heat_source(p, True)
        stored_heat('after_electricity')

        for p in c.producers:
            r = producers[p.id]
            native = r.pop('available_native_kwh')
            conversion = p.inverter_efficiency
            if p.battery and p.battery.surplus_path == 'through_AC_DC_and_DC_AC':
                conversion *= p.battery.ac_dc_efficiency*p.battery.dc_ac_efficiency
            r['export_kwh'] = native*conversion
            r['conversion_loss_kwh'] += native-r['export_kwh']
            r['export_resource_kwh'] = native*r['production_resource_factor']
            r['storage_end_kwh'], r['storage_end_resource_kwh'] = state[p.id]
            delivered = math.fsum(r['direct_electricity_by_service_kwh'].values())+r['direct_non_epb_kwh']
            _close(r['production_native_kwh'], delivered+r['electricity_to_heat_input_kwh']+
                   r['battery_charge_input_kwh']+r['export_kwh']+r['conversion_loss_kwh'], p.id+' producer')
            _close(r['storage_start_kwh']+r['battery_charge_input_kwh'],
                   r['storage_end_kwh']+r['battery_discharge_output_kwh']+
                   r['battery_charge_loss_kwh']+r['battery_discharge_loss_kwh']+r['storage_standing_loss_kwh'], p.id+' battery')
            _close(math.fsum(r['heat_by_sink_kwh'].values())+r['heat_to_store_kwh']+r['unused_heat_kwh'],
                   r['physical_heat_production_kwh']+r['electricity_to_heat_output_kwh'], p.id+' heat')
        for use, demand in gross_electric.items():
            _close(demand, electric[use]+math.fsum(r['direct_electricity_by_service_kwh'].get(use, 0.)+
                   r['battery_electricity_by_service_kwh'].get(use, 0.) for r in producers.values()), use+' electric')
        for sink in c.heat_sinks:
            stored=math.fsum(r['output_by_sink_kwh'].get(sink.id,0.)for r in store_rows.values())
            _close(sink.required_kwh[i], need[sink.id]+stored+math.fsum(r['heat_by_sink_kwh'].get(sink.id, 0.) for r in producers.values()), sink.id+' thermal')
        if capture:
            rows.append(dict(hour_of_year=i+1, producers=producers,thermal_stores=store_rows,
                             grid_by_service_kwh=electric, non_epb_grid_kwh=non_epb,
                             residual_heat_by_sink_kwh=need,
                             physical_grid_export_kwh=math.fsum(r['export_kwh'] for r in producers.values())))
    return state, rows


def calculate(request):
    c = Request.model_validate(request.model_dump(mode='python') if isinstance(request, Request) else request)
    initial = {p.id:((p.battery.initial_kwh or 0., (p.battery.initial_kwh or 0.)*(p.battery.initial_resource_factor or 0.))
               if p.battery and p.battery.boundary == 'prescribed' else (0., 0.)) for p in c.producers}
    periodic = [p.id for p in c.producers if p.battery and p.battery.boundary == 'periodic']
    for s in c.thermal_stores:
        initial[('thermal',s.id)]=tuple(s.initial_c if s.initial_c is not None else
            [max(0.,min(s.ambient_c))]*len(s.layout.store.layers_bottom_to_top))
        if s.boundary=='periodic_temperatures':periodic.append(('thermal',s.id))
    # Monotone stock iteration is bounded, checks resources as well as energy,
    # and never creates an unexplained opening stock. Prescribed devices do not
    # participate in periodic adjustment.
    for iteration in range(256):
        final, _ = _run(c, initial, False)
        error = max((abs(final[k][j]-initial[k][j]) for k in periodic for j in range(len(initial[k]))), default=0.)
        if error < 1e-9:
            break
        for k in periodic:
            initial[k] = final[k]
    else:
        raise ArithmeticError('Periodická energie nebo původ zdrojů baterie nekonverguje; počáteční zásoba se nesmí vymyslet.')
    final, rows = _run(c, initial, True)
    summary = {}
    for p in c.producers:
        keys = [k for k, v in rows[0]['producers'][p.id].items() if k.endswith('_kwh') and isinstance(v, (int, float))]
        summary[p.id] = dict(kind=p.kind, totals={k:math.fsum(r['producers'][p.id][k] for r in rows) for k in keys},
                             heat_by_sink_kwh={s:math.fsum(r['producers'][p.id]['heat_by_sink_kwh'].get(s, 0.) for r in rows) for s in p.direct_heat_sinks},
                             initial_stock_kwh=initial[p.id][0], final_stock_kwh=final[p.id][0])
    stores={s.id:dict(initial_temperatures_c=list(initial[('thermal',s.id)]),final_temperatures_c=list(final[('thermal',s.id)]),
        output_by_sink_kwh={k:math.fsum(h['thermal_stores'][s.id]['output_by_sink_kwh'].get(k,0.)for h in rows)for k in s.sink_ids},
        source_input_kwh={h.physical_source_id:math.fsum(next(p['total_source_heat_kwh']for p in row['thermal_stores'][s.id]['calculation']['heaters']if p['physical_source_id']==h.physical_source_id)for row in rows)for h in s.layout.heaters_in_priority_order},
        signed_loss_kwh=math.fsum(h['thermal_stores'][s.id]['calculation']['signed_loss_kwh']for h in rows),
        source_review=store_core.SOURCE)for s in c.thermal_stores}
    return dict(method=METHOD, input_sha256=digest(c.model_dump(mode='json')), source_review=SOURCE_REVIEW,
                thermal_stores=stores,
                hours=len(rows), hourly=rows, producers=summary, periodic_iterations=iteration+1,
                grid_export_kwh=math.fsum(r['physical_grid_export_kwh'] for r in rows),
                grid_by_service_kwh={u:math.fsum(r['grid_by_service_kwh'][u] for r in rows) for u in c.electrical_loads_kwh},
                residual_heat_by_sink_kwh={s.id:[r['residual_heat_by_sink_kwh'][s.id] for r in rows] for s in c.heat_sinks},
                source_resources_separate_from_electricity=True,
                whole_PENB_accepted=False, can_issue=False)
