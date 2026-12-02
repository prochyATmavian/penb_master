"""EN16798-5-1 §6.4.3.2.5: owned35a/b, bounded36b/38 ports.

The printed34 request and printed36b request remain separate diagnostics.
The actual mixing fraction is bounded by38; downstream equipment receives
the attained state, including when an upstream controller saturates.
Informative EPB replacement formulae are not silently selected.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

Flow=Annotated[Number,Field(ge=0,le=1e7)]
Flows=Flow | Annotated[list[Flow],Field(min_length=8760,max_length=8760)]
BOUNDARY='printed35a_b_on_same_M5_distribution_ports_no_second_physical_return_network'
CONTROL='printed34_39_request_and36b_38_attained_mixture'


class Branch(Model):
    ventilation_zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    actual_supply_distribution_m3_h:Flows
    required_outdoor_m3_h:Flows
    design_required_outdoor_m3_h:Flow


class Control(Model):
    role:Literal['actual','classification','requirement']
    control:Literal['FIX','VARIABLE']
    source_basis:Basis
    nominal_supply_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    branches:list[Branch]=Field(min_length=1,max_length=100)
    boundary:Literal['printed35a_b_on_same_M5_distribution_ports_no_second_physical_return_network']

    @model_validator(mode='after')
    def unique_ports(self):
        if len({b.ventilation_zone_id for b in self.branches})!=len(self.branches):
            raise ValueError('35a/b potřebují každou větrací zónu právě jednou.')
        return self


def at(value,k):return value[k]if isinstance(value,list)else value


def minimum(control,k,upper):
    if control.control=='FIX':
        value=math.fsum(b.design_required_outdoor_m3_h for b in control.branches)/control.nominal_supply_m3_h
    else:
        ratios=[]
        for b in control.branches:
            q=at(b.actual_supply_distribution_m3_h,k);required=at(b.required_outdoor_m3_h,k)
            # A stopped terminal cannot serve positive demand. Retain the
            # standard upper bound and let the hygienic receipt report it.
            ratios.append(required/q if q else math.inf if required else 0.)
        value=max(ratios)
    return min(upper,value)


def verify_distribution(control,network,nominal):
    """Reject copied/stale branch ports; Eq6 distribution is computed once."""
    if not math.isclose(control.nominal_supply_m3_h,nominal,rel_tol=0.,abs_tol=1e-10):
        raise ValueError('Jmenovatel35b musí být jmenovitý přívod téže jednotky.')
    branches={b.ventilation_zone_id:b for b in control.branches}
    ids={t.ventilation_zone_id for t in network.terminals}
    if set(branches)!=ids:
        raise ValueError('35a/b musí přesně pokrývat skutečné větrací zóny rozvodu.')
    for k,whole in enumerate(network.actual_supply_duct_inlet_m3_h):
        den=math.fsum(at(t.supply_leakage_factor,k)*t.requested_supply_flow_m3_h[k] for t in network.terminals)
        actual={z:0. for z in ids}
        for t in network.terminals:
            q=(whole*t.requested_supply_flow_m3_h[k]/den if den else
                whole*at(network.zero_request_supply_branch_distribution.shares_by_physical_terminal_id[t.physical_terminal_id],k)/at(t.supply_leakage_factor,k)
                if network.zero_request_supply_branch_distribution is not None else 0.)
            actual[t.ventilation_zone_id]+=q
        if any(not math.isclose(at(b.actual_supply_distribution_m3_h,k),actual[z],rel_tol=1e-12,abs_tol=1e-10)
                for z,b in branches.items()):
            raise ValueError(f'Hodina{k+1}: jmenovatel35a neodpovídá skutečnému rozdělení stejného přívodu.')


def requirements(control,k,actual38):
    out=[]
    for b in control.branches:
        supplied=at(b.actual_supply_distribution_m3_h,k)*actual38
        missing=max(at(b.required_outdoor_m3_h,k)-supplied,0.)
        if missing>1e-10:out.append('prescribed_outdoor_flow_unmet:'+b.ventilation_zone_id)
    return out


def reported38(source,book):
    """Document receipt: same owned8760 factors, no copied B.5 upper bound."""
    from .penb_recovery_flow_correction import factors
    values=book.get('actual38_by_hour')
    if not isinstance(values,list)or len(values)!=8760:
        raise ValueError('Předpisová recirkulace postrádá vlastní8760hodinový účet38.')
    for k,value in enumerate(values):
        f=factors(source,k)
        if type(value)not in(int,float)or not math.isfinite(value)or not f['minimum_outdoor_factor35c']-1e-12<=value<=f['outdoor_factor_after_recovery']+1e-12:
            raise ValueError('Skutečná38 není mezi vlastní35 a B.5 stejné hodiny.')
    return values


def attained(*,minimum,upper,core_c,return_c,request_c,core_derivative,request_derivative):
    """Printed38 projection and exact piecewise derivative of attained mix."""
    difference=core_c-return_c
    if not difference:
        fraction=minimum;df=0.;branch='38a_equal_temperature'
    else:
        ratio=(request_c-return_c)/difference
        if ratio<=minimum:fraction=minimum;df=0.;branch='38b_minimum'
        elif ratio>=upper:fraction=upper;df=0.;branch='38b_upper'
        else:
            fraction=ratio;branch='38b_interior'
            df=((request_derivative-1.)*difference-(request_c-return_c)*(core_derivative-1.))/difference**2
    temperature=(1.-fraction)*return_c+fraction*core_c
    derivative=(1.-fraction)+fraction*core_derivative+df*difference
    if not all(math.isfinite(v)for v in(fraction,temperature,derivative,df)):
        raise ValueError('Řízená36b/38 nemá konečný dosažený stav.')
    return dict(actual_normative_outdoor_factor38=fraction,selected_upstream_temperature_c=temperature,
        supply_temperature_derivative_by_distribution_return=derivative,
        actual38_fraction_derivative_by_return=df,actual38_control_branch=branch,
        formal_required_post36b_temperature_c=request_c,
        actual_post36_temperature_residual_from_request_k=temperature-request_c,
        requested36b_is_not_an_unmetered_heat_source=True)


def inactive_core(producer,source,operands):
    """Zero fresh-core cut before undefined34a/41/47, not epsilon flow."""
    from . import penb_detailed_heat_recovery as recovery
    from . import penb_ahu_frost_preheat as preheat
    updates=dict(heat_recovery_control='NO_CTRL',frost_protection=recovery.FrostProtection(
        method='source_documented_frost_free_domain',source_basis=source.source_basis,
        minimum_outdoor_temperature_c=-80.,maximum_outdoor_temperature_c=80.,minimum_exhaust_leaving_temperature_c=-80.))
    if hasattr(source,'rotor_operation_fraction'):updates['rotor_operation_fraction']=0.
    if hasattr(source,'pump_enabled'):updates['pump_enabled']=False
    derived=source.model_copy(update=updates)
    args={key:value for key,value in operands.items()if key not in(
        '_minimum_outdoor_factor35','extract_adiabatic_cooling','upstream_supply_fan_air_heat_kwh',
        '_ground_preheater_before_fan_temperature_c','_owned_D2_full_capability')}
    args.update(supply_m3_h=0.,extract_m3_h=0.,extract_fan_electricity_kwh=0.)
    row=producer(derived,**args)
    q=operands['extract_m3_h'];heat=operands['extract_fan_electricity_kwh']*source.extract_upstream_fan_air_heat_fraction
    ret=operands['return_temperature_c']
    inlet=ret+heat/(operands['rho_kg_m3']*q*operands['cp_kwh_kgk'])if q else None
    row.update(extract_before_recovery_temperature_c=inlet,extract_upstream_fan_air_heat_kwh=heat,
        minimum_outdoor_factor35_used_in41_43=0.,flow_ratio_argument41=None,
        same_owned35_factor_in_core41_43=True,zero_fresh_core_bypassed_before_singular_equations=True,
        quantity_reference_before_recovery_temperature_c=operands['before_temperature_c'],
        quantity_reference_before_recovery_humidity_ratio_kg_kg=operands['before_x'])
    if source.frost_protection.preheater is not None:
        body=source.frost_protection.preheater
        extra=(dict(minimum_outdoor_factor35=1.,actual_outdoor_factor38=1.,outdoor_temperature_c=operands['outdoor_c'])
            if body.inlet_boundary!='same_outdoor_air_without_ground_preheater_all_outdoor_fODA1'else {})
        zero=preheat.hour(body,k=operands['k'],before_c=operands['before_temperature_c'],
            required_hr_supply_c=operands['required_upstream_c'],extract_inlet_c=inlet,
            minimum_exhaust_c=source.frost_protection.minimum_exhaust_leaving_temperature_c,
            supply_m3_h=0.,extract_m3_h=0.,rho_kg_m3=operands['rho_kg_m3'],cp_kwh_kgk=operands['cp_kwh_kgk'],**extra)
        zero.update(minimum35_used_in47=0.,actual38_used_for_same_actual_source_heat=0.,zero_core47_not_evaluated=True)
        row.update(frost_preheater=zero,actual_free_extract_recovery_sensible_heat_kwh=0.,
            formal77_includes_frost_preheater_heat=True,frost_preheater_electricity90_kwh=0.)
        if hasattr(source,'maximum_rotor_speed_rpm'):
            row['rotary_indirect_preheat_control']=dict(branch='off_no_two_sided_flow',
                same_actual47_in_speed_and_core=True,pure_frost_context_not_second90_purchase=True,
                D5_saturation_uses_outdoor_temperature_as_printed=True)
            row['rotary_indirect_preheat_request34']=dict(no_two_sided_recovery_request=True,
                full_capability_probe_is_not_second_water_or_energy=True)
        if hasattr(source,'specific_pump_energy'):
            row.update(actual_free_recovery_transfer_for_capacity_kwh=0.,
                purchased_preheat_not_misclassified_as_free_recovery_capacity=True,
                formal77_including_preheat_used_for_literal88b=True)
    if getattr(source,'frost_control_boundary',None)is not None:
        row['OTHER_frost_request34']=dict(no_two_sided_recovery_request=True,
            full_capability_probe_is_not_second_water_or_energy=True)
    if operands.get('extract_adiabatic_cooling')is not None:
        from . import penb_extract_adiabatic as adia
        row['extract_adiabatic_cooling']=adia.hour(operands['extract_adiabatic_cooling'],k=operands['k'],
            before_extract_c=inlet,before_extract_x=operands['return_x'],
            before_supply_c=operands['before_temperature_c'],recovery_efficiency=0.,supply_m3_h=0.,extract_m3_h=0.,
            rho_kg_m3=operands['rho_kg_m3'],cp_kwh_kgk=operands['cp_kwh_kgk'])
    return row


def close_frost38(producer,source,operands,*,minimum,upper,request_c,request_derivative):
    """Local bounded actuator:47 uses35; actual capacity/90 uses38.

    Only a capacity-limited preheater makes the attained core depend on38.
    Solve its scalar controller interval here, never re-run the building or
    manufacture an unmetered ideal36b temperature. Each probe is discarded;
    only the final attained product becomes an energy/water source record.
    """
    args=dict(operands,_include_temperature_partials=True)
    def evaluate(f):
        row=producer(source,**dict(args,_actual_outdoor_factor38=f))
        e=row['extract_before_recovery_temperature_c'];parts=row['temperature_partials']
        slope=parts['return_at_fixed_core_request']+parts['core_request_at_fixed_return']*request_derivative
        control=attained(minimum=minimum,upper=upper,core_c=row['selected_upstream_temperature_c'],
            return_c=e,request_c=request_c,core_derivative=slope,request_derivative=request_derivative)
        return control['actual_normative_outdoor_factor38']-f,row,control,slope
    low,high=minimum,upper;r,row,control,slope=evaluate(low);iterations=1
    if abs(r)>1e-13:
        rhi,_,_,_=evaluate(high);iterations+=1
        if r<0. or rhi>1e-12:raise ArithmeticError('36b/38 nemá ohraničený skutečný protimrazový stav.')
        if abs(rhi)<=1e-13:
            low=high
        else:
            for _ in range(64):
                middle=(low+high)/2.;rm,_,_,_=evaluate(middle);iterations+=1
                if rm>0.:low=middle
                else:high=middle
                if high-low<=2e-13:break
            low=(low+high)/2.
        r,row,control,slope=evaluate(low);iterations+=1
    if abs(r)>2e-12:raise ArithmeticError('36b/38 nedosáhla bilanční přesnosti lokálního regulátoru.')
    f=low;core=row['selected_upstream_temperature_c'];returned=row['extract_before_recovery_temperature_c']
    total=slope;fraction_derivative=0.
    if control['actual38_control_branch']=='38b_interior':
        step=max(1e-7,abs(f)*1e-6);a=max(minimum,f-step);b=min(upper,f+step)
        ca=producer(source,**dict(args,_actual_outdoor_factor38=a))['selected_upstream_temperature_c']
        cb=producer(source,**dict(args,_actual_outdoor_factor38=b))['selected_upstream_temperature_c']
        cf=(cb-ca)/(b-a)
        denominator=core-returned+f*cf
        if not denominator:raise ArithmeticError('Vnitřní regulace36b/38 nemá jednoznačnou lokální teplotní odezvu.')
        fraction_derivative=(request_derivative-(1.-f+f*slope))/denominator
        total=slope+cf*fraction_derivative
    row['attained36b_total_core_derivative_by_distribution_return']=total
    row['same_actual38_frost_capacity_closure']=dict(actual38=f,minimum35=minimum,
        fraction_residual=abs(r),local_controller_evaluations=iterations,
        actual38_fraction_derivative_by_return=fraction_derivative,
        discarded_probes_not_source_energy_or_water=True,whole_building_recalculated=False,
        printed47_uses35_and_actual90_uses38=True)
    return row


def finalize_pump88(source,row,*,supply_m3_h,actual38):
    """88b consumes final77/38, not the pre-modulation35 capability probe."""
    quantity=row['prescribed_energy77'];heat=quantity['signed_recovered_total_heat77_kwh']
    ratio=heat/source.maximum_recovery_output_kw;part=max(source.minimum_pump_part_load,ratio)
    specific=source.specific_pump_energy/(1000. if source.specific_pump_energy_unit=='Wh/m3'else 1.)
    electricity=supply_m3_h*actual38*specific*part**2.5 if row['pump_enabled']else 0.
    if not math.isfinite(electricity):raise ValueError('Dosažená38/88b nemá konečnou skutečnou elektřinu čerpadla.')
    row.update(signed_recovery_part_load=ratio,actual_pump_part_load88b=part,
        pump_auxiliary_electricity88b_kwh=electricity,actual38_used_in_pump88b=actual38,
        prescribed_recovery77_used_in_pump88b_kwh=heat,same_prescribed77_and_actual38_in_pump88b=True)
    if source.frost_protection.preheater is not None:
        free=heat-row['frost_preheater']['actual_useful_heat_kwh']
        row['actual_free_recovery_transfer_for_capacity_kwh']=free
        row['requirements']=[v for v in row['requirements']if v not in(
            'liquid_loop_actual_transfer_exceeds_own_maximum_recovery_output','liquid_loop_formal77_exceeds_own88b_maximum_recovery_output')]
        if abs(free)>source.maximum_free_recovery_output_kw+1e-10:
            row['requirements'].append('liquid_loop_actual_transfer_exceeds_own_maximum_recovery_output')
        if abs(heat)>source.maximum_recovery_output_kw+1e-10:
            row['requirements'].append('liquid_loop_formal77_exceeds_own88b_maximum_recovery_output')
