"""Selected current EN15316-5 MethodB homogeneous DHW store.

Equations51/52 (partial-temperature preheater),60–62 (one available heater),
65/66 (signed exchange),67 (separate recoverable port). No circulation,
space-heating output, heat exchanger or simultaneous backup during draw.
The W/K -> kW/K conversion in Eq65 is explicit dimensional normalization,
not a claim that a publisher has issued a corrigendum.
"""
import hashlib,math,sys
from pathlib import Path
from fractions import Fraction
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='CSN-EN15316-5:2026-MethodB-homogeneous-DHW-partial-draw-v1'
SOURCE=dict(standard='ČSN EN15316-5:2026 / EN15316-5:2025',catalogue='522970',
    source_sha256='fc46bed0349f9338750c29c7276c9aa932232c2d902bef42a9b04cb3acaf1643',
    source_review_sha256='68ab38d40df553cd43730159f7f5ef19d87556c16e3bcd317893901f80dfba30',
    clauses=['6.2','6.4.4 Eq51/52,60–62,65/66','6.4.6 Eq67','Table6/10','B.2/B.10'],
    loss_unit_conversion='W/K * K * h /1000 = kWh; explicit dimensional normalization, not official erratum',
    method_selection='Declared homogeneous electrical immersion DHW preheater; not solar-thermal collector storage or stratified MethodA',
    whole_method_or_PENB_accepted=False)
Positive=Annotated[Number,Field(gt=0)]
Nonnegative=Annotated[Number,Field(ge=0)]
Temperature=Annotated[Number,Field(ge=0,le=110)]
AmbientTemperature=Annotated[Number,Field(ge=-40,le=100)]
Series=Annotated[list[Nonnegative],Field(min_length=1,max_length=8760)]


class Store(Model):
    source_basis:Basis
    volume_basis:Basis
    thermal_properties_basis:Basis
    loss_basis:Basis
    connection_basis:Basis
    method_selection_basis:Basis
    volume_l:Positive
    density_kg_m3:Positive
    specific_heat_wh_kg_k:Literal[1.16]
    heat_loss_w_k:Nonnegative
    connection_factor:Annotated[Number,Field(ge=1,le=5)]
    additional_connection_loss_w_k:Nonnegative
    connection_method:Literal['declared_aggregate','detailed_no_draw_no_circulation']
    recoverable_fraction:Annotated[Number,Field(ge=0,le=1)]
    recoverable_basis:Basis

    @model_validator(mode='after')
    def no_double_connection(self):
        if self.connection_method=='declared_aggregate' and self.additional_connection_loss_w_k:
            raise ValueError('Paušální přirážka přípojek nesmí podruhé přičíst podrobné H_add.')
        if self.connection_method=='detailed_no_draw_no_circulation' and self.connection_factor!=1:
            raise ValueError('Podrobná metoda přípojek vyžaduje f_conn=1.')
        return self

    def capacity_kwh_k(self):return self.density_kg_m3*self.specific_heat_wh_kg_k*self.volume_l/1e6


class Heater(Model):
    source_basis:Basis
    control_basis:Basis
    thermal_power_kw:Nonnegative
    on_c:Temperature
    off_c:Temperature

    @model_validator(mode='after')
    def ordered(self):
        if self.on_c>self.off_c:raise ValueError('Zapínací teplota nesmí překročit vypínací.')
        return self


class Request(Model):
    method:Literal['CSN-EN15316-5:2026-MethodB-homogeneous-DHW-partial-draw-v1']
    source_basis:Basis
    availability_basis:Basis
    boundary_basis:Basis
    store:Store
    heater:Heater
    time_step_hours:Annotated[Number,Field(gt=0,le=1)]
    cold_c:Temperature
    required_outlet_c:Temperature
    required_dhw_heat_kwh:Series
    available_heater_heat_kwh:Series
    ambient_c:Annotated[list[AmbientTemperature],Field(min_length=1,max_length=8760)]
    state_boundary:Literal['prescribed_initial_temperature','periodic_temperature']
    initial_temperature_c:Temperature|None=None

    @model_validator(mode='after')
    def declared_scope(self):
        n=len(self.required_dhw_heat_kwh)
        if len(self.available_heater_heat_kwh)!=n or len(self.ambient_c)!=n:
            raise ValueError('Zásobník vyžaduje shodné časové osy odběru, dostupného tepla a okolí.')
        if self.required_outlet_c<=self.cold_c or self.heater.on_c<self.cold_c:
            raise ValueError('Výstup TV musí být nad studenou vodou a řízení nesmí cílit pod ni.')
        C=self.store.capacity_kwh_k()
        if not math.isfinite(C) or C<=0:raise ValueError('Neplatná tepelná kapacita zásobníku.')
        # Compare the source decimal operands before binary64 multiplication:
        # e.g. 100L*1.16Wh/kgK*40K is exactly4.64kWh, not4.640000000000001.
        F=lambda value:Fraction(str(value))
        exact_C=F(self.store.density_kg_m3)*F(self.store.specific_heat_wh_kg_k)*F(self.store.volume_l)/1000000
        full_draw=exact_C*(F(self.required_outlet_c)-F(self.cold_c))
        if any(F(q)>=full_draw for q in self.required_dhw_heat_kwh):
            raise ValueError('Odběr v kroku dosahuje objemu zásobníku; podle6.2 dodejte kratší časový krok, nikoli ořezání odběru.')
        H=self.store.connection_factor*self.store.heat_loss_w_k+self.store.additional_connection_loss_w_k
        if H*self.time_step_hours/1000>C:
            raise ValueError('Časový krok vede k přestřelení teploty explicitní rovnicí65; zkraťte krok.')
        if (self.state_boundary=='prescribed_initial_temperature')!=(self.initial_temperature_c is not None):
            raise ValueError('Diagnostická počáteční teplota a periodické řešení se nesmějí zaměnit.')
        return self


