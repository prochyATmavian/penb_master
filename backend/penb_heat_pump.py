"""Reviewed EN15316-4-2:2017 Path A, continuous electric modulation.

Current ČSN509871 pp32--36, equations18--24 and31--32. Full-load
performance at the ACTUAL source/sink conditions is an explicit input,
never a seasonal SCOP. This bounded branch has no cycling, storage, shared
DHW operation, temperature extrapolation or automatic back-up modelling.
Unsupported part-load states fail instead of reverting to constant COP.
Full-load maps may use source-backed interpolation by equations5,6,8.
"""
import hashlib
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_heat_pump_map import FullLoadMap,Condition,interpolate

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()+Path(__file__).with_name('penb_heat_pump_map.py').read_bytes()).hexdigest()


class OperatingPoint(Model):
    source_inlet_c: float = Field(ge=-80,le=100)
    condenser_outlet_c: float = Field(ge=0,le=100)
    full_load_output_kw: float = Field(gt=0,le=1e6)
    full_load_cop: float = Field(gt=1,le=20)
    minimum_continuous_load_ratio: float = Field(gt=0,lt=1)
    # Included in EN14511 full-load COP; no second electrical ledger entry.
    included_auxiliary_kw: float = Field(ge=0,le=1e4)
    powered: bool

    @model_validator(mode='after')
    def finite_and_physical(self):
        if any(not np.isfinite(v) for k,v in self.model_dump().items() if k!='powered'):
            raise ValueError('Provozní bod TČ musí být konečný.')
        if self.condenser_outlet_c<=self.source_inlet_c:
            raise ValueError('Tato větev vyžaduje kladný teplotní zdvih pro vytápění.')
        # Eq19 cannot be regularised with epsilon without changing the method.
        minimum_input=self.minimum_continuous_load_ratio*self.full_load_output_kw/self.full_load_cop
        if self.included_auxiliary_kw>=minimum_input:
            raise ValueError('Rovnice19 vyžaduje kladný výkon kompresoru při minimálním zatížení; nelze nahradit jmenovatel epsilonem.')
        return self


class Profile(Model):
    method: Literal['EN15316-4-2:2017-A-continuous-electric-18-24-31-32']
    scope: Literal['dedicated_heating_continuous_modulation_no_cycling_no_storage']
    source_basis: Basis
    performance_at_actual_conditions_basis: Basis
    no_additional_generation_losses_confirmed: Literal[True]
    no_external_auxiliary_inside_this_profile_confirmed: Literal[True]
    idle_losses_outside_conditioned_zones_confirmed: Literal[True]
    points: OperatingPoint | list[OperatingPoint] | None = None
    performance_map: FullLoadMap | None = None
    operating_conditions: Condition | list[Condition] | None = None

    @model_validator(mode='after')
    def complete_annual_points(self):
        if self.performance_map is not None:
            if self.operating_conditions is None:
                raise ValueError('Výkonová mapa TČ vyžaduje skutečné provozní teploty a doložené pomocné příkony.')
            conditions=self.operating_conditions if isinstance(self.operating_conditions,list) else [self.operating_conditions]
            if isinstance(self.operating_conditions,list) and len(conditions)!=8760:
                raise ValueError('Teplotní podmínky TČ vyžadují8760hodin nebo jeden konstantní bod.')
            generated=[OperatingPoint.model_validate(interpolate(self.performance_map,c)[0]) for c in conditions]
            generated=generated if isinstance(self.operating_conditions,list) else generated[0]
            if self.points is not None:
                original=self.points if isinstance(self.points,list) else [self.points]
                derived=generated if isinstance(generated,list) else [generated]
                if len(original)!=len(derived) or any(a.model_dump()!=b.model_dump() for a,b in zip(original,derived)):
                    raise ValueError('Předané provozní body TČ odporují doložené mapě; rozdíl nelze potichu přepsat.')
            self.points=generated
        elif self.operating_conditions is not None:
            raise ValueError('Provozní teploty bez výkonové mapy nenahrazují úplné zkušební body TČ.')
        if self.points is None:
            raise ValueError('TČ vyžaduje doložené provozní body nebo úplnou mapu s provozními teplotami.')
        if isinstance(self.points,list) and len(self.points)!=8760:
            raise ValueError('Roční profil TČ vyžaduje8760doložených provozních bodů nebo jeden výslovně konstantní bod.')
        return self

    def at(self,index):return self.points[index] if isinstance(self.points,list) else self.points


