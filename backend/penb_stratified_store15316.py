"""Current EN15316-5 Method A: one physical stratified water store.

Explicit heat ports with optional declared source conversion accounting.
A heat-port owner supplies the available thermal output; actual use is
accounted only after the physical storage step has settled.
The two state boundaries are distinguished: a prescribed diagnostic opening
stock must never become free renewable heat in an annual PENB.
"""
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_energy_carriers import InputCarrier

METHOD = 'CSN-EN15316-5:2026-MethodA-one-physical-water-store-v1'
SOURCE = dict(standard='ČSN EN15316-5:2026 / EN15316-5:2025', catalogue='522970',
    source_sha256='fc46bed0349f9338750c29c7276c9aa932232c2d902bef42a9b04cb3acaf1643',
    clauses=['6.2', '6.4.3 Eq9–45', '6.4.6 Eq67', 'AnnexC'],
    loss_units='W/K times K times h divided by1000 gives kWh; dimensional normalization, not an official corrigendum',
    defaults='Every product/connection/control/recovery operand is explicit; informative AnnexB is not claimed to be a Czech national choice',
    full_normative_method_accepted=False)
Positive = Annotated[Number, Field(gt=0, le=1e9)]
Nonnegative = Annotated[Number, Field(ge=0, le=1e9)]
Temperature = Annotated[Number, Field(ge=0, le=110)]
Ambient = Annotated[Number, Field(ge=-40, le=100)]
Series = Annotated[list[Nonnegative], Field(min_length=1, max_length=8760)]


def mix_inversions(t, c, *, on_pool=None):
    # Lazy component reuse avoids a schema import cycle when the solar system
    # opts into this current MethodA layout. The original mixing math stays put.
    from .penb_solar_thermal_hourly import mix_inversions as mix
    return mix(t,c,on_pool=on_pool)


class Layer(Model):
    volume_l: Positive
    loss_w_k: Nonnegative
    connection_factor: Annotated[Number, Field(ge=1, le=5)]
    additional_connection_loss_w_k: Nonnegative


class Store(Model):
    physical_store_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    method_selection_basis: Basis
    connection_basis: Basis
    recoverable_basis: Basis
    density_kg_m3: Positive
    specific_heat_wh_kg_k: Literal[1.16]
    layers_bottom_to_top: list[Layer] = Field(min_length=1, max_length=10)
    connection_method: Literal['declared_aggregate', 'detailed_no_draw_no_circulation']
    recoverable_fraction: Annotated[Number, Field(ge=0, le=1)]
    maximum_c: Temperature

    @model_validator(mode='after')
    def connection(self):
        for layer in self.layers_bottom_to_top:
            if self.connection_method == 'declared_aggregate' and layer.additional_connection_loss_w_k:
                raise ValueError('Souhrnná a podrobná přirážka přípojek nesmí tutéž ztrátu zdvojit.')
            if self.connection_method == 'detailed_no_draw_no_circulation' and layer.connection_factor != 1:
                raise ValueError('Podrobné přípojky vyžadují f_conn=1.')
        return self

    def volumes(self):
        return np.array([r.volume_l for r in self.layers_bottom_to_top])

    def capacities(self):
        return self.volumes()*self.density_kg_m3*self.specific_heat_wh_kg_k/1e6


class Heater(Model):
    physical_source_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    control_basis: Basis
    layer: Annotated[int, Field(ge=1, le=10)]
    thermal_power_kw: Nonnegative
    on_c: Temperature
    off_c: Temperature
    serves_heating: bool
    serves_dhw: bool
    connection: Literal['direct', 'heat_exchanger']
    heat_exchanger_w_k: Positive | None = None
    mass_flow_kg_s: Positive | None = None

    @model_validator(mode='after')
    def physical(self):
        if self.on_c > self.off_c or not (self.serves_heating or self.serves_dhw):
            raise ValueError('Zdroj vyžaduje seřazené teploty řízení a skutečně obsluhovanou službu.')
        hx = self.connection == 'heat_exchanger'
        if hx != (self.heat_exchanger_w_k is not None and self.mass_flow_kg_s is not None):
            raise ValueError('Výměník vyžaduje svůj H a hmotnostní průtok; přímé připojení je nesmí předstírat.')
        if not hx and (self.heat_exchanger_w_k is not None or self.mass_flow_kg_s is not None):
            raise ValueError('Přímé připojení nesmí obsahovat nevyužité parametry výměníku.')
        return self