def _step(c,previous,n):
    C=c.store.capacity_kwh_k();q=c.required_dhw_heat_kwh[n]
    # Eq51 is signed below cold inlet. Do not manufacture useful preheat by
    # clipping negative exchange or admit a draw >= tank volume.
    output=q if previous>=c.required_outlet_c else q*(previous-c.cold_c)/(c.required_outlet_c-c.cold_c)
    after_draw=previous-output/C
    need=C*(c.heater.off_c-after_draw) if after_draw<=c.heater.on_c else 0.
    heat=min(need,c.heater.thermal_power_kw*c.time_step_hours,c.available_heater_heat_kwh[n])
    charged=after_draw+heat/C
    extra=(c.store.additional_connection_loss_w_k if q==0. else 0.)
    H=c.store.connection_factor*c.store.heat_loss_w_k+extra
    loss=H*(charged-c.ambient_c[n])*c.time_step_hours/1000
    final=charged-loss/C
    delta=C*(final-previous)
    residual=heat-output-loss-delta
    tolerance=512*sys.float_info.epsilon*max(1.,abs(heat)+abs(output)+abs(loss)+abs(delta),abs(C*previous))
    if not all(math.isfinite(x) for x in [output,heat,loss,final,delta,residual]) or abs(residual)>tolerance:
        raise ArithmeticError('Normová bilance zásobníku není uzavřená.')
    return dict(interval=n+1,temperature_start_c=previous,temperature_after_draw_c=after_draw,
        temperature_after_charge_c=charged,temperature_end_c=final,required_dhw_heat_kwh=q,
        dhw_output_kwh=output,remaining_downstream_dhw_heat_kwh=q-output,
        heater_requested_heat_kwh=need,heater_input_heat_kwh=heat,
        unused_available_heat_kwh=c.available_heater_heat_kwh[n]-heat,
        signed_loss_kwh=loss,ambient_heat_gain_kwh=max(0.,-loss),
        outward_loss_kwh=max(0.,loss),recoverable_to_room_kwh=loss*c.store.recoverable_fraction,
        stored_energy_change_kwh=delta,balance_residual_kwh=residual,
        effective_loss_coefficient_w_k=H)


def _end(c,start):
    t=start
    for n in range(len(c.required_dhw_heat_kwh)):t=_step(c,t,n)['temperature_end_c']
    return t


def calculate(request:Request):
    c=Request.model_validate(request.model_dump(mode='python') if isinstance(request,Request) else request)
    if c.state_boundary=='prescribed_initial_temperature':
        initial=c.initial_temperature_c;calls=0
    else:
        low=max(0.,min(c.cold_c,*c.ambient_c));high=max(c.heater.off_c,*c.ambient_c,c.required_outlet_c)
        initial=low;calls=1
        if _end(c,low)!=low:
            for _ in range(90):
                middle=(low+high)/2;end=_end(c,middle);calls+=1
                if end>middle:low=middle
                else:high=middle
                if high-low<=64*sys.float_info.epsilon*max(1.,abs(low),abs(high)):break
            initial=high
        calls+=1
        if abs(_end(c,initial)-initial)>1024*sys.float_info.epsilon*max(1.,abs(initial)):
            raise ArithmeticError('Zvolená periodická teplotní hranice se neuzavřela; nelze doplnit bezplatnou počáteční zásobu.')
    rows=[];t=initial
    for n in range(len(c.required_dhw_heat_kwh)):
        row=_step(c,t,n)
        if min(row[k] for k in ['temperature_start_c','temperature_after_draw_c','temperature_after_charge_c','temperature_end_c'])<0 or row['temperature_end_c']>110:
            raise ValueError('Zvolená vodní metoda nepokrývá fázovou změnu ani teplotu mimo0–110°C.')
        rows.append(row);t=row['temperature_end_c']
    totals={k:math.fsum(r[k] for r in rows) for k in rows[0] if k.endswith('_kwh')}
    return dict(method=METHOD,input=c.model_dump(mode='json'),source_review=SOURCE,
        intervals=len(rows),time_step_hours=c.time_step_hours,hourly=rows,totals=totals,
        capacity_kwh_per_k=c.store.capacity_kwh_k(),initial_temperature_c=initial,final_temperature_c=t,
        state_solver=dict(boundary=c.state_boundary,map_evaluations=calls,
            temperature_residual_c=t-initial,cyclic_boundary_is_declared_not_prescribed_CSN=True),
        maximum_balance_residual_kwh=max(abs(r['balance_residual_kwh']) for r in rows),
        electricity_input_or_PV_origin_inferred=False,ambient_gain_is_not_PV=True,
        recoverable_heat_is_not_automatically_useful=True,auxiliary_counted_here=False,
        dimensional_normalization_is_not_official_erratum=True,
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),source_review=SOURCE,
        supported='Homogeneous single-volume partial-temperature DHW preheater with one available heater; no simultaneous backup during draw, no SH/circulation/exchanger.',
        signed_loss_and_output_preserved=True,requires_finer_profile_for_full_turnover=True,
        no_free_opening_energy_or_inferred_PV_origin=True,can_issue=False)