def evaluate_operating_interval(p, q, duration_h, i):
    if not 0 < duration_h <= 1:
        raise ValueError('Provozní krok TČ musí být kladný a nejvýše jedna hodina.')
    ratio=float(q)/(p.full_load_output_kw*duration_h)
    if not p.powered and q>0:raise ValueError(f'Vypnuté TČ nepokryje potřebu v hodině{i+1}.')
    if q==0:
        energy=p.included_auxiliary_kw*duration_h if p.powered else 0.;aux=energy;mode='powered_idle' if p.powered else 'off'
        environment=0.
    else:
        if ratio>1+1e-12:raise ValueError(f'TČ nemá dostatečný doložený výkon v hodině{i+1}; je nutný samostatný doplňkový zdroj.')
        if ratio<p.minimum_continuous_load_ratio-1e-12:
            raise ValueError(f'TČ v hodině{i+1} přechází do cyklování pod minimem modulace; tato větev cyklování nepočítá a konstantníCOP ji nesmí nahradit.')
        total_full=p.full_load_output_kw/p.full_load_cop
        compressor_full=total_full-p.included_auxiliary_kw
        net_cop_full=p.full_load_output_kw/compressor_full  #18,20
        lr=p.minimum_continuous_load_ratio
        f_net_min=lr*compressor_full/(lr*total_full-p.included_auxiliary_kw)  #19
        net_cop=net_cop_full*(1+(f_net_min-1)*(1-ratio)/(1-lr))  #21
        compressor_energy=float(q)/net_cop  #22; continuous duration of this step
        aux=p.included_auxiliary_kw*duration_h
        energy=compressor_energy+aux  #23--24; aux already inside ratedCOP
        environment=float(q)-energy
        if environment<-1e-10:raise ValueError('Deklarovaný provozní bod by vedl k zápornému odběru energie z okolního zdroje.')
        mode='continuous_modulation'
    return energy,aux,environment,energy if q==0 else 0.,mode,ratio


def evaluate(profile:Profile,required_kwh):
    need=np.asarray(required_kwh,dtype=float)
    if need.ndim!=1 or not len(need) or len(need)>8760 or not np.isfinite(need).all() or np.any(need<0):
        raise ValueError('Požadavek na TČ musí být konečná nezáporná hodinová energie.')
    if isinstance(profile.points,list) and len(need)!=8760:
        raise ValueError('Hodinový profil nelze zkrátit nebo posunout proti jeho časové ose.')
    inputs=[];included=[];ambient=[];losses=[];modes=[];load_ratios=[]
    for i,q in enumerate(need):
        energy,aux,environment,loss,mode,ratio=evaluate_operating_interval(profile.at(i),q,1.,i)
        inputs.append(energy);included.append(aux);ambient.append(environment);losses.append(loss)
        modes.append(mode);load_ratios.append(ratio)
    error=float(np.max(np.abs(need+np.asarray(losses)-np.asarray(inputs)-np.asarray(ambient))))
    if error>1e-9:raise ArithmeticError('Bilance kompresoru, pomocné energie a zdroje tepla se neuzavírá.')
    return dict(electricity_input_kwh=np.asarray(inputs),included_auxiliary_electricity_kwh=np.asarray(included),
        source_heat_kwh=np.asarray(ambient),generation_loss_kwh=np.asarray(losses),
        maximum_energy_balance_error_kwh=error,load_ratio=np.asarray(load_ratios),modes=modes,
        method=profile.method,implementation_sha256=IMPLEMENTATION_SHA256,
        performance_interpolation=(dict(method='EN15316-4-2:2017 equations5,6,8',
            source_basis=profile.performance_map.source_basis.model_dump(mode='json'),
            operating_points=len(profile.points) if isinstance(profile.points,list) else 1,
            extrapolation=False,seasonal_scop_used=False) if profile.performance_map is not None else None),
        auxiliary_is_nonadditive_part_of_electricity=True,
        idle_electricity_is_generation_loss=True,
        part_load_cycling_implemented=False,full_czech_penb_validated=False,can_issue=False)


class Request(Model):
    profile: Profile
    required_output_kwh: list[float] = Field(min_length=1,max_length=8760)


def calculate(request:Request):
    r=evaluate(request.profile,request.required_output_kwh)
    result={key:value.tolist() if isinstance(value,np.ndarray) else value for key,value in r.items()}
    result['period_totals_kwh']={key:float(value.sum()) for key,value in r.items() if key.endswith('_kwh') and isinstance(value,np.ndarray)}
    return result


class CyclingSourceDiagnostic(Model):
    """Source-contradiction witness, deliberately outside production Profile.

    Zero equivalent cycle time is allowed only to examine the limiting
    algebra; it is not a declared product characteristic or a new method.
    Time constants share seconds. Source eq28 labels a power-like term kWh;
    diagnostic arithmetic must not silently resolve that dimensional issue.
    """
    scope:Literal['source_conflict_only_dedicated_heating_zero_aux']
    source_basis:Basis
    method_review_basis:Basis
    full_load_output_kw:float=Field(gt=0,le=1e6)
    full_load_cop:float=Field(gt=1,le=20)
    minimum_continuous_load_ratio:float=Field(gt=0,le=1)
    required_output_kwh:float=Field(ge=0,le=1e9)
    calculation_interval_h:float=Field(gt=0,le=8760)
    included_auxiliary_kw:Literal[0.]
    external_auxiliary_kw:Literal[0.]
    equivalent_cycle_time_s:float=Field(ge=0)
    emission_time_constant_s:float=Field(gt=0)


