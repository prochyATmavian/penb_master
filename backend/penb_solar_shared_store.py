"""Current Method A solar and auxiliary-source DHW storage.

One physical tank and its true input electricity, before PV/battery dispatch.
This selected all-DHW branch requires no invented H/W source allocation.
Surplus-only immersion control and H/W combination remain different controls.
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
from . import penb_stratified_store15316 as tank, penb_heat_pump
from .penb_stratified_dhw import StoreHeatPumpProfile, _evaluate_heat_pump_subinterval
from .penb_stratified_store15316 import MethodAInitialization

METHOD = 'CSN-EN15316-5:2026-MethodA-solar-resistance-DHW-input-book-v1'
Fraction = Annotated[Number, Field(ge=0,le=1)]


class AlternateSourceControl(Model):
    basis: Basis
    service_by_source_hourly: dict[str,list[Literal['heating','dhw','off','switching']]]
    collector_service_hourly: list[Literal['heating','dhw']] | None = Field(default=None,exclude_if=lambda v:v is None)


class ParallelSourceRuntime(Model):
    heating_h: list[Fraction]
    dhw_h: list[Fraction]


class ParallelSourceControl(Model):
    basis: Basis
    heating_charge_kwh_hourly: list[tank.Nonnegative]
    dhw_charge_kwh_hourly: list[tank.Nonnegative]
    collector_service_hourly: list[Literal['heating','dhw']]
    runtime_by_source: dict[str,ParallelSourceRuntime] = Field(default_factory=dict,exclude_if=lambda v:not v)


class SolarStoreIntervalPortion(Model):
    duration_fraction: Annotated[Number, Field(gt=0,lt=1)]
    dhw_fraction: Fraction
    heating_fraction: Fraction
    circulation_fraction: Fraction | None = Field(default=None,exclude_if=lambda value:value is None)


class SolarStoreIntervalSchedule(Model):
    source_basis: Basis
    portions: list[SolarStoreIntervalPortion] = Field(min_length=2,max_length=60)

    @model_validator(mode='after')
    def complete_interval(self):
        for field in ('duration_fraction','dhw_fraction','heating_fraction'):
            if not math.isclose(math.fsum(getattr(p,field) for p in self.portions),1.,rel_tol=0.,abs_tol=1e-10):
                raise ValueError('Dílčí rozpis solárního zásobníku musí uzavřít hodinu: '+field)
        circulation=[p.circulation_fraction for p in self.portions]
        if any(value is not None for value in circulation):
            if (any(value is None for value in circulation)
                    or not math.isclose(math.fsum(circulation),1.,rel_tol=0.,abs_tol=1e-10)):
                raise ValueError('Cirkulační podíly musí být doložené pro každý úsek a uzavřít hodinu.')
        return self


class SourceTemperatureSupply(Model):
    source_basis: Basis
    available_c: list[tank.Temperature] = Field(min_length=1,max_length=8760)


class SharedStore(Model):
    method: Literal['CSN-EN15316-5:2026-MethodA-solar-resistance-DHW-input-book-v1']
    source_basis: Basis
    electricity_conversion_basis: Basis
    availability_basis: Basis
    layout: tank.Layout
    heater_conversion: Literal['grid_connected_resistance_efficiency_1_before_PV_allocation',
                               'declared_fixed_output_carrier_conversion']
    source_conversions: dict[str,tank.SourceConversion] | None = Field(default=None,exclude_if=lambda v:v is None)
    heat_pump_profiles: dict[str,StoreHeatPumpProfile] = Field(default_factory=dict,exclude_if=lambda value:not value)
    alternate_source_control: AlternateSourceControl | None = Field(default=None,exclude_if=lambda v:v is None)
    parallel_source_control: ParallelSourceControl | None = Field(default=None,exclude_if=lambda v:v is None)
    available_fractions_hourly: dict[str,list[Fraction]]
    source_temperature_supplies: dict[str,SourceTemperatureSupply] = Field(default_factory=dict,exclude_if=lambda value:not value)
    location: Literal['unheated_fixed_ambient', 'thermal_zone_air']
    thermal_zone_id: str | None = None
    initialization: MethodAInitialization | None = Field(default=None,exclude_if=lambda v:v is None)

    interval_schedules: dict[int,SolarStoreIntervalSchedule] = Field(
        default_factory=dict,exclude_if=lambda value:not value)

    separate_circulation_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None)

    def initial_temperatures(self):
        if self.initialization is None:
            return [self.layout.cold_c]*len(self.layout.store.layers_bottom_to_top)
        return self.initialization.temperatures(self.layout)

    @model_validator(mode='after')
    def physical(self):
        if self.separate_circulation_basis is None and any(
                portion.circulation_fraction is not None for schedule in self.interval_schedules.values()
                for portion in schedule.portions):
            raise ValueError('Rozpis cirkulace vyžaduje doložený samostatný cirkulační port.')
        explicit=self.heater_conversion=='declared_fixed_output_carrier_conversion'
        ids={h.physical_source_id for h in self.layout.heaters_in_priority_order}
        if (explicit != (self.source_conversions is not None)
                or (explicit and (self.source_conversions.keys() | self.heat_pump_profiles.keys())!=ids)
                or self.heat_pump_profiles.keys() & (self.source_conversions or {}).keys()
                or (self.heat_pump_profiles and not explicit)):
            raise ValueError('Převod musí být doložen právě pro všechny zdroje zásobníku.')
        if not explicit and any(h.connection!='direct' for h in self.layout.heaters_in_priority_order):
            raise ValueError('Vybrané elektrické zapojení je přímá odporová patrona; vnější výměník potřebuje vlastní oběh a pomocnou elektřinu.')
        if self.layout.store.density_kg_m3 != 1000:
            raise ValueError('Tento kolektorový spoj používá doloženou vodní větev s hustotou1000kg/m³.')
        if set(self.available_fractions_hourly)!={h.physical_source_id for h in self.layout.heaters_in_priority_order}:
            raise ValueError('Kalendář dostupnosti musí pokrýt právě skutečné zdroje dohřevu.')
        n={len(v) for v in self.available_fractions_hourly.values()}
        if n and (len(n)!=1 or not 1<=next(iter(n))<=8760):
            raise ValueError('Dostupnosti dohřevů vyžadují jednu společnou skutečnou časovou osu.')
        if (not self.source_temperature_supplies.keys()<=ids
                or any(len(t.available_c) not in n for t in self.source_temperature_supplies.values())):
            raise ValueError('Teplotní dostupnost musí patřit vlastnímu zdroji a stejné časové ose zásobníku.')
        for sid,profile in self.heat_pump_profiles.items():
            if (self.parallel_source_control is not None or profile.performance_map is None
                    or not isinstance(profile.operating_conditions,list) or profile.subinterval_conditions):
                raise ValueError('Solární dohřev TČ vyžaduje výkonovou mapu a doložený rozpis bez paralelního rozdělení.')
            modes=self.alternate_source_control.service_by_source_hourly.get(sid) if self.alternate_source_control else None
            if modes is not None and len(modes)!=len(self.available_fractions_hourly[sid]):
                raise ValueError('Rozpis solárního dohřevu TČ musí pokrýt jeho časovou osu.')
            if any(not 1<=hour<=len(self.available_fractions_hourly[sid]) for hour in profile.cycling_intervals):
                raise ValueError('Cyklování TČ odkazuje na hodinu mimo časovou osu zásobníku.')
            if any(not profile.at(hour-1).powered for hour in profile.cycling_intervals):
                raise ValueError('Cyklování solárního dohřevu vyžaduje zapnuté TČ.')
            for hour,steps in profile.scheduled_steps.items():
                interval=self.interval_schedules.get(hour)
                if interval is None or not 1<=hour<=len(self.available_fractions_hourly[sid]) or len(steps)!=len(interval.portions):
                    raise ValueError('Dílčí body solárního dohřevu vyžadují stejně dlouhý rozpis zásobníku.')
                mode=modes[hour-1] if modes is not None else 'dhw'
                used={step.service for step in steps}-{'off'}
                valid=used=={'heating','dhw'} if mode=='switching' else used<={mode}
                if not valid or any(step.condition.powered for step in steps)!=profile.at(hour-1).powered:
                    raise ValueError('Dílčí body solárního dohřevu odporují hodinové službě nebo dostupnosti.')
            if any(profile.at(i).powered!=(fraction>0 and (modes is None or modes[i]!='off'))
                   for i,fraction in enumerate(self.available_fractions_hourly[sid])):
                raise ValueError('Napájení solárního dohřevu TČ nesouhlasí s dostupností nebo rozpisem služby.')
        if self.alternate_source_control is not None:
            schedules=self.alternate_source_control.service_by_source_hourly
            if not explicit or schedules.keys()!=ids:
                raise ValueError('Střídavé řízení musí pokrýt právě fyzické zdroje s doloženým převodem.')
            for heater in self.layout.heaters_in_priority_order:
                sid=heater.physical_source_id
                modes=schedules[sid]
                if len(modes)!=len(self.available_fractions_hourly[sid]):
                    raise ValueError('Střídavé řízení musí mít shodnou časovou osu s dostupností.')
                switching={i for i,mode in enumerate(modes,1) if mode=='switching'}
                if switching:
                    profile=self.heat_pump_profiles.get(sid)
                    if (profile is None or not (heater.serves_heating and heater.serves_dhw)
                            or not switching<=profile.scheduled_steps.keys()):
                        raise ValueError('Přepnutí solárního dohřevu vyžaduje oba porty a doložené dílčí kroky TČ.')
                if ('heating' in modes and not heater.serves_heating) or ('dhw' in modes and not heater.serves_dhw):
                    raise ValueError('Střídavé řízení požaduje službu bez fyzického připojení zdroje.')
        parallel=self.parallel_source_control
        if parallel is not None:
            if not explicit or self.alternate_source_control is not None:
                raise ValueError('Paralelní řízení vyžaduje samostatnou volbu a doložené převody zdrojů.')
            if any(not (h.serves_heating and h.serves_dhw) for h in self.layout.heaters_in_priority_order):
                raise ValueError('Vybraná paralelní větev vyžaduje společný uzel obou služeb pro každý zdroj.')
            auxiliary_sources={sid for sid,c in self.source_conversions.items() if c.external_active_auxiliary_w}
            if not auxiliary_sources.issubset(parallel.runtime_by_source) or not parallel.runtime_by_source.keys()<=ids:
                raise ValueError('Hodinová pomocná energie paralelních zdrojů vyžaduje vlastní rozpis provozu.')

            axes={len(parallel.heating_charge_kwh_hourly),len(parallel.dhw_charge_kwh_hourly),
                  len(parallel.collector_service_hourly)}
            for runtime in parallel.runtime_by_source.values():
                axes.update((len(runtime.heating_h),len(runtime.dhw_h)))
            if len(axes|n)!=1 or not 1<=next(iter(axes))<=8760:
                raise ValueError('Paralelní řízení vyžaduje jednu časovou osu skutečných výstupů zdrojů.')
        if (self.location=='thermal_zone_air') != (self.thermal_zone_id is not None):
            raise ValueError('Umístění ve vytápěné místnosti musí uvést skutečnou tepelnou zónu.')
        if self.location=='unheated_fixed_ambient' and self.layout.store.recoverable_fraction:
            raise ValueError('Bez skutečné zóny nelze vratné teplo přidat do budovy.')
        self.initial_temperatures()
        return self


def validate_system(system):
    p=system.method_a_store
    if p is None:return
    if any(profile.cycling_intervals and (system.substeps_per_hour!=1
            or profile.cycling_intervals.keys() & p.interval_schedules.keys())
            for profile in p.heat_pump_profiles.values()):
        raise ValueError('Hodinový podklad cyklování lze použít jen v nedělené hodině solárního zásobníku.')
    t=p.layout;s=system.store
    if not system.serve_dhw:
        raise ValueError('Společný solární zásobník vyžaduje odběr TV.')
    if system.serve_heating and (p.source_conversions is None or t.heating_minimum_c!=system.heating_minimum_c):
        raise ValueError('Kombinovaný zásobník vyžaduje doložený převod zdrojů a shodnou mez vytápění.')
    if not system.serve_heating and (p.alternate_source_control is not None or p.parallel_source_control is not None or
            any(h.serves_heating or not h.serves_dhw for h in t.heaters_in_priority_order)):
        raise ValueError('Zásobník pouze pro TV nesmí obsahovat zdroj vytápění.')
    volumes=t.store.volumes();loss=[r.loss_w_k for r in t.store.layers_bottom_to_top]
    if not math.isclose(float(volumes.sum()),s.volume_l,rel_tol=0,abs_tol=1e-9) or len(volumes)!=len(s.layer_volume_fractions):
        raise ValueError('MetodaA a solární systém musí popisovat právě jeden shodný fyzický objem zásobníku.')
    if not np.allclose(volumes/s.volume_l,s.layer_volume_fractions,rtol=0,atol=1e-12) or loss!=s.layer_loss_w_k:
        raise ValueError('Vrstvy ani ztrátové parametry zásobníku se mezi dvěma porty nesmějí změnit.')
    if (t.cold_c,t.required_dhw_c,t.store.maximum_c)!=(system.cold_water_c,system.hot_water_c,s.maximum_c):
        raise ValueError('Přípojky TV a teplotní limity musí patřit stejnému zásobníku.')


def collector_interval(s,previous,previous_return,irradiance,outdoor,*,loop_ambient_c=None,**ports):
    """Solve collector and COMPLETE MethodA interval from the same old state.

    Eq43/44 use the resulting tank temperature, including backup and loss.
    Candidate evaluations are pure: no trial consumes a physical source
    budget. Only the final accepted row advances the single stored stock.
    """
    p=s.method_a_store;c=s.collector;dt=ports['dt']
    layout=ports.pop('layout',p.layout)
    owners=ports.pop('owners',None)
    trace=ports.pop('trace',None)
    def commit(row, heat):
        if owners is None and trace is None:
            return row
        return tank.step(layout,previous,solar=heat,owners=owners,trace=trace,**ports)
    return solve_collector_interval(c, s.store.solar_heat_exchanger_w_k, layout.store.maximum_c,
        dt, previous_return, irradiance, outdoor,
        evaluate_store=lambda q: tank.step(layout, previous, solar=q, **ports),
        commit_store=commit, loop_ambient_c=loop_ambient_c)


def solve_collector_interval(c, heat_exchanger_w_k, maximum_store_c, dt, previous_return,
                             irradiance, outdoor, *, evaluate_store, commit_store=None,
                             loop_ambient_c=None):
    """Solve one continuous control regime with a pure tank evaluator."""
    loop_air = outdoor if loop_ambient_c is None else loop_ambient_c

    def candidate(q):
        row=evaluate_store(q)
        bottom=row['layer_temperatures_end_c'][0]
        mean_store=bottom+1000*q/(heat_exchanger_w_k*dt)
        returned=max(bottom,mean_store-q/(3.6*c.mass_flow_kg_s*1.16*dt))
        mean=(previous_return+returned)/2+1000*q/(2*c.mass_flow_kg_s*4186*dt)
        raw=c.area_m2*(c.peak_efficiency*c.incidence_modifier*irradiance-
            c.linear_loss_w_m2k*(mean-outdoor)-c.quadratic_loss_w_m2k2*(mean-outdoor)**2)*dt/1000
        loss=c.loop_loss_w_k*(mean-loop_air)*dt/1000
        return row,returned,raw,loss

    def commit(row, heat):
        return row if commit_store is None else commit_store(row, heat)

    zero=candidate(0.)
    def off():
        row,ret,_,_=zero
        row=commit(row,0.)
        row['collector']=dict(collector_kwh=0.,loop_loss_kwh=0.,return_c=ret,on_fraction=0.,
            complete_store_coupled=True,temperature_source='final MethodA bottom layer',
            coupled_heat_residual_kwh=0.,thermal_cutout=False)
        return row
    if irradiance==0 or zero[2]-zero[3]<=0:return off()
    # A nonnegative-water-temperature upper energy bound. Squared collector
    # loss is always subtracted; positive ambient pickup is not silently lost.
    upper=(c.area_m2*(c.peak_efficiency*c.incidence_modifier*irradiance+
        c.linear_loss_w_m2k*max(0.,outdoor))+c.loop_loss_w_k*max(0.,loop_air))*dt/1000
    lo=0.;hi=upper;chosen=zero;iterations=45
    if c.linear_loss_w_m2k==c.quadratic_loss_w_m2k2==c.loop_loss_w_k==0:
        # Exact lossless closed form, still evaluated against the whole tank
        # and its physical cutout. No iterative trials when none are needed.
        try:
            chosen=candidate(upper);lo=upper;iterations=0
        except tank.FinerStepRequired:pass
    for _ in range(iterations):
        q=(lo+hi)/2
        try:trial=candidate(q)
        except tank.FinerStepRequired:
            hi=q;continue
        if trial[2]-trial[3]>=q:
            lo=q;chosen=trial
        else:hi=q
    q = lo
    threshold = 3*c.pump_w*dt/1000
    row,returned,raw,loss=chosen
    cutout=max(row['pre_loss_peak_c'],max(row['layer_temperatures_end_c']))>=maximum_store_c-1e-6
    energy_tolerance=1e-8
    # A genuine cutout shortens the interval after the available loop heat
    # qualifies. An unconstrained point below the threshold remains off.
    if q < threshold and not (q>energy_tolerance and cutout and raw-loss>=threshold):
        # Bisection retains the lower feasible endpoint. At the inclusive
        # threshold it may still be one numerical step below the true root.
        if threshold > upper:
            return off()
        try:
            trial = candidate(threshold)
        except tank.FinerStepRequired:
            return off()
        if trial[2]-trial[3] < threshold-1e-12:
            return off()
        q = threshold
        row,returned,raw,loss=trial
        cutout=max(row['pre_loss_peak_c'],max(row['layer_temperatures_end_c']))>=maximum_store_c-1e-6
    residual=raw-loss-q
    if abs(residual)>energy_tolerance*max(1.,q) and not cutout:
        raise ArithmeticError('Společná iterace kolektoru a řízeného dohřevu nemá souhlasný bod; zkraťte skutečný krok, nikoli dodatečně přizpůsobte výrobu.')
    fraction=min(1.,q/(raw-loss)) if raw>loss else 0.
    row=commit(row,q)
    row['collector']=dict(collector_kwh=raw*fraction,loop_loss_kwh=loss*fraction,
        return_c=returned,on_fraction=fraction,complete_store_coupled=True,
        temperature_source='final MethodA bottom layer',coupled_heat_residual_kwh=residual,
        thermal_cutout=bool(cutout))
    return row


def calculate_bound_store(system, request, irradiance, outdoor, *, heated_room_c=None):
    from . import penb_solar_thermal_hourly as solar

    s=solar.System.model_validate(system)
    r=tank.Request.model_validate(request)
    store=s.method_a_store
    n=len(r.ambient_c)
    ir,ta=(np.asarray(values,dtype=float) for values in (irradiance,outdoor))
    if any(values.shape!=(n,) or not np.isfinite(values).all() for values in (ir,ta)) or np.any((ir<0)|(ir>1500)):
        raise ValueError('Přímý kolektor a zásobník vyžadují jednu úplnou časovou osu.')
    if (store is None or store.heat_pump_profiles or store.layout!=r.layout or s.substeps_per_hour*r.time_step_hours!=1.
            or r.initial_layer_temperatures_c!=store.initial_temperatures()
            or r.source_conversions!=store.source_conversions
            or (not s.serve_heating and any(r.required_heating_heat_kwh))
            or (not s.serve_dhw and any(r.required_dhw_heat_kwh))):
        raise ValueError('Přímý kolektor a výpočet musí popisovat shodný fyzický zásobník a jeho porty.')
    for heater in r.layout.heaters_in_priority_order:
        sid=heater.physical_source_id
        expected=np.asarray(store.available_fractions_hourly[sid])*heater.thermal_power_kw*r.time_step_hours
        if expected.shape!=(n,) or not np.allclose(r.available_source_heat_kwh[sid],expected,rtol=0.,atol=1e-10):
            raise ValueError('Přímý kolektor vyžaduje shodný rozpočet každého zdroje zásobníku.')
    loop_air=solar.loop_ambient(s.collector,ta,heated_room_c)

    def solve(index,layout,previous,previous_return,**ports):
        return collector_interval(s,previous,previous_return,ir[index],ta[index],
            loop_ambient_c=loop_air[index],layout=layout,**ports)

    initialization=store.initialization
    owners_by_layer=initialization.heater_id_by_layer if initialization is not None else {}
    opening_owners=[{owners_by_layer[layer]} if layer in owners_by_layer else set()
                    for layer in range(1,len(r.initial_layer_temperatures_c)+1)]
    return tank.calculate(r,opening_owners=opening_owners,collector_solver=solve)


def solar_heat_pump_steps(profile,hour):
    scheduled=profile.scheduled_steps[hour+1]
    return tuple((penb_heat_pump.OperatingPoint.model_validate(
        penb_heat_pump.interpolate(profile.performance_map,step.condition)[0]),step.cycling)
        for step in scheduled)


def calculate(system,dhw,irradiance,outdoor,ambient,*,heating=None,heated_room_c=None,circulation=None):
    from . import penb_solar_thermal_hourly as solar
    s=solar.System.model_validate(system);validate_system(s);p=s.method_a_store
    if p is None:raise ValueError('Chybí výslovně vybraný společný zásobník.')
    arrays=[np.asarray(x,dtype=float) for x in (dhw,irradiance,outdoor,ambient)]
    n=len(arrays[0]);w,ir,ta,amb=arrays
    heating_load=np.zeros(n) if heating is None else np.asarray(heating,dtype=float)
    if heating_load.shape!=(n,) or not np.isfinite(heating_load).all() or np.any(heating_load<0) or (not s.serve_heating and np.any(heating_load)):
        raise ValueError('Odběr vytápění musí být nezáporný a odpovídat zapojení i časové ose zásobníku.')
    if not n or any(a.shape!=(n,) or not np.isfinite(a).all() for a in arrays) or np.any(w<0) or np.any((ir<0)|(ir>1500)):
        raise ValueError('Kolektor, skutečný odběr a okolí zásobníku vyžadují společnou konečnou časovou osu.')
    if any(len(a)!=n for a in p.available_fractions_hourly.values()):
        raise ValueError('Skutečná časová osa dohřevu neodpovídá ostatním fyzickým portům.')
    if any(not 1<=hour<=n for hour in p.interval_schedules):
        raise ValueError('Rozpis solárního zásobníku odkazuje na hodinu mimo výpočet.')
    loop=np.zeros(n) if circulation is None else np.asarray(circulation,dtype=float)
    if (loop.shape!=(n,) or not np.isfinite(loop).all() or np.any(loop<0)
            or (np.any(loop) and p.separate_circulation_basis is None)):
        raise ValueError('Cirkulační tok vyžaduje nezápornou časovou řadu a doložený samostatný port.')
    loop_air = solar.loop_ambient(s.collector, ta, heated_room_c)
    dt=1/s.substeps_per_hour
    default_steps=((dt,dt,dt,dt),)*s.substeps_per_hour
    custom_steps={hour-1:tuple((step.duration_fraction,step.dhw_fraction,step.heating_fraction,step.circulation_fraction or 0.)
        for step in schedule.portions) for hour,schedule in p.interval_schedules.items()}
    for hour in np.flatnonzero(loop>0):
        portions=custom_steps.get(hour,default_steps)
        if (not math.isclose(math.fsum(portion[3] for portion in portions),1.,rel_tol=0.,abs_tol=1e-10)
                or (w[hour]>0 and any(portion[1]>0 and portion[3]>0 for portion in portions))):
            raise ValueError(f'Odběr TV a cirkulace vyžadují oddělené úseky v hodině {hour+1}.')
    conversions=p.source_conversions or {}
    power={h.physical_source_id:h.thermal_power_kw for h in p.layout.heaters_in_priority_order}
    controls=p.alternate_source_control
    parallel=p.parallel_source_control
    if parallel is not None and len(parallel.collector_service_hourly)!=n:
        raise ValueError('Časová osa paralelního řízení nesouhlasí s odběry zásobníku.')
    layouts={}
    heaters=p.layout.heaters_in_priority_order
    schedules=controls.service_by_source_hourly if controls is not None else None
    def layout_for(modes):
        if modes not in layouts:
            layouts[modes]=p.layout.model_copy(update={'heaters_in_priority_order':[
                heater.model_copy(update={'serves_heating':mode=='heating','serves_dhw':mode=='dhw'})
                for heater,mode in zip(heaters,modes,strict=True) if mode!='off']})
        return layouts[modes]
    hp_schedules={(sid,hour-1):solar_heat_pump_steps(profile,hour-1)
                  for sid,profile in p.heat_pump_profiles.items() for hour in profile.scheduled_steps}
    initial=np.asarray(p.initial_temperatures());return_initial=float(initial[0])
    def run(start,return_start,retain):
        t=start.copy();returned=return_start;rows=[]
        for hour in range(n):
            sums=dict(heating_kwh=0.,dhw_kwh=0.,collector_kwh=0.,loop_loss_kwh=0.,
                accepted_solar_kwh=0.,store_loss_kwh=0.,pump_kwh=0.,pump_runtime_h=0.,controller_kwh=s.collector.controller_w/1000,
                resistance_input_kwh=0.,source_heat_kwh=0.,recoverable_to_room_kwh=0.,ambient_heat_gain_kwh=0.,
                balance_error_kwh=0.,dhw_shortfall_kwh=0.,heating_shortfall_kwh=0.,storage_change_kwh=0.)
            if p.separate_circulation_basis is not None:
                sums['circulation_kwh']=0.
            sources={h.physical_source_id:0. for h in p.layout.heaters_in_priority_order}
            heat_pump={sid:dict(carrier='electricity',carrier_input_kwh=0.,environment_kwh=0.,
                generation_loss_kwh=0.,thermal_output_kwh=0.,active_runtime_h=0.,auxiliary_electricity_kwh=0.)
                for sid in p.heat_pump_profiles}
            direct_dhw=dict.fromkeys(sources,0.)
            receiver={sid:dict(stored_input_heat_kwh=0.,simultaneous_dhw_heat_kwh=0.,required_supply_c=0.)
                for sid in p.source_temperature_supplies}
            for index,(duration,water_share,heating_share,loop_share) in enumerate(custom_steps.get(hour,default_steps)):
                if schedules is not None:
                    modes=tuple(p.heat_pump_profiles[heater.physical_source_id].scheduled_steps[hour+1][index].service
                        if schedules[heater.physical_source_id][hour]=='switching'
                        else schedules[heater.physical_source_id][hour] for heater in heaters)
                    layout=layout_for(modes)
                else:
                    layout=p.layout
                points={sid:hp_schedules[sid,hour][index] if (sid,hour) in hp_schedules
                        else (profile.at(hour),profile.cycling_intervals.get(hour+1))
                        for sid,profile in p.heat_pump_profiles.items()}
                row=collector_interval(s,t,returned,ir[hour],ta[hour],dt=duration,
                    dhw=w[hour]*water_share,heating=heating_load[hour]*heating_share,circulation=loop[hour]*loop_share,
                    loop_ambient_c=loop_air[hour],
                    available={h.physical_source_id:duration*p.available_fractions_hourly[h.physical_source_id][hour]*
                               (min(h.thermal_power_kw,points[h.physical_source_id][0].full_load_output_kw)
                                if points[h.physical_source_id][0].powered else 0.)
                               if h.physical_source_id in heat_pump else
                               h.thermal_power_kw*duration*p.available_fractions_hourly[h.physical_source_id][hour]
                               for h in layout.heaters_in_priority_order},ambient=float(amb[hour]),layout=layout)
                t=np.array(row['layer_temperatures_end_c']);col=row['collector'];returned=col['return_c']
                for key,field in [('dhw_kwh','dhw_output_kwh'),('heating_kwh','heating_output_kwh'),
                    ('heating_shortfall_kwh','heating_shortfall_kwh'),('accepted_solar_kwh','solar_input_kwh'),
                    ('store_loss_kwh','signed_loss_kwh'),('source_heat_kwh','heater_input_kwh'),
                    ('recoverable_to_room_kwh','recoverable_to_room_kwh'),('ambient_heat_gain_kwh','ambient_heat_gain_kwh'),
                    ('dhw_shortfall_kwh','dhw_shortfall_kwh'),('storage_change_kwh','stored_energy_change_kwh')]:
                    sums[key]+=row[field]
                if p.separate_circulation_basis is not None:
                    sums['circulation_kwh']+=row['circulation_output_kwh']
                    sums['dhw_kwh']+=row['circulation_output_kwh']
                sums['collector_kwh']+=col['collector_kwh'];sums['loop_loss_kwh']+=col['loop_loss_kwh']
                sums['pump_runtime_h']+=duration*col['on_fraction']
                sums['pump_kwh']+=s.collector.pump_w*duration*col['on_fraction']/1000
                sums['balance_error_kwh']+=row['balance_residual_kwh']
                for heater in row['heaters']:
                    sid=heater['physical_source_id']
                    if sid in receiver:
                        q=heater['total_source_heat_kwh']
                        required=max(heater['source_mean_fluid_c'] if heater['stored_input_heat_kwh'] else 0.,
                            p.layout.required_dhw_c if heater['simultaneous_dhw_heat_kwh'] else 0.)
                        if q and required>p.source_temperature_supplies[sid].available_c[hour]+1e-8:
                            raise ValueError(f'Hodina {hour+1}: teplota zdroje {sid} nepokrývá skutečný port solárního zásobníku; změna pracovního bodu není doložená.')
                        item=receiver[sid]
                        item['stored_input_heat_kwh']+=heater['stored_input_heat_kwh']
                        item['simultaneous_dhw_heat_kwh']+=heater['simultaneous_dhw_heat_kwh']
                        item['required_supply_c']=max(item['required_supply_c'],required)
                if retain:
                    for heater in row['heaters']:
                        sid=heater['physical_source_id']
                        sources[sid]+=heater['total_source_heat_kwh']
                        direct_dhw[sid]+=heater['simultaneous_dhw_heat_kwh']
                        if sid in heat_pump:
                            q=heater['total_source_heat_kwh']
                            point,cycle=points[sid]
                            required=max(heater['source_mean_fluid_c'] if heater['stored_input_heat_kwh'] else 0.,
                                p.layout.required_dhw_c if heater['simultaneous_dhw_heat_kwh'] else 0.)
                            if q>0 and point.condenser_outlet_c<required-1e-8:
                                raise ValueError('Výstupní teplota TČ nepokrývá port solárního zásobníku.')
                            electricity,_,environment,loss,mode,_=_evaluate_heat_pump_subinterval(point,q,duration,hour,cycle)
                            item=heat_pump[sid]
                            item['carrier_input_kwh']+=electricity
                            item['environment_kwh']+=environment
                            item['generation_loss_kwh']+=loss
                            item['thermal_output_kwh']+=q
                            item['active_runtime_h']+=duration if q>0 and cycle is None else 0.
                            if hour in custom_steps or cycle is not None:
                                item.setdefault('heat_pump_subintervals',[]).append(dict(duration_h=duration,
                                    operating_point=point.model_dump(mode='json'),operation_mode=mode,
                                    **({'step_index':index+1,'service':p.heat_pump_profiles[sid].scheduled_steps[hour+1][index].service}
                                       if schedules is not None and schedules[sid][hour]=='switching' else {}),
                                    thermal_output_kwh=q,carrier_input_kwh=electricity,
                                    environment_kwh=environment,generation_loss_kwh=loss))
            if retain:
                by_source={sid:dict(carrier=conversions[sid].carrier,
                    **tank.convert_source_heat(q,power[sid],conversions[sid]))
                    if sid in conversions else dict(carrier='electricity',carrier_input_kwh=q,
                        active_runtime_h=q/power[sid] if q else 0.,auxiliary_electricity_kwh=0.)
                    for sid,q in sources.items()}
                by_source.update(heat_pump)
                if s.serve_heating:
                    for sid,total in by_source.items():
                        # Eq17 goes directly to DHW without changing stored
                        # stock. The remaining source input retains its
                        # common ownership across the periodic boundary.
                        if sid in heat_pump:
                            total['controlled_service']=schedules[sid][hour]
                            total['direct_dhw_heat_kwh']=direct_dhw[sid]
                            if total['controlled_service']=='switching':
                                steps=total.get('heat_pump_subintervals',())
                                total['inputs_by_service']={use:{field:math.fsum(step[field] for step in steps
                                    if step['service']==use) for field in ('carrier_input_kwh','environment_kwh',
                                        'thermal_output_kwh','generation_loss_kwh')}
                                    for use in ('heating','dhw')}
                            continue
                        q=direct_dhw[sid]
                        direct=tank.convert_source_heat(q,power[sid],conversions[sid])
                        total['direct_dhw_heat_kwh']=q
                        total['direct_dhw']=direct
                        charge={key:total[key]-value for key,value in direct.items()}
                        if controls is None:
                            total['unassigned_storage_charge']=charge
                        else:
                            service=schedules[sid][hour]
                            total['controlled_service']=service
                            total['controlled_storage_charge']=charge
                if parallel is not None:
                    h_charge=parallel.heating_charge_kwh_hourly[hour]
                    w_charge=parallel.dhw_charge_kwh_hourly[hour]
                    actual=math.fsum(sources[sid]-direct_dhw[sid] for sid in sources)
                    if not math.isclose(h_charge+w_charge,actual,abs_tol=1e-9,rel_tol=1e-9):
                        raise ValueError(f'Doložené výstupy paralelního nabíjení nesouhlasí v hodině {hour+1}.')
                    fraction=h_charge/(h_charge+w_charge) if h_charge+w_charge else 0.
                    for sid,item in by_source.items():
                        h_input=item['unassigned_storage_charge']['carrier_input_kwh']*fraction
                        item['carrier_input_by_service_kwh']={'heating':h_input,'dhw':item['carrier_input_kwh']-h_input}
                        runtime=parallel.runtime_by_source.get(sid)
                        h_aux=0.
                        if runtime is not None:
                            h_hours=runtime.heating_h[hour]
                            w_hours=runtime.dhw_h[hour]
                            if (not math.isclose(h_hours+w_hours,item['active_runtime_h'],rel_tol=1e-9,abs_tol=1e-9)
                                    or w_hours+1e-9<item['direct_dhw']['active_runtime_h']):
                                raise ValueError(f'Doby provozu paralelního zdroje {sid} nesouhlasí v hodině {hour+1}.')
                            item['runtime_by_service_h']={'heating':h_hours,'dhw':w_hours}
                            h_aux=min(item['auxiliary_electricity_kwh'],h_hours*conversions[sid].external_active_auxiliary_w/1000)
                        item['auxiliary_by_service_kwh']={'heating':h_aux,'dhw':item['auxiliary_electricity_kwh']-h_aux}
                electricity={sid:r['carrier_input_kwh'] for sid,r in by_source.items()
                             if r['carrier']=='electricity'}
                sums['resistance_input_kwh']=sum(electricity.values()) if p.source_conversions is None else 0.
                rows.append(dict(hour_of_year=hour+1,layer_temperatures_c=t.tolist(),
                    heater_electricity_kwh_by_source=electricity,source_carrier_accounting=by_source,**sums,
                    **(dict(source_receiver_ports=receiver) if receiver else {}),
                    **({'subinterval_durations_h':[portion[0] for portion in custom_steps[hour]]}
                       if hour in custom_steps else {})))
        return t,returned,rows
    cycle = -1
    delta = None
    if p.initialization is None:
        for cycle in range(1000):
            end,ret,_=run(initial,return_initial,False)
            delta=max(float(np.max(abs(end-initial))),abs(ret-return_initial))
            if delta<1e-8:break
            initial=end;return_initial=ret
        else:raise ArithmeticError('Společný solární zásobník nemá periodickou hranici; nelze započíst bezplatnou počáteční zásobu.')
    end,ret,rows=run(initial,return_initial,True)
    solar.penb_solar_auxiliary.apply(s.collector,rows)
    annual={k:math.fsum(row[k] for row in rows) for k in rows[0] if k.endswith('_kwh')}
    return dict(method=METHOD,input=s.model_dump(mode='json'),source_review=tank.SOURCE,
        hourly=rows,annual=annual,periodic_cycles=cycle+1,periodic_temperature_error_k=delta,
        **(dict(storage_state_boundary='method_a_declared_heater_setpoints',
            initial_stored_heat_kwh=float(p.layout.store.capacities()@(initial-s.cold_water_c)),
            final_stored_heat_kwh=float(p.layout.store.capacities()@(end-s.cold_water_c)))
            if p.initialization is not None else {}),
        auxiliary_equation_comparison=solar.auxiliary_equation_comparison(s.collector, rows),
        maximum_hourly_balance_error_kwh=max(abs(row['balance_error_kwh']) for row in rows),
        initial_layer_temperatures_c=initial.tolist(),final_layer_temperatures_c=end.tolist(),
        one_store_and_one_electricity_budget=True,source_input_electricity_before_PV=True,
        solar_delivered_port='Accepted collector heat entering the store; includes actual store loss, not ambient heat or electric backup.',
        recoverable_heat_is_not_automatically_useful=True,main_assessment_integration=not s.serve_heating,
        shared_service_carrier_allocation_resolved=not s.serve_heating,
        **({'shared_store_attribution':dict(
            direct_dhw='EN 15316-5 Eq17 supplementary heat bypassing the stored stock',
            storage_charge_assignment='unassigned' if controls is None else 'declared alternate source control, EN 15316-1 §6.8.2',
            solar_and_collector_auxiliary_assignment='unassigned',
            storage_loss_assignment='unassigned')} if s.serve_heating else {}),
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()+solar.IMPLEMENTATION_SHA256.encode()).hexdigest(),
        method_normative_acceptance=False,can_issue=False)


def require_project_attribution(system,n):
    if not system.serve_heating:
        return
    control=system.method_a_store.alternate_source_control or system.method_a_store.parallel_source_control
    if control is None or control.collector_service_hourly is None or len(control.collector_service_hourly)!=n:
        raise ValueError('Společný zásobník H/TV vyžaduje doložené rozdělení energonositelů mezi služby PENB a úplný kalendář účelu kolektoru.')


def main_ports(ctx,configuration,thermal,services,generator_need,useful_water,dhw_to_generator,*,heated_room_c=None,detailed_water=None):
    """Actual DHW distribution withdrawal -> one tank -> actual source inputs.

    The ordinary DHW aggregate tank is explicitly disabled in this branch.
    Pipe losses remain at their original physical distribution owner and are
    withdrawals here, not a second downstream tank loss or free solar output.
    """
    s=ctx['system'];p=s.method_a_store;n=generator_need.shape[1]
    require_project_attribution(s,n)
    if p.location=='thermal_zone_air':
        zid=p.thermal_zone_id
        if zid not in services['zones']:
            raise ValueError('Umístění zásobníku odkazuje na neexistující skutečnou tepelnou zónu.')
        ambient=[r['zones'][zid]['air_temperature_c'] for r in thermal['hourly']]
    else:ambient=np.full(n,s.store.ambient_c)
    need=dhw_to_generator.sum(axis=0)
    heating_need=generator_need.sum(axis=0) if s.serve_heating else np.zeros(n)
    draw,loop=need,None
    if p.separate_circulation_basis is not None:
        from .penb_stratified_dhw import _water_ports
        from .penb_distribution import series
        network=configuration.dhw_distribution
        if detailed_water is None or network is None:
            raise ValueError('Samostatná solární cirkulace vyžaduje vypočtený podrobný rozvod TV.')
        draw,loop=_water_ports(need,detailed_water)
        operating=[series(pipe.operating_hours,n) for pipe in network.circulation]
        if network.pump is not None:
            operating.append(series(network.pump.operating_hours,n))
        for hour,schedule in p.interval_schedules.items():
            if not 1<=hour<=n:
                raise ValueError('Rozpis solárního zásobníku odkazuje na hodinu mimo výpočet.')
            if loop[hour-1]>0:
                duration=math.fsum(step.duration_fraction for step in schedule.portions if step.circulation_fraction)
                if any(values[hour-1]>duration+1e-10 for values in operating):
                    raise ValueError('Doložený chod cirkulace přesahuje délku úseku solárního zásobníku.')
    result=calculate(s,draw,ctx['irradiance'],ctx['outdoor'],ambient,heating=heating_need,
        heated_room_c=heated_room_c,circulation=loop)
    rows=result['hourly']
    eps=64*np.finfo(float).eps
    def displace(key,loads,total):
        output=np.array([row[key] for row in rows])
        if np.any(output>total+eps*np.maximum(1.,total)):
            raise ArithmeticError('Výstup společného zásobníku překročil skutečný odběr služby.')
        output=np.minimum(output,total)
        shares=np.divide(output,total,out=np.zeros(n),where=total>0)
        return output,loads*shares
    output,displaced=displace('dhw_kwh',dhw_to_generator,need)
    heating,displaced_h=displace('heating_kwh',generator_need,heating_need)
    residual=dhw_to_generator-displaced
    residual_h=generator_need-displaced_h
    # The net circulation port is a loss of the distribution network, never
    # part of the useful hot-water draw at the taps.
    draw_output=output if loop is None else output-np.array([row['circulation_kwh'] for row in rows])
    if np.any(draw_output < -eps*np.maximum(1.,draw)) or np.any(draw_output > draw+eps*np.maximum(1.,draw)):
        raise ArithmeticError('Odběrový výstup zásobníku nepokrývá platnou hranici odběru TV.')
    draw_output=np.clip(draw_output,0.,draw)
    draw_fraction=np.divide(draw_output,draw,out=np.zeros(n),where=draw>0.)
    sources=rows[0]['source_carrier_accounting']
    carriers={item['carrier']:{use:np.zeros(n) for use in ('heating','dhw')} for item in sources.values()}
    if p.heat_pump_profiles:
        carriers['ambient']={use:np.zeros(n) for use in ('heating','dhw')}
    source_aux={use:np.zeros(n) for use in ('heating','dhw')}
    for i,row in enumerate(rows):
        for item in row['source_carrier_accounting'].values():
            if item.get('controlled_service')=='switching':
                for use,values in item['inputs_by_service'].items():
                    carriers[item['carrier']][use][i]+=values['carrier_input_kwh']
                    carriers['ambient'][use][i]+=values['environment_kwh']
            elif p.parallel_source_control is not None:
                for use,value in item['carrier_input_by_service_kwh'].items():
                    carriers[item['carrier']][use][i]+=value
                    source_aux[use][i]+=item['auxiliary_by_service_kwh'][use]
            else:
                use=item['controlled_service'] if s.serve_heating else 'dhw'
                if use!='off':
                    carriers[item['carrier']][use][i]+=item['carrier_input_kwh']
                    source_aux[use][i]+=item['auxiliary_electricity_kwh']
                    if 'environment_kwh' in item:
                        carriers['ambient'][use][i]+=item['environment_kwh']
    electric=carriers.get('electricity',{})
    electricity=electric.get('heating',np.zeros(n))+electric.get('dhw',np.zeros(n))
    solar=np.array([r['accepted_solar_kwh'] for r in rows])
    pumps=np.array([r['pump_kwh']+r['controller_kwh'] for r in rows])
    solar_h=np.array([use=='heating' for use in (p.alternate_source_control or p.parallel_source_control).collector_service_hourly]) if s.serve_heating else np.zeros(n,dtype=bool)
    recover={}
    if p.location=='thermal_zone_air':
        recover[p.thermal_zone_id]=np.array([r['recoverable_to_room_kwh'] for r in result['hourly']])
    result['annual_store_carriers_kwh']={carrier:sum(float(v.sum()) for v in values.values()) for carrier,values in carriers.items()}
    result['annual_store_auxiliary_electricity_kwh']=sum(float(v.sum()) for v in source_aux.values())
    if p.source_conversions is None:
        result['grid_resistance_input_is_allocated_by_PV_only_after_actual_load']=True
    result.update(source_binding=ctx['source'],input_stage='Actual connected service needs before downstream backup efficiency; one MethodA tank replaces aggregate storage.',
        source_input_displacement_before_efficiency=True,
        original_DHW_generator_need_kwh=float(need.sum()),residual_DHW_generator_need_kwh=float(residual.sum()),
        original_useful_DHW_kwh=float(useful_water.sum()),original_H_generator_need_kwh=float(generator_need.sum()),
        residual_H_generator_need_kwh=float(residual_h.sum()),actual_only=True,reference_solar_system_installed=False,
        all_connected_store_source_inputs_belong_to='declared_hourly_service' if s.serve_heating else 'dhw',source_heat_includes_storage_loss=True,
        store_electricity_is_allocated_by_PV_only_after_actual_load=True,
        input_sha256=hashlib.sha256(__import__('json').dumps(dict(system=s.model_dump(mode='json'),
            dhw=need.tolist(),heating=heating_need.tolist(),ambient=list(map(float,ambient)),climate=ctx['source']),
            sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest())
    if s.serve_heating:
        result.update(main_assessment_integration=True,shared_service_carrier_allocation_resolved=True)
        result['shared_store_attribution'].update(
            solar_and_collector_auxiliary_assignment='declared collector controller service by hour',
            storage_charge_assignment=('parallel node outputs, EN 15316-1 §6.8.3 Eq28' if p.parallel_source_control is not None
                                       else 'declared alternate source control, EN 15316-1 §6.8.2'),
            source_auxiliary_assignment='declared active source runtime per service',
            storage_loss_assignment='reported once at the common thermal store, already included in calculated source input')
    return dict(heating=heating,dhw=output,heating_by_zone=displaced_h,useful_dhw_by_zone=useful_water*draw_fraction,
        dhw_by_zone=displaced,residual_heating_by_zone=residual_h,residual_dhw_by_zone=residual,
        pump_heating=pumps*solar_h+source_aux['heating'],pump_dhw=pumps*~solar_h+source_aux['dhw'],
        audit=result,store_carriers=carriers,store_electricity=electricity,
        ledger_solar_heating=solar*solar_h,ledger_solar_dhw=solar*~solar_h,recoverable_by_zone=recover)


def recoverable_case(original,gains,configuration,*,system=None):
    """Same existing M2 recovery operator with the established signed port.

    Source-owned ground packages retain their original composition guard.
    Only negative exchange uses the already implemented signed heat mixture.
    """
    from . import epb_building,penb_internal_gains
    from .penb_assessment_calc import recoverable_case as legacy
    grounded = {z.id for z in original.zones if z.ground_source_packages is not None}
    if grounded:
        from .penb_solar_thermal_main import signed_recovery_zones
        permitted = signed_recovery_zones(system) if system is not None else set()
        if not any(np.any(v) for v in gains.values()) or any(
                np.any(gains[z]) for z in grounded-permitted):
            return legacy(original,gains,configuration)
    elif not any(np.any(np.asarray(v)<0) for v in gains.values()):
        return legacy(original,gains,configuration)
    from .penb_thermal_store_acceptance import signed_gain_fraction
    raw=original.model_dump(mode='json')
    for z in raw['zones']:
        values = gains[z['id']]
        if system is not None:
            from .penb_solar_thermal_main import split_native_recovery
            values = split_native_recovery(z,values,system)
        for n,h in enumerate(z['hours']):
            q=float(values[(n-744)%8760])*1000
            if q<0:
                h['internal_convective_fraction']=signed_gain_fraction(h['internal_gains_w'],
                    h['internal_convective_fraction'],q,z['internal_convective_fraction'])
            elif h['internal_convective_fraction'] is not None:
                h['internal_convective_fraction']=penb_internal_gains.with_recoverable(
                    h['internal_gains_w'],h['internal_convective_fraction'],q)
            h['internal_gains_w']+=q
    return epb_building.Building.model_validate(raw)