class Layout(Model):
    method: Literal['CSN-EN15316-5:2026-MethodA-one-physical-water-store-v1']
    source_basis: Basis
    control_basis: Basis
    store: Store
    heaters_in_priority_order: list[Heater] = Field(max_length=10)
    withdrawal_order: Literal['DHW_circulation_then_heating']
    simultaneous_dhw: Literal['eq17_supplementary_energy_correction', 'report_shortfall_no_concurrent_backup']
    cold_c: Temperature
    required_dhw_c: Temperature
    heating_minimum_c: Temperature
    heating_connection_layer: Annotated[int, Field(ge=1, le=10)]
    solar_connection_layer: Literal[1]

    @model_validator(mode='after')
    def connections(self):
        count = len(self.store.layers_bottom_to_top)
        if self.heating_connection_layer > count or any(h.layer > count for h in self.heaters_in_priority_order):
            raise ValueError('Připojení odkazuje na neexistující vrstvu zásobníku.')
        ids = [h.physical_source_id for h in self.heaters_in_priority_order]
        if len(ids) != len(set(ids)):
            raise ValueError('Jeden fyzický zdroj smí vlastnit jen jeden výkonový rozpočet.')
        if not self.cold_c < self.required_dhw_c <= self.store.maximum_c:
            raise ValueError('Požadovaná TV musí být nad studenou vodou a uvnitř rozsahu zásobníku.')
        if not self.cold_c <= self.heating_minimum_c <= self.store.maximum_c:
            raise ValueError('Teplotní mez vytápění musí být uvnitř rozsahu zásobníku.')
        if any(h.off_c > self.store.maximum_c or h.on_c < self.cold_c for h in self.heaters_in_priority_order):
            raise ValueError('Řízení zdroje je mimo rozsah vody v zásobníku.')
        # The stated Eq28 advance can only be replenished by a heater whose
        # affected layers actually include the SH takeoff, not a top DHW-only rod.
        if any(h.serves_heating and h.layer > self.heating_connection_layer for h in self.heaters_in_priority_order):
            raise ValueError('Zdroj pro vytápění musí ovlivnit vrstvu skutečného odběru H.')
        return self


class MethodAInitialization(Model):
    source_basis: Basis
    heater_id_by_layer: dict[Annotated[int,Field(ge=1,le=10)],str]

    def temperatures(self, layout):
        temperatures = [layout.cold_c]*len(layout.store.layers_bottom_to_top)
        heaters = {h.physical_source_id:h for h in layout.heaters_in_priority_order}
        selected = self.heater_id_by_layer
        affected = {layer for h in heaters.values()
                    for layer in range(h.layer,len(temperatures)+1)}
        if set(selected) != affected:
            raise ValueError('Počáteční stav musí přiřadit dohřev právě všem ovlivněným vrstvám.')
        for layer, source in selected.items():
            heater = heaters.get(source)
            if heater is None or heater.layer > layer:
                raise ValueError('Počáteční stav odkazuje na dohřev, který danou vrstvu neovlivňuje.')
            temperatures[layer-1] = heater.off_c
        if any(a>b for a,b in zip(temperatures,temperatures[1:])):
            raise ValueError('Doložené počáteční teploty musí zachovat stabilní vrstvení zásobníku.')
        return temperatures


class SourceConversion(Model):
    source_basis: Basis
    input_boundary: Literal['delivered_carrier_on_net_calorific_value_for_fuels']
    carrier: InputCarrier
    efficiency_to_store_ports: Annotated[Number, Field(gt=0, le=1)]
    external_active_auxiliary_w: Annotated[Number, Field(ge=0, le=1e5)]
    runtime_boundary: Literal['fixed_output_at_heater_thermal_power_no_standby']


def convert_source_heat(heat, power_kw, conversion):
    runtime = heat/power_kw if heat else 0.
    carrier_input = heat/conversion.efficiency_to_store_ports
    if not math.isfinite(carrier_input):
        raise ValueError('Výpočet energonositele zdroje překročil číselný rozsah.')
    return dict(carrier_input_kwh=carrier_input, active_runtime_h=runtime,
                auxiliary_electricity_kwh=runtime*conversion.external_active_auxiliary_w/1000)


class DrawCirculationSplit(Model):
    source_basis: Basis
    first_duration_fraction: Annotated[Number, Field(gt=0, lt=1)]
    draw_first: bool
    first_available_heat_kwh: dict[str, Annotated[Number, Field(ge=0)]]
    first_heating_heat_kwh: Annotated[Number, Field(ge=0)] | None = Field(
        default=None, exclude_if=lambda value: value is None)

    purpose: Literal['service_switch'] | None = Field(default=None,
        exclude_if=lambda value: value is None)


class ScheduledStoreStep(Model):
    duration_fraction: Annotated[Number, Field(gt=0, lt=1)]
    dhw_kwh: Annotated[Number, Field(ge=0)]
    heating_kwh: Annotated[Number, Field(ge=0)]
    circulation_kwh: Annotated[Number, Field(ge=0)]
    available_source_heat_kwh: dict[str, Annotated[Number, Field(ge=0)]]

    @model_validator(mode='after')
    def separate_water_ports(self):
        if self.dhw_kwh>0 and self.circulation_kwh>0:
            raise ValueError('Dílčí krok musí oddělit odběr TV a cirkulaci.')
        return self