def cycling_source_diagnostic(request:CyclingSourceDiagnostic):
    """Expose eq14/15→25/26→29 and the inverter endpoint conflict.

    This function is never called by Profile/evaluate/heating_supply.
    The interval-average alternative is a counterfactual, not an approved
    replacement for the source's t_H. No values are fitted or clipped.
    """
    c=CyclingSourceDiagnostic.model_validate(request.model_dump()
        if isinstance(request,CyclingSourceDiagnostic) else request)
    full_output=c.full_load_output_kw
    full_input=full_output/c.full_load_cop
    t_h=c.required_output_kwh/full_output  # source eq14, H only
    lr=t_h/c.calculation_interval_h  # eq15, no DHW/service blocking
    if lr>c.minimum_continuous_load_ratio:
        raise ValueError('Diagnostika cyklování vyžaduje zatížení nejvýše LRcont,min; nejde o produkční výpočet.')
    minimum_input=full_input*c.minimum_continuous_load_ratio  # eq26, auxiliary=0
    compressor_average=minimum_input*(1-(c.minimum_continuous_load_ratio-lr)/c.minimum_continuous_load_ratio)  # eq25
    time_ratio=c.equivalent_cycle_time_s/c.emission_time_constant_s
    cycling_power_like=minimum_input*time_ratio*lr*(1-lr)  # eq28, dimensional conflict retained
    combined_time_scaled=(compressor_average+cycling_power_like)*t_h  # eq29 literal combination
    interval_average_hypothesis=(compressor_average+cycling_power_like)*c.calculation_interval_h
    constant_full_cop_limit=c.required_output_kwh/c.full_load_cop
    scalars=[t_h,lr,minimum_input,compressor_average,time_ratio,cycling_power_like,
        combined_time_scaled,interval_average_hypothesis,constant_full_cop_limit]
    if not np.isfinite(scalars).all():
        raise ValueError('Odvozený diagnostický operand není konečný; ověřte jednotky a vstupy.')
    return dict(diagnostic_only=True,production_method_enabled=False,
        accepted_normative_method=False,full_czech_penb_validated=False,can_issue=False,
        source_basis=c.source_basis.model_dump(mode='json'),
        method_review_basis=c.method_review_basis.model_dump(mode='json'),
        source_locator='ČSN509871 §6.7.2.6.2 equations14–15 p33; §6.7.2.7.2 equations25–30 pp35–36',
        scope=c.scope,load_ratio=lr,heating_allocation_h=t_h,
        calculation_interval_h=c.calculation_interval_h,
        full_load_electric_input_kw=full_input,minimum_electric_input_kw=minimum_input,
        compressor_average_power_kw=compressor_average,
        cycling_power_like_term=cycling_power_like,
        source_eq28_printed_unit='kWh despite power symbol and addition to powers in equation29',
        power_dimension_used_only_for_diagnostic_arithmetic=True,
        literal_equation_combination=dict(electric_input_kwh=combined_time_scaled,
            cop=c.required_output_kwh/combined_time_scaled if combined_time_scaled else None,
            q_over_e_used=True,accepted=False),
        unaccepted_interval_average_hypothesis=dict(electric_input_kwh=interval_average_hypothesis,
            cop=c.required_output_kwh/interval_average_hypothesis if interval_average_hypothesis else None,
            substitution='calculation interval replaces source heating-allocation time in equation29',accepted=False),
        no_cycling_constant_full_cop_limit=dict(electric_input_kwh=constant_full_cop_limit,
            applies_to_this_limit=c.equivalent_cycle_time_s==0,
            declared_full_load_cop=c.full_load_cop),
        witnesses=dict(double_time_scaling_without_cycle_loss=
            c.equivalent_cycle_time_s==0 and 0<lr<1,
            literal_to_constant_cop_input_ratio=combined_time_scaled/constant_full_cop_limit if constant_full_cop_limit else None,
            inverter_minimum_cycle_increment_nonzero=lr==c.minimum_continuous_load_ratio
                and lr<1 and cycling_power_like>0),
        unresolved=[
            'Equations14/15 define heating allocation proportional to LR, while25 averages compressor power by LR and29 multiplies by allocation again.',
            'Equation28 has a dimensional label conflict; for inverter LRmin<1 its polynomial is nonzero at the minimum despite the stated zero endpoint.',
            'No interval-time substitution, LR normalisation or alternative EPB draft is approved by this diagnostic.'])
