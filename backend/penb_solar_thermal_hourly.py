"""Selected solar-only stratified buffer and downstream H/TV backup ports.

Original implementation from supplied EN15316-4-3 method3 and EN15316-5
Method A. The dimensional repairs and converged iteration are explicit
interpretations, NOT proof that the printed equations have been corrected by
CEN. Never promotes a component balance into full Czech PENB acceptance.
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
from .penb_solar_shared_store import SharedStore
from .penb_solar_service_handoff import ServiceHandoff
from .penb_solar_weather import DistantShading
from . import penb_solar_auxiliary

METHOD = 'EN15316-solar-method3-stratified-A-downstream-backup-v1'
Positive = Annotated[Number, Field(gt=0, le=1e6)]
Nonnegative = Annotated[Number, Field(ge=0, le=1e6)]
Fraction = Annotated[Number, Field(ge=0, le=1)]
TEMPERATURE_TOLERANCE_K = 1e-8
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()+penb_solar_auxiliary.IMPLEMENTATION_SHA256.encode()).hexdigest()
INTERPRETATIONS = [
    '4-3 Eq51 repeats Eq50 area despite the temperature unit. The coupled Eq52–58 solve needs no temperature seed; A.3.3 permits a convergence criterion.',
    '4-3 Eq58: convert interval kWh to mean W with 1000/dt_hours before division by mass flow kg/s and water heat capacity4186J/(kgK).',
    '4-3 Eq59–60: W times hours converts to kWh with /1000. Printed Eq60 puts pump input in the zero-output branch. Explicit auxiliary_accounting selects the printed equations or sourced operating calendars. The retained unselected legacy physical-runtime interpretation is not a verified corrigendum.',
    '5 Eq39: W/K times K times hours is Wh; /1000 gives kWh.',
]


class CollectorLoopLocation(Model):
    code: Literal['OUT', 'HS', 'NHS']
    source_basis: Basis
    heated_zone_id: str | None = Field(default=None, min_length=1)
    unheated_zone_id: str | None = Field(default=None, min_length=1, exclude_if=lambda v: v is None)

    @model_validator(mode='after')
    def check_zone(self):
        if (self.code != 'OUT') != (self.heated_zone_id is not None):
            raise ValueError('HS a NHS vyžadují doloženou vytápěnou zónu pro teplotu podle rovnice 49.')
        if self.unheated_zone_id is not None and (
                self.code != 'NHS' or self.unheated_zone_id == self.heated_zone_id):
            raise ValueError('Příjemce ztrát NHS musí být samostatná nevytápěná zóna.')
        return self


class Collector(Model):
    source_basis: Basis
    area_m2: Positive
    peak_efficiency: Fraction
    incidence_modifier: Fraction
    linear_loss_w_m2k: Nonnegative
    quadratic_loss_w_m2k2: Nonnegative
    loop_loss_w_k: Nonnegative
    loop_location: CollectorLoopLocation | None = Field(default=None, exclude_if=lambda v: v is None)
    mass_flow_kg_s: Positive
    pump_w: Nonnegative
    controller_w: Nonnegative
    auxiliary_accounting: penb_solar_auxiliary.Accounting | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Tištěné rovnice59/60 nebo doložený kalendář čerpadla a regulace. Bez volby zůstává starší interpretovaný fyzický provoz, nikoli potvrzená oprava normy.')
    azimuth_deg: Annotated[Number, Field(ge=0, lt=360)]
    tilt_deg: Annotated[Number, Field(ge=0, le=180)]
    distant_shading_selection_basis: Basis | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Výslovná projektová volba metody1 z tabulkyA.7 ČSN EN ISO52010-1, se segmentací podle zvolené tabulkyB.8 (nejvýše15sektorů). Není potvrzením české národní volby ani stíněním oken podle přílohyC.5 vyhlášky.')
    distant_shading: DistantShading | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description='Volitelný obzor vzdálených překážek změřený pro toto kolektorové pole. '
        'Doložte výšku spodní hrany a svislý rozsah pole, výšky a vodorovné vzdálenosti překážek '
        've vzestupných azimutových sektorech od severu po směru hodinových ručiček až do 360° '
        'a odkaz na zdroj. Výšky uvádějte vůči společné nule. '
        'Nepřebírejte stínění oken ani souhrnný redukční činitel budovy.')

    @model_validator(mode='after')
    def project_shading_choice(self):
        if self.distant_shading_selection_basis is not None:
            if self.distant_shading is None or len(self.distant_shading.skyline)>15:
                raise ValueError('Projektová volba A.7/B.8 vyžaduje vlastní obzor kolektoru s nejvýše15sektory.')
        return self


class Store(Model):
    source_basis: Basis
    volume_l: Positive
    layer_volume_fractions: list[Positive] = Field(min_length=2, max_length=10)
    layer_loss_w_k: list[Nonnegative] = Field(min_length=2, max_length=10)
    ambient_c: Annotated[Number, Field(ge=0, le=60)]
    maximum_c: Annotated[Number, Field(gt=0, le=110)]
    solar_heat_exchanger_w_k: Positive

    @model_validator(mode='after')
    def layers(self):
        if len(self.layer_volume_fractions) != len(self.layer_loss_w_k):
            raise ValueError('Každá vrstva zásobníku musí mít svůj podíl objemu a ztrátový součinitel.')
        if not math.isclose(sum(self.layer_volume_fractions), 1., abs_tol=1e-12, rel_tol=0):
            raise ValueError('Objemové podíly vrstev musí dát právě jeden celý zásobník.')
        return self


class Reporting(Model):
    """Documentary product facts; no inferred module count or area conversion.

    The chosen heat boundary is explicit because method3 outputs heat to
    storage, not the solar share of a mixed backup-heated tap withdrawal.
    """
    source_basis: Basis
    collector_type: str = Field(min_length=1, max_length=180)
    collector_count: Annotated[int, Field(strict=True, gt=0, le=100000)]
    total_aperture_area_m2: Positive
    coefficient_reference_area: Literal['aperture', 'gross']
    gain_boundary: Literal['method3_store_inlet', 'solar_only_store_outlet']
    gain_boundary_basis: Basis


class ProjectServiceConnections(Model):
    source_basis: Basis
    heating: list[str] = Field(default_factory=list,max_length=100)
    dhw: list[str] = Field(default_factory=list,max_length=100)
    dhw_tank_is_fitout_storage: bool = Field(default=False,strict=True,exclude_if=lambda value:not value,
        description='Fyzický zásobník solární soustavy je stejný zásobník jako v doloženém návrhu budoucí TV.')

    @model_validator(mode='after')
    def unique(self):
        if any(len(ids)!=len(set(ids)) or any(not zid.strip() for zid in ids) for ids in (self.heating,self.dhw)):
            raise ValueError('Solární přípojky vyžadují jedinečné zóny pro každou službu.')
        if self.dhw_tank_is_fitout_storage and not self.dhw:
            raise ValueError('Vlastnictví solárního zásobníku TV vyžaduje odběr TV.')
        return self


class System(Model):
    method: Literal['EN15316-solar-method3-stratified-A-downstream-backup-v1']
    source_basis: Basis
    interpretation_basis: Basis
    layout: Literal['solar_only_buffer_external_backup_DHW_first_H_bottom','integrated_solar_resistance_DHW_MethodA',
                    'integrated_solar_declared_sources_DHW_MethodA',
                    'integrated_solar_declared_sources_H_DHW_MethodA']
    collector: Collector
    store: Store
    serve_heating: bool
    serve_dhw: bool
    heating_minimum_c: Annotated[Number, Field(ge=0, le=100)]
    cold_water_c: Annotated[Number, Field(ge=0, le=40)]
    hot_water_c: Annotated[Number, Field(gt=0, le=95)]
    substeps_per_hour: Literal[1, 2, 4, 6, 12] = 6
    method_a_store: SharedStore | None = Field(default=None,exclude_if=lambda value:value is None)
    reporting: Reporting | None = Field(default=None,exclude_if=lambda value:value is None)
    project_connections: ProjectServiceConnections | None = Field(default=None,exclude_if=lambda value:value is None)
    service_handoff: ServiceHandoff | None = Field(default=None,exclude_if=lambda value:value is None)
    dhw_preheat_before_backup_basis: Basis | None = Field(default=None, exclude_if=lambda v: v is None,
        description='Doložené sériové zapojení před externím dohřevem s obtokem při teplotě vody nejvýše jako na vstupu.')

    cold_start_boundary_basis: Basis | None = Field(default=None, exclude_if=lambda v: v is None,
        description='ČSN EN 15316-5:2026 §6.4.3.2, samostatný solární zásobník bez vestavěného dohřevu.')

    @model_validator(mode='after')
    def temperatures(self):
        from .penb_solar_service_handoff import validate_store
        validate_store(self)
        if not (self.serve_heating or self.serve_dhw):
            raise ValueError('Solární systém musí obsluhovat H nebo TV.')
        if self.project_connections is not None and any(
                getattr(self,'serve_'+use)!=bool(getattr(self.project_connections,use)) for use in ('heating','dhw')):
            raise ValueError('Solární přípojky musí pokrýt právě vybrané služby vytápění a TV.')
        if not self.cold_water_c < self.hot_water_c <= self.store.maximum_c:
            raise ValueError('Teplota TV musí být nad studenou vodou a nejvýše limitem zásobníku.')
        if not self.cold_water_c <= self.heating_minimum_c <= self.store.maximum_c:
            raise ValueError('Spodní teplota vytápění musí být uvnitř rozsahu zásobníku.')
        if self.method_a_store is None and self.store.ambient_c > self.cold_water_c:
            raise ValueError('Tato vymezená solární cesta vyžaduje nevytápěné umístění s teplotou nejvýše teplotou studené vody; okolní teplo se nesmí vydávat za solární.')
        if self.method_a_store is not None:
            if self.cold_start_boundary_basis is not None:
                raise ValueError('Studený start všech vrstev je určen pro solární zásobník bez vestavěného dohřevu.')
            from .penb_solar_shared_store import validate_system
            validate_system(self)
            expected_layout=('integrated_solar_resistance_DHW_MethodA' if self.method_a_store.source_conversions is None
                             else 'integrated_solar_declared_sources_DHW_MethodA')
            if self.serve_heating:
                expected_layout='integrated_solar_declared_sources_H_DHW_MethodA'
            if self.layout!=expected_layout:
                raise ValueError('Společný zásobník vyžaduje výslovně vybrané integrované zapojení MethodA.')
        elif self.layout!='solar_only_buffer_external_backup_DHW_first_H_bottom':
            raise ValueError('Integrované zapojení vyžaduje vlastní skutečný method_a_store.')
        if self.dhw_preheat_before_backup_basis is not None and (not self.serve_dhw or self.method_a_store is not None):
            raise ValueError('Předehřev TV před externím dohřevem vyžaduje samostatný solární zásobník s odběrem TV.')
        if self.reporting is not None:
            r=self.reporting
            if r.coefficient_reference_area=='aperture' and not math.isclose(
                    r.total_aperture_area_m2,self.collector.area_m2,rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('Účinnostní parametry vztažené k apertuře vyžadují stejnou celkovou plochu apertury ve výpočtu a vykazování.')
            if r.coefficient_reference_area=='gross' and r.total_aperture_area_m2>self.collector.area_m2:
                raise ValueError('Plocha apertury nesmí být větší než hrubá referenční plocha kolektorového pole.')
            if self.method_a_store is not None and r.gain_boundary=='solar_only_store_outlet':
                raise ValueError('Výstup smíšeného zásobníku není výhradně solární; bez samostatné atribuce původu nelze takovou hranici vykázat.')
        return self


def mix_inversions(temperatures, capacities, *, on_pool=None):
    """Finite adjacent-pool enthalpy-conserving stable stratification."""
    if np.all(np.diff(temperatures)>=0):
        return np.array(temperatures,dtype=float,copy=True)
    pools = []
    for i, (t, c) in enumerate(zip(temperatures, capacities)):
        pools.append([i, i+1, c, c*t])
        while len(pools)>1 and pools[-2][3]/pools[-2][2] > pools[-1][3]/pools[-1][2]:
            b=pools.pop(); a=pools.pop()
            pools.append([a[0], b[1], a[2]+b[2], a[3]+b[3]])
    result=np.empty(len(temperatures))
    for first,last,c,e in pools:
        result[first:last]=e/c
        if on_pool is not None and last-first>1:
            on_pool(first,last)

    return result


def withdraw_dhw(t, volumes, cold, minimum, need, *, preheat=False):
    """Eq9–22: full-temperature draw, thermostatic mixing and piston refill."""
    original=np.array(t, dtype=float); remaining=float(need); extracted=0.; draw_volume=0.
    for i in range(len(t)-1,-1,-1):
        if preheat:
            if t[i] <= cold:
                break  # Remaining draw bypasses the tank at cold inlet temperature.
            useful_per_litre = .00116 * (t[i]-cold)
            demand_per_litre = max(useful_per_litre, .00116*(minimum-cold))
            litres = min(volumes[i], remaining/demand_per_litre)
            draw_volume += litres
            remaining = max(0., remaining - litres*demand_per_litre)
            extracted += litres*useful_per_litre
        else:
            available=max(0., volumes[i]*.00116*(t[i]-cold)) if t[i]>=minimum else 0.
            q=min(remaining,available)
            if q: draw_volume+=q/(.00116*(t[i]-cold)); remaining-=q; extracted+=q
    # Shift each old water segment up by the drawn volume. The vacant
    # bottom segment is filled with cold water; no layer-index approximation.
    edges=np.r_[0.,np.cumsum(volumes)]; result=np.full(len(t),cold)
    for i in range(len(t)):
        energy=cold*max(0., min(edges[i+1],draw_volume)-edges[i])
        for j in range(len(t)):
            overlap=max(0.,min(edges[i+1],edges[j+1]+draw_volume)-max(edges[i],edges[j]+draw_volume))
            energy+=overlap*original[j]
        result[i]=energy/volumes[i]
    return result,extracted,draw_volume


def _charge(t, capacity, q):
    result=np.array(t,copy=True); result[0]+=q/capacity[0]
    return mix_inversions(result,capacity)


def loop_ambient(collector, outdoor, heated_room_c):
    location = collector.loop_location
    if location is None or location.code == 'OUT':
        if heated_room_c is not None:
            raise ValueError('Venkovní kolektorový okruh nepoužívá teplotu vytápěné zóny.')
        return outdoor
    if heated_room_c is None:
        raise ValueError('Vnitřní kolektorový okruh vyžaduje hodinové teploty vytápěné zóny.')
    room = np.asarray(heated_room_c, dtype=float)
    if room.shape != outdoor.shape or not np.isfinite(room).all():
        raise ValueError('Teplota vytápěné zóny musí pokrývat stejnou časovou osu jako venkovní teplota.')
    return room if location.code == 'HS' else (room + outdoor) / 2


def collector_step(system, t, capacity, irradiance, outdoor, previous_return, dt, *, loop_ambient_c=None):
    c=system.collector; s=system.store
    headroom=max(0., float(np.sum(capacity*(s.maximum_c-t))))
    if irradiance == 0:
        return t,0.,0.,0.,float(t[0]),0.
    # Eq52 and Eq56 allow signed temperature differences. With positive
    # irradiance, cold fluid in warm air can exceed the optical term alone.
    # Bound that contribution before bracketing Eq57, as in the Method A path.
    loop_air = outdoor if loop_ambient_c is None else loop_ambient_c
    ambient_gain_bound = (c.area_m2*c.linear_loss_w_m2k*max(0.,outdoor)
                          + c.loop_loss_w_k*max(0.,loop_air))
    optical_power = c.area_m2*c.peak_efficiency*c.incidence_modifier*irradiance
    upper=min(headroom,(optical_power+ambient_gain_bound)*dt/1000)
    if upper<=0: return t,0.,0.,0.,float(t[0]),0.
    def operands(q):
        charged=_charge(t,capacity,q)
        mean_store=charged[0]+1000*q/(s.solar_heat_exchanger_w_k*dt)
        returned=max(charged[0],mean_store-q/(3.6*c.mass_flow_kg_s*1.16*dt))
        mean=(previous_return+returned)/2+1000*q/(2*c.mass_flow_kg_s*4186*dt)
        # Same watts-to-kWh equation; no division by I and no negative
        # efficiency clipping hidden in a reported collector efficiency.
        raw=c.area_m2*(c.peak_efficiency*c.incidence_modifier*irradiance
            -c.linear_loss_w_m2k*(mean-outdoor)-c.quadratic_loss_w_m2k2*(mean-outdoor)**2)*dt/1000
        loop=c.loop_loss_w_k*(mean-loop_air)*dt/1000
        return charged,returned,raw,loop
    if operands(0.)[2]-operands(0.)[3]<=0:
        return t,0.,0.,0.,float(t[0]),0.
    lo=0.; hi=upper
    for _ in range(45):
        q=(lo+hi)/2; _,_,raw,loss=operands(q)
        if raw-loss>q: lo=q
        else: hi=q
    q=(lo+hi)/2
    threshold = 3*c.pump_w*dt/1000
    charged,returned,raw,loss=operands(q)
    if q < threshold:
        if threshold <= upper:
            # Check equality before rejecting an approximation from bisection.
            charged,returned,raw,loss=operands(threshold)
            if raw-loss < threshold:
                return t,0.,0.,0.,float(t[0]),0.
            q = threshold
        elif upper != headroom or raw-loss < threshold:
            return t,0.,0.,0.,float(t[0]),0.
        # At the store cutout the accepted heat can be below the threshold.
        # Eq. 57 applies to available loop heat at the operating point.
    # If the temperature cutout limits acceptance, the collector may operate
    # for a fraction of this step. Rejected potential is disclosed, not heat
    # silently injected into or dumped out of the tank.
    available=raw-loss; fraction=min(1.,q/available) if available>0 else 0.
    raw*=fraction; loss*=fraction
    return charged,q,raw,loss,float(returned),fraction


def auxiliary_equation_comparison(collector, rows):
    """Compare printed Eq59–60 on the realized loop output, in kWh."""
    penb_solar_auxiliary.validate(collector,rows)
    zero_output_durations = []
    durations = []
    for index, row in enumerate(rows, 1):
        duration = row.get('duration_h', 1.)
        if not 0. < duration <= 1. or not 0. <= row['pump_runtime_h'] <= duration + 1e-12:
            raise ArithmeticError(f'Neplatný krok nebo doba chodu solárního čerpadla v intervalu {index}.')
        durations.append(duration)
        loop_output = row['collector_kwh'] - row['loop_loss_kwh']
        stored_input = row['accepted_solar_kwh']
        # Both supported circuits throttle transfer at the store boundary.
        # Eq60 tests the loop outlet; do not infer its zero from stored heat.
        if ((loop_output == 0.) != (stored_input == 0.)
                or not math.isclose(loop_output, stored_input, rel_tol=1e-8, abs_tol=1e-7)):
            raise ArithmeticError(f'Výstup kolektorového okruhu neodpovídá vstupu zásobníku v hodině {index}.')
        if loop_output == 0.:
            zero_output_durations.append(duration)
    zero_output_hours = math.fsum(zero_output_durations)
    if zero_output_hours.is_integer():
        zero_output_hours = int(zero_output_hours)
    controller_kwh = math.fsum(row.get('controller_kwh',collector.controller_w*duration/1000)
                              for row,duration in zip(rows,durations,strict=True))
    printed_pump_kwh = zero_output_hours * collector.pump_w / 1000
    runtime_h = math.fsum(row['pump_runtime_h'] for row in rows)
    applied_pump_kwh = math.fsum(row['pump_kwh'] for row in rows)
    if any(not math.isclose(
            row.get('auxiliary_input',{}).get('physical_pump_kwh',row['pump_kwh']), collector.pump_w * row['pump_runtime_h'] / 1000,
            rel_tol=1e-12, abs_tol=1e-12) for row in rows):
        raise ArithmeticError('Hodinová elektřina solárního čerpadla neodpovídá příkonu a době chodu.')
    return dict(
        applied_basis=collector.auxiliary_accounting.method if collector.auxiliary_accounting is not None else 'pump_runtime_plus_continuous_controller',
        printed_basis='full_interval_pump_only_when_loop_output_is_zero',
        zero_output_hours=zero_output_hours,
        applied_pump_runtime_h=runtime_h,
        applied_pump_kwh=applied_pump_kwh,
        printed_pump_kwh=printed_pump_kwh,
        controller_kwh=controller_kwh,
        applied_auxiliary_kwh=controller_kwh+applied_pump_kwh,
        printed_auxiliary_kwh=math.fsum(durations)*collector.controller_w/1000+printed_pump_kwh,
        printed_minus_applied_kwh=math.fsum(durations)*collector.controller_w/1000+printed_pump_kwh-controller_kwh-applied_pump_kwh,
        printed_comparison_used_for_delivered_energy=collector.auxiliary_accounting is not None and collector.auxiliary_accounting.method=='printed_EN15316-4-3_Eq59_60',
    )


def calculate(system, heating_kwh, dhw_kwh, irradiance_w_m2, outdoor_c, *, heated_room_c=None):
    s=System.model_validate(system); arrays=[np.asarray(v,dtype=float) for v in
        (heating_kwh,dhw_kwh,irradiance_w_m2,outdoor_c)]
    n=len(arrays[0])
    if not n or any(a.shape!=(n,) or not np.isfinite(a).all() for a in arrays):
        raise ValueError('Solární porty musí mít shodnou konečnou časovou osu.')
    h,w,ir,ta=arrays
    if s.method_a_store is not None:
        from .penb_solar_shared_store import calculate as shared_calculate
        return shared_calculate(s,w,ir,ta,np.full(n,s.store.ambient_c),heating=h,heated_room_c=heated_room_c)
    loop_air = loop_ambient(s.collector, ta, heated_room_c)
    if any(np.any(a<0) for a in (h,w,ir)) or np.any(ir>1500):
        raise ValueError('Potřeby a ozáření musí být nezáporné a uvnitř doloženého rozsahu.')
    if (not s.serve_heating and np.any(h)) or (not s.serve_dhw and np.any(w)):
        raise ValueError('Neobsluhovaná služba nesmí být předána jako odběr zásobníku.')
    volumes=np.array(s.store.layer_volume_fractions)*s.store.volume_l
    capacity=volumes*.00116; loss_h=np.array(s.store.layer_loss_w_k)
    dt=1/s.substeps_per_hour
    if np.any(loss_h*dt/1000>=capacity):
        raise ValueError('Časový krok ztrát je příliš velký pro kapacitu vrstvy; zkraťte jej.')
    initial=np.full(len(volumes),s.cold_water_c); previous=float(initial[0])
    preheat = s.dhw_preheat_before_backup_basis is not None
    cold_start = s.cold_start_boundary_basis is not None
    past_states = []
    for cycle in range(100):
        past_states.append(np.r_[initial, previous])
        t=initial.copy(); returned=previous; rows=[]
        for hour in range(n):
            row=dict(hour_of_year=hour+1,heating_kwh=0.,dhw_kwh=0.,collector_kwh=0.,loop_loss_kwh=0.,
                accepted_solar_kwh=0.,store_loss_kwh=0.,pump_kwh=0.,pump_runtime_h=0.,controller_kwh=s.collector.controller_w/1000,
                balance_error_kwh=0.)
            before=float(np.dot(capacity,t-s.cold_water_c))
            for _ in range(s.substeps_per_hour):
                if s.serve_dhw:
                    t,q,draw=withdraw_dhw(t,volumes,s.cold_water_c,s.hot_water_c,w[hour]*dt,preheat=preheat)
                    if not preheat and draw>=s.store.volume_l-1e-9 and w[hour]*dt>q+1e-9:
                        raise ValueError('Odběr překročil časové rozlišení zásobníku; zkraťte krok.')
                    row['dhw_kwh']+=q
                q=min(h[hour]*dt,max(0.,capacity[0]*(t[0]-s.heating_minimum_c))) if s.serve_heating else 0.
                t[0]-=q/capacity[0];row['heating_kwh']+=q
                t,q,raw,loop,returned,on_fraction=collector_step(s,t,capacity,ir[hour],ta[hour],returned,dt,loop_ambient_c=loop_air[hour])
                row['accepted_solar_kwh']+=q;row['collector_kwh']+=raw;row['loop_loss_kwh']+=loop
                row['pump_runtime_h']+=dt*on_fraction
                row['pump_kwh']+=s.collector.pump_w*dt*on_fraction/1000
                loss=loss_h*(t-s.store.ambient_c)*dt/1000
                t-=loss/capacity; t=mix_inversions(t,capacity)
                row['store_loss_kwh']+=float(loss.sum())
            after=float(np.dot(capacity,t-s.cold_water_c))
            row.update(layer_temperatures_c=t.tolist(),stored_energy_kwh=after,
                storage_change_kwh=after-before,
                balance_error_kwh=row['accepted_solar_kwh']-row['dhw_kwh']-row['heating_kwh']-row['store_loss_kwh']-(after-before))
            if abs(row['balance_error_kwh'])>1e-8: raise ArithmeticError('Neuzavřená hodinová bilance solárního zásobníku.')
            rows.append(row)
        delta=max(float(np.max(abs(t-initial))),abs(returned-previous))
        if cold_start or delta<TEMPERATURE_TOLERANCE_K: break
        final_state = np.r_[t, returned]
        for earlier, state in enumerate(reversed(past_states[:-1]), start=2):
            if np.max(np.abs(final_state-state)) < TEMPERATURE_TOLERANCE_K:
                raise ArithmeticError(f'Solární zásobník opakuje cyklus délky {earlier} výpočtových období. '
                    'Zkontrolujte doložený režim odběru a oddělení externího dohřevu.')
        initial=t.copy();previous=returned
    else: raise ArithmeticError('Solární zásobník nedosáhl periodického ročního stavu; počáteční teplo nelze započítat jako zisk.')
    penb_solar_auxiliary.apply(s.collector,rows)
    keys=[k for k in rows[0] if k.endswith('_kwh') and k not in ('stored_energy_kwh','balance_error_kwh')]
    annual={k:math.fsum(row[k] for row in rows) for k in keys}
    return dict(method=METHOD,input=s.model_dump(mode='json'),implementation_sha256=IMPLEMENTATION_SHA256,
        hourly=rows,annual=annual,periodic_cycles=0 if cold_start else cycle+1,
        periodic_temperature_error_k=None if cold_start else delta,
        storage_state_boundary='cold_start_no_integrated_heater' if cold_start else 'periodic',
        auxiliary_equation_comparison=auxiliary_equation_comparison(s.collector, rows),
        maximum_hourly_balance_error_kwh=max(abs(row['balance_error_kwh']) for row in rows),
        initial_layer_temperatures_c=initial.tolist(),final_layer_temperatures_c=t.tolist(),
        source_clauses=['EN15316-4-3 method3 Eq49–61','EN15316-5 Method A Eq9–45 and inversion mixing'],
        interpretations=INTERPRETATIONS,method_normative_acceptance=False,can_issue=False,
        dhw_draw_boundary='preheat_before_external_backup' if preheat else 'full_temperature_tapping',
        supported_scope='Solar-only stratified buffer, DHW-first full-temperature tapping and bottom heating takeoff; separate downstream backup; unheated ambient not above cold inlet.',
        excluded_scope=['internal backup','circulation','warm indoor placement','glycol-specific fluid model','simultaneous electric immersion'])


def contract():
    return dict(method=METHOD,schema=System.model_json_schema(),hourly=True,
        main_assessment_integration=True,interpretations=INTERPRETATIONS,
        current_method_acceptance=False,can_issue=False)