class StoreIntervalSchedule(Model):
    source_basis: Basis
    steps: list[ScheduledStoreStep] = Field(min_length=2,max_length=60)


class Request(Model):
    method: Literal['CSN-EN15316-5:2026-MethodA-one-physical-water-store-v1']
    layout: Layout
    interval_basis: Basis
    availability_basis: Basis
    boundary_basis: Basis
    time_step_hours: Annotated[Number, Field(gt=0, le=1)]
    required_dhw_heat_kwh: Series
    required_heating_heat_kwh: Series
    circulation_no_draw_heat_kwh: Series
    solar_heat_kwh: Series
    available_source_heat_kwh: dict[str, Series]
    ambient_c: Annotated[list[Ambient], Field(min_length=1, max_length=8760)]
    state_boundary: Literal['prescribed_initial_temperatures', 'periodic_temperatures']
    initial_layer_temperatures_c: list[Temperature] | None = None
    source_conversions: dict[str, SourceConversion] | None = Field(default=None, exclude_if=lambda v: v is None)

    draw_circulation_splits: dict[int, DrawCirculationSplit] = Field(
        default_factory=dict, exclude_if=lambda v: not v)

    interval_schedules: dict[int, StoreIntervalSchedule] = Field(
        default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def axes(self):
        n = len(self.required_dhw_heat_kwh)
        arrays = [self.required_heating_heat_kwh, self.circulation_no_draw_heat_kwh,
                  self.solar_heat_kwh, self.ambient_c, *self.available_source_heat_kwh.values()]
        if any(len(row) != n for row in arrays):
            raise ValueError('Všechny skutečné porty zásobníku vyžadují shodný časový krok a osu.')
        ids = {h.physical_source_id for h in self.layout.heaters_in_priority_order}
        if set(self.available_source_heat_kwh) != ids:
            raise ValueError('Dostupné teplo musí pokrýt právě všechny fyzické zdroje, bez skrytého dalšího zdroje.')
        if self.source_conversions is not None and self.source_conversions.keys() != ids:
            raise ValueError('Převod energonositelů musí pokrýt právě fyzické zdroje zásobníku.')
        power = {h.physical_source_id: h.thermal_power_kw for h in self.layout.heaters_in_priority_order}
        for hour, split in self.draw_circulation_splits.items():
            if not 1 <= hour <= n or split.first_available_heat_kwh.keys() != ids:
                raise ValueError('Rozpis odběru a cirkulace vyžaduje platný interval a právě všechny fyzické zdroje.')
            i = hour - 1
            draw_and_circulation=self.required_dhw_heat_kwh[i]>0 and self.circulation_no_draw_heat_kwh[i]>0
            if (self.solar_heat_kwh[i]>0 or not (draw_and_circulation or split.purpose=='service_switch')):
                raise ValueError('Dílčí kroky vyžadují odběr s cirkulací nebo doložené přepnutí služeb, bez přímého solárního nabíjení.')
            heating = self.required_heating_heat_kwh[i]
            if ((heating > 0 and split.first_heating_heat_kwh is None)
                    or not 0. <= (split.first_heating_heat_kwh or 0.) <= heating):
                raise ValueError('Rozpis vytápění musí doložit teplo prvního dílčího kroku v mezích hodinové potřeby.')
            dt = self.time_step_hours * split.first_duration_fraction
            for sid, first in split.first_available_heat_kwh.items():
                second = self.available_source_heat_kwh[sid][i] - first
                if first > power[sid]*dt + 1e-10 or second < -1e-10 or second > power[sid]*(self.time_step_hours-dt) + 1e-10:
                    raise ValueError('Rozpis dostupného tepla překračuje rozpočet nebo výkon dílčího kroku.')
        if self.interval_schedules.keys() & self.draw_circulation_splits.keys():
            raise ValueError('Jeden interval zásobníku smí mít právě jeden rozpis.')
        for hour,schedule in self.interval_schedules.items():
            if not 1<=hour<=n or self.solar_heat_kwh[hour-1]>0:
                raise ValueError('Rozpis vyžaduje platný interval bez přímého solárního nabíjení.')
            i=hour-1
            for field,total in [('duration_fraction',1.),('dhw_kwh',self.required_dhw_heat_kwh[i]),
                    ('heating_kwh',self.required_heating_heat_kwh[i]),('circulation_kwh',self.circulation_no_draw_heat_kwh[i])]:
                if not math.isclose(math.fsum(getattr(step,field) for step in schedule.steps),
                                    total,rel_tol=0.,abs_tol=1e-10):
                    raise ValueError('Dílčí kroky neuzavírají hodinový rozpis: '+field)
            for step in schedule.steps:
                if step.available_source_heat_kwh.keys()!=ids or any(
                        q>power[sid]*self.time_step_hours*step.duration_fraction+1e-10
                        for sid,q in step.available_source_heat_kwh.items()):
                    raise ValueError('Dílčí krok neodpovídá fyzickým zdrojům nebo jejich výkonu.')
            for sid in ids:
                if not math.isclose(math.fsum(step.available_source_heat_kwh[sid] for step in schedule.steps),
                                    self.available_source_heat_kwh[sid][i],rel_tol=0.,abs_tol=1e-10):
                    raise ValueError('Dílčí kroky neuzavírají hodinový rozpočet zdroje '+sid+'.')
        initial = self.initial_layer_temperatures_c
        if (self.state_boundary == 'prescribed_initial_temperatures') != (initial is not None):
            raise ValueError('Počáteční zásoba a periodický výpočet jsou odlišné okrajové podmínky.')
        if initial is not None and (len(initial) != len(self.layout.store.layers_bottom_to_top) or
                any(t > self.layout.store.maximum_c for t in initial) or any(a > b for a,b in zip(initial,initial[1:]))):
            raise ValueError('Počáteční vrstvám musí odpovídat stabilní teplotní profil uvnitř rozsahu zásobníku.')
        return self


class FinerStepRequired(ValueError):
    pass


def _draw(t, c, volumes, cold, required, need, *, owners=None, known=None, trace=None):
    """Eq9–22, arbitrary source density, exact finite segment piston refill."""
    remaining = need; draw = 0.; served = 0.
    for i in range(len(t)-1,-1,-1):
        q = min(remaining, max(0., c[i]*(t[i]-cold))) if t[i] >= required else 0.
        if q:
            draw += q*volumes[i]/(c[i]*(t[i]-cold)); remaining -= q; served += q
            if owners is not None and len(owners[i])==1 and None not in owners[i]:
                known[next(iter(owners[i]))] += q
    edges = np.r_[0., np.cumsum(volumes)]; result = np.full(len(t), cold)
    shifted = [set() for _ in t] if owners is not None else None
    moved = np.zeros_like(trace['stock']) if trace is not None and trace['valid'] else None
    for i in range(len(t)):
        e = cold*max(0., min(edges[i+1], draw)-edges[i])
        for j in range(len(t)):
            length = max(0., min(edges[i+1],edges[j+1]+draw)-max(edges[i],edges[j]+draw))
            e += length*t[j]
            if moved is not None and length>0:
                moved[i] += trace['stock'][j]*(length/volumes[j])
            if shifted is not None and length>0:
                shifted[i].update(owners[j])
        result[i] = e/volumes[i]
    if shifted is not None:
        owners[:] = shifted
    if moved is not None:
        trace['withdrawn'] += trace['stock'].sum(axis=0)-moved.sum(axis=0)
        trace['stock'] = moved
    return result, served, draw


def _mix_with_owners(t, capacities, owners, trace=None):
    def pool(first,last):
        weights=capacities[first:last]/capacities[first:last].sum()
        heat=trace['stock'][first:last].sum(axis=0)
        trace['stock'][first:last]=weights[:,None]*heat

    mixed = mix_inversions(t,capacities,
        on_pool=pool if trace is not None and trace['valid'] else None)
    if owners is not None and np.any(t!=mixed):
        # A pooled inversion has one final temperature. Adjacent independent
        # pools at that same temperature are conservatively treated as one.
        boundaries = [0, *(np.flatnonzero(np.diff(mixed)!=0)+1), len(mixed)]
        for first,last in zip(boundaries,boundaries[1:]):
            if np.any(t[first:last]!=mixed[first:last]):
                union = set().union(*owners[first:last])
                owners[first:last] = [union.copy() for _ in range(first,last)]
    return mixed


def _trace_heat(trace, index, change, column, *, removal_tag=None):
    if trace is None or not trace['valid'] or change==0:
        return
    stock=trace['stock'][index]
    if change>0:
        stock[column]+=change
        trace['charged'][column]+=change
        return
    total=float(stock.sum())
    if total+change < -1e-9:
        trace['valid']=False
    elif total>0:
        removed=stock*min(1.,-change/total)
        stock-=removed
        trace['other_removed']+=removed
        if removal_tag in trace:
            trace[removal_tag]+=removed



def _range(t, maximum, label):
    if np.min(t) < -1e-8 or np.max(t) > maximum+1e-8:
        raise FinerStepRequired(f'{label}: mezistav vody je mimo0–{maximum:g}°C; zkraťte skutečný časový krok nebo opravte regulaci/kapacitu.')


def step(layout, previous, *, dt, dhw, heating, circulation, solar, available, ambient, collector_port=None, owners=None, trace=None):
    """One actual interval, each source budget decremented exactly once.

    Solar is an already accepted physical heat port. Collector coupling must
    solve it together with the tank; this function never guesses production.
    """
    s = Layout.model_validate(layout); store = s.store; c = store.capacities(); v = store.volumes()
    t = np.array(previous, dtype=float, copy=True)
    if t.shape != c.shape or not np.isfinite(t).all() or not 0 < dt <= 1:
        raise ValueError('Neplatný stav nebo skutečný časový krok vrstveného zásobníku.')
    _range(t, store.maximum_c, 'Počáteční stav')
    values = [dt, dhw, heating, circulation, solar, ambient, *available.values()]
    if not all(math.isfinite(x) for x in values) or min(dhw, heating, circulation, solar, *available.values()) < 0:
        raise ValueError('Tepelné porty musí být konečné a nezáporné; okolní teplota je samostatný podepsaný operand.')
    if set(available) != {h.physical_source_id for h in s.heaters_in_priority_order}:
        raise ValueError('Časový krok musí obsahovat právě fyzické zdroje zásobníku.')
    before = float(np.dot(c,t)); initial = t.copy()
    budgets = {h.physical_source_id:min(float(available[h.physical_source_id]), h.thermal_power_kw*dt)
               for h in s.heaters_in_priority_order}
    original_budgets = budgets.copy(); correction = {k:0. for k in budgets}
    known = dict.fromkeys(budgets,0.) if owners is not None else None
    t, qw, drawn = _draw(t,c,v,s.cold_c,s.required_dhw_c,dhw,owners=owners,known=known,trace=trace)
    affected = [sum(v[h.layer-1:]) for h in s.heaters_in_priority_order if h.serves_dhw]
    draw_limit = min(affected) if affected else sum(v)
    if drawn >= draw_limit-64*np.finfo(float).eps*max(1.,draw_limit):
        raise FinerStepRequired('Odběr dosahuje objemu ovlivněného dohřevem; podle6.2 je nutný kratší krok.')
    gap = max(0.,dhw-qw)
    eligible = sum(budgets[h.physical_source_id] for h in s.heaters_in_priority_order if h.serves_dhw)
    if gap > 1e-12 and gap <= eligible+1e-12 and s.simultaneous_dhw == 'eq17_supplementary_energy_correction':
        # The explicitly allowed Eq17 energy correction passes through the
        # source and useful DHW port. It does NOT create a second stored stock.
        remaining = gap
        for h in s.heaters_in_priority_order:
            if not h.serves_dhw: continue
            k = h.physical_source_id; q = min(remaining,budgets[k])
            correction[k] = q; budgets[k] -= q; remaining -= q
        qw += gap-remaining
    qcirc = circulation if dhw == 0 else 0.   # source Eq23 condition
    _trace_heat(trace,-1,-qcirc,-1)
    t[-1] -= qcirc/c[-1]
    idx = s.heating_connection_layer-1
    usable = float(np.maximum(c[:idx+1]*(t[:idx+1]-s.heating_minimum_c),0.).sum())
    advance = sum(budgets[h.physical_source_id] for h in s.heaters_in_priority_order if h.serves_heating)
    qh = min(heating, usable+advance)
    known_heating = {}
    if qh>0 and owners is not None and len(owners[idx])==1 and None not in owners[idx]:
        # Only heat already in the withdrawal layer has a proven origin.
        # Availability of a later recharge does not identify its source.
        stock = max(0.,float(c[idx]*(t[idx]-s.heating_minimum_c)))
        if stock>0:
            known_heating[next(iter(owners[idx]))] = min(qh,stock)
    _trace_heat(trace,idx,-qh,-1,removal_tag='heating_withdrawn')
    t[idx] -= qh/c[idx]             # Eq29 actual connection, not all layers
    collector_audit = None
    if collector_port is not None:
        if solar != 0:
            raise ValueError('Jeden solární vstup nesmí být předepsán a vypočten zároveň.')
        solar,collector_audit = collector_port(t.copy(),c.copy())
        if not math.isfinite(solar) or solar < 0:
            raise ValueError('Kolektorový port vrátil neplatné přijaté teplo.')
    _trace_heat(trace,0,solar,trace.get('collector_column',-1) if trace is not None else -1)
    t[0] += solar/c[0]             # Eq32 physical solar connection
    if owners is not None and solar>0:
        owners[0].add(None)
    t = _mix_with_owners(t,c,owners,trace)
    heater_rows = []
    for h in s.heaters_in_priority_order:
        k = h.physical_source_id; i = h.layer-1
        need = max(0.,float(np.dot(c[i:],h.off_c-t[i:]))) if t[i] <= h.on_c else 0.
        stored = min(need,budgets[k]); budgets[k] -= stored
        if trace is not None:
            _trace_heat(trace,i,stored,trace['columns'][k])
        t[i] += stored/c[i]
        if owners is not None and stored>0:
            owners[i].add(k)
        t = _mix_with_owners(t,c,owners,trace)
        # Fluid boundary for the amount actually stored, not the separate
        # Eq17 correction which uses the declared DHW delivery temperature.
        mean = float(t[i]); ret = mean
        if h.connection == 'heat_exchanger':
            mean += 1000*stored/(h.heat_exchanger_w_k*dt)
            ret = max(float(t[i]),mean-stored/(3.6*h.mass_flow_kg_s*1.16*dt))
        heater_rows.append(dict(physical_source_id=k,layer=h.layer,requested_stored_heat_kwh=need,
            stored_input_heat_kwh=stored,simultaneous_dhw_heat_kwh=correction[k],
            total_source_heat_kwh=stored+correction[k],nameplate_interval_budget_kwh=original_budgets[k],
            unused_available_source_heat_kwh=float(available[k])-stored-correction[k],
            source_mean_fluid_c=mean,source_return_fluid_c=ret))
    _range(t,store.maximum_c,'Po dodávce zdrojů')
    pre_loss_peak_c=float(np.max(t))
    H = np.array([r.connection_factor*r.loss_w_k for r in store.layers_bottom_to_top])
    if store.connection_method == 'detailed_no_draw_no_circulation' and dhw == 0 and qcirc == 0:
        H += [r.additional_connection_loss_w_k for r in store.layers_bottom_to_top]
    if np.any(H*dt/1000 >= c):
        raise FinerStepRequired('Explicitní ztrátová rovnice39 přestřeluje okolní teplotu; zkraťte krok.')
    loss = H*(t-ambient)*dt/1000
    if owners is not None:
        for i in np.flatnonzero(loss<0):
            owners[i].add(None)
    if trace is not None:
        for i,q in enumerate(loss):
            _trace_heat(trace,i,-q,trace.get('ambient_column',-1),removal_tag='loss_removed')
    t -= loss/c
    t = _mix_with_owners(t,c,owners,trace)
    _range(t,store.maximum_c,'Konečný stav')
    if trace is not None and trace['valid'] and not np.allclose(
            trace['stock'].sum(axis=1), c*(t-s.cold_c), rtol=1e-9,atol=1e-8):
        raise ArithmeticError('Diagnostický původ tepla neuzavírá entalpii vrstev.')
    source_heat = math.fsum(r['total_source_heat_kwh'] for r in heater_rows)
    delta = float(np.dot(c,t)-before)
    residual = solar+source_heat-qw-qcirc-qh-float(loss.sum())-delta
    tol = 2048*np.finfo(float).eps*max(1.,abs(before),solar+source_heat+qw+qcirc+qh+float(abs(loss).sum()))
    if abs(residual)>tol:
        raise ArithmeticError('Jeden fyzický zásobník nemá uzavřenou tepelnou bilanci.')
    return dict(layer_temperatures_start_c=initial.tolist(),layer_temperatures_end_c=t.tolist(),
        pre_loss_peak_c=pre_loss_peak_c,
        **(dict(collector=collector_audit) if collector_audit is not None else {}),
        **(dict(exclusive_draw_by_source=known) if known is not None else {}),
        **(dict(exclusive_heating_by_source=known_heating) if qh>0 and owners is not None else {}),
        dhw_output_kwh=qw,dhw_shortfall_kwh=max(0.,dhw-qw),drawn_volume_l=drawn,
        circulation_output_kwh=qcirc,circulation_suppressed_during_draw_kwh=circulation-qcirc,
        heating_output_kwh=qh,heating_shortfall_kwh=heating-qh,solar_input_kwh=solar,
        heater_input_kwh=source_heat,heaters=heater_rows,signed_loss_kwh=float(loss.sum()),
        ambient_heat_gain_kwh=float(np.maximum(-loss,0.).sum()),
        recoverable_to_room_kwh=float(loss.sum())*store.recoverable_fraction,
        stored_energy_change_kwh=delta,balance_residual_kwh=residual)


def _split_draw_circulation(layout, initial, split, *, dt, dhw, heating, circulation, available, ambient, owners=None, trace=None, step_solver=step):
    first_dt = dt * split.first_duration_fraction
    first_heating = split.first_heating_heat_kwh or 0.
    first = step_solver(layout, initial, dt=first_dt, dhw=dhw if split.draw_first else 0.,
        heating=first_heating, circulation=0. if split.draw_first else circulation, solar=0.,
        available=split.first_available_heat_kwh, ambient=ambient, owners=owners, trace=trace)
    second = step_solver(layout, first['layer_temperatures_end_c'], dt=dt-first_dt,
        dhw=0. if split.draw_first else dhw, heating=heating-first_heating,
        circulation=circulation if split.draw_first else 0., solar=0.,
        available={sid:max(0., q-split.first_available_heat_kwh[sid]) for sid,q in available.items()},
        ambient=ambient, owners=owners, trace=trace)
    return _aggregate_subintervals([dict(duration_h=first_dt,**first),dict(duration_h=dt-first_dt,**second)])


def _aggregate_subintervals(rows):
    first,last=rows[0],rows[-1]
    result=dict(**{key:math.fsum(row[key] for row in rows) for key in first
                   if key.endswith('_kwh') or key=='drawn_volume_l'},
        layer_temperatures_start_c=first['layer_temperatures_start_c'],
        layer_temperatures_end_c=last['layer_temperatures_end_c'],
        pre_loss_peak_c=max(row['pre_loss_peak_c'] for row in rows),
        heaters=[dict(physical_source_id=ports[0]['physical_source_id'], layer=ports[0]['layer'],
                      **{key:math.fsum(port[key] for port in ports) for key in ports[0] if key.endswith('_kwh')})
                 for ports in zip(*(row['heaters'] for row in rows),strict=True)],
        subintervals=rows)
    if 'collector' in first:
        runtime=math.fsum(row['duration_h']*row['collector']['on_fraction'] for row in rows)
        duration=math.fsum(row['duration_h'] for row in rows)
        result['collector']=dict(
            collector_kwh=math.fsum(row['collector']['collector_kwh'] for row in rows),
            loop_loss_kwh=math.fsum(row['collector']['loop_loss_kwh'] for row in rows),
            on_fraction=runtime/duration,pump_runtime_h=runtime,return_c=last['collector']['return_c'],
            complete_store_coupled=True,thermal_cutout=any(row['collector']['thermal_cutout'] for row in rows),
            maximum_absolute_residual_kwh=max(abs(row['collector']['coupled_heat_residual_kwh']) for row in rows))
    return result


def _scheduled_store_interval(layout, initial, schedule, *, dt, ambient, owners, trace, step_solver=step):
    rows=[]
    state=initial
    for portion in schedule.steps:
        duration=dt*portion.duration_fraction
        row=step_solver(layout,state,dt=duration,dhw=portion.dhw_kwh,heating=portion.heating_kwh,
            circulation=portion.circulation_kwh,solar=0.,available=portion.available_source_heat_kwh,
            ambient=ambient,owners=owners,trace=trace)
        rows.append(dict(duration_h=duration,**row))
        state=row['layer_temperatures_end_c']
    return _aggregate_subintervals(rows)


def calculate(request, *, opening_owners=None, collector_solver=None):
    r = Request.model_validate(request); s = r.layout; count = len(r.required_dhw_heat_kwh)
    if collector_solver is not None and (r.state_boundary!='prescribed_initial_temperatures'
            or any(r.solar_heat_kwh)):
        raise ValueError('Přímý kolektor vyžaduje doložený počáteční stav bez předepsaných solárních zisků.')
    def run(initial, retain):
        t = np.array(initial); rows = []; collector_return=float(t[0])
        owners = [set(o) for o in opening_owners] if opening_owners is not None and retain else None
        trace=None
        if owners is not None:
            columns={h.physical_source_id:i for i,h in enumerate(s.heaters_in_priority_order)}
            stock=np.zeros((len(t),len(columns)+1))
            for i,(owners_i,heat) in enumerate(zip(owners,s.store.capacities()*(t-s.cold_c))):
                column=columns[next(iter(owners_i))] if len(owners_i)==1 and None not in owners_i else -1
                stock[i,column]=heat
            trace=dict(columns=columns,stock=stock,opening=stock.sum(axis=0),
                withdrawn=np.zeros(stock.shape[1]),charged=np.zeros(stock.shape[1]),
                other_removed=np.zeros(stock.shape[1]),valid=bool(np.all(stock>=0)))
        for n in range(count):
            ports = dict(dt=r.time_step_hours,dhw=r.required_dhw_heat_kwh[n],
                circulation=r.circulation_no_draw_heat_kwh[n],
                available={k:v[n] for k,v in r.available_source_heat_kwh.items()},ambient=r.ambient_c[n],owners=owners,trace=trace)
            split = r.draw_circulation_splits.get(n+1)
            schedule=r.interval_schedules.get(n+1)
            step_solver=step
            if collector_solver is not None:
                def step_solver(layout,previous,*,solar,**step_ports):
                    nonlocal collector_return
                    result=collector_solver(n,layout,previous,collector_return,**step_ports)
                    collector_return=result['collector']['return_c']
                    return result
            if split is not None:
                row = _split_draw_circulation(s,t,split,heating=r.required_heating_heat_kwh[n],
                    step_solver=step_solver,**ports)
            elif schedule is not None:
                row=_scheduled_store_interval(s,t,schedule,dt=ports['dt'],ambient=ports['ambient'],
                    owners=owners,trace=trace,step_solver=step_solver)
            else:
                row = step_solver(s,t,heating=r.required_heating_heat_kwh[n],solar=r.solar_heat_kwh[n],**ports)
            t = np.array(row['layer_temperatures_end_c'])
            if retain: rows.append(dict(interval=n+1,**row))
        return t, rows, trace
    initial = np.array(r.initial_layer_temperatures_c if r.initial_layer_temperatures_c is not None
                       else [s.cold_c]*len(s.store.layers_bottom_to_top),dtype=float)
    iterations = 0
    if r.state_boundary == 'periodic_temperatures':
        for iterations in range(1000):
            end,_,_ = run(initial,False)
            if np.max(abs(end-initial)) < 1e-8: break
            initial = end
        else:
            raise ArithmeticError('Zásobník nedosáhl periodického stavu; nelze přidat bezplatné počáteční teplo ani obejít hysterezi.')
    end, rows, trace = run(initial,True)
    totals = {k:math.fsum(row[k] for row in rows) for k in rows[0] if k.endswith('_kwh')}
    sources = {h.physical_source_id:math.fsum(next(x['total_source_heat_kwh'] for x in row['heaters']
                if x['physical_source_id']==h.physical_source_id) for row in rows) for h in s.heaters_in_priority_order}
    result = dict(method=METHOD,input=r.model_dump(mode='json'),source_review=SOURCE,
        hourly=rows,totals=totals,source_heat_totals_kwh=sources,
        initial_layer_temperatures_c=initial.tolist(),final_layer_temperatures_c=end.tolist(),
        periodic_temperature_residual_k=float(np.max(abs(end-initial))),state_iterations=iterations+1,
        maximum_balance_residual_kwh=max(abs(interval['balance_residual_kwh'])
            for row in rows for interval in (row, *row.get('subintervals', ()))),
        single_physical_store=True,source_energy_origin_inferred=False,
        recoverable_heat_is_not_automatically_useful=True,
        simultaneous_correction_has_no_second_stored_stock=True,
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        full_normative_method_accepted=False,can_issue=False)
    if trace is not None:
        result['mixed_stock_origin_diagnostic'] = dict(
            complete=trace['valid'], convention='proportional_enthalpy_above_cold_inlet',
            used_for_statutory_coverage=False)
        if trace['valid']:
            withdrawn=trace['withdrawn']
            stored_draw=math.fsum(row['dhw_output_kwh']-math.fsum(
                h['simultaneous_dhw_heat_kwh'] for h in row['heaters']) for row in rows)
            if not math.isclose(float(withdrawn.sum()),stored_draw,rel_tol=1e-9,abs_tol=1e-8):
                raise ArithmeticError('Diagnostický původ tepla neuzavírá odběr ze zásoby.')
            closing=trace['stock'].sum(axis=0)
            residual=trace['opening']+trace['charged']-withdrawn-trace['other_removed']-closing
            maximum=float(np.max(np.abs(residual)))
            if maximum>1e-7:
                raise ArithmeticError('Diagnostický původ tepla neuzavírá bilanci jednotlivých zdrojů.')
            result['mixed_stock_origin_diagnostic'].update(
                maximum_source_balance_residual_kwh=maximum,
                withdrawn_kwh_by_source={sid:float(withdrawn[i]) for sid,i in trace['columns'].items()},
                withdrawn_other_heat_kwh=float(withdrawn[-1]))
    if r.source_conversions is not None:
        power = {heater.physical_source_id: heater.thermal_power_kw for heater in s.heaters_in_priority_order}
        ledger = {sid: [] for sid in power}
        for row in rows:
            for heater in row['heaters']:
                sid = heater['physical_source_id']
                conversion = r.source_conversions[sid]
                heat = heater['total_source_heat_kwh']
                ledger[sid].append(dict(interval=row['interval'], **convert_source_heat(heat,power[sid],conversion)))
        result['source_carrier_accounting'] = {
            sid: dict(carrier=r.source_conversions[sid].carrier, intervals=intervals,
                      carrier_input_kwh=math.fsum(item['carrier_input_kwh'] for item in intervals),
                      auxiliary_electricity_kwh=math.fsum(item['auxiliary_electricity_kwh'] for item in intervals))
            for sid, intervals in ledger.items()}
    return result


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),source_review=SOURCE,
        physical_scope='Single stratified water tank, explicit source availability/priority/positions, DHW/circulation/SH and signed room exchange; Eq17 energy correction uses the same source budget.',
        solar_generation_must_be_coupled=True,source_heat_is_not_fuel_or_electricity=True,
        optional_source_carrier_accounting='Explicit conversion of committed source heat at the shared store ports; no allocation of stored energy to services.',
        full_normative_method_accepted=False,can_issue=False)
