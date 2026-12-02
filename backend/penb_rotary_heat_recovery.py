"""Annex D rotary corrections and conserved latent transport.

ČSN EN 16798-5-1:2020, page 63, prints D.3 as the inverse of D.1.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_detailed_heat_recovery as plate
from . import penb_humidity_path as moisture
from . import penb_rotary_preheat_control as preheat_control

METHOD='EN16798-5-1-source-owned-detailed-rotary-recovery-v1'
Coefficient=Annotated[Number,Field(ge=-1e8,le=1e8)]
Positive=Annotated[Number,Field(gt=0,le=1e8)]
Fraction=Annotated[Number,Field(ge=0,le=1)]
Fractions=Fraction | Annotated[list[Fraction],Field(min_length=8760,max_length=8760)]


class Constants(Model):
    source_basis:Basis
    C3:Positive
    C4:Positive
    C5:Positive
    e1:Annotated[Number,Field(ge=-100,lt=0)]
    C6:Coefficient
    C7:Coefficient
    C8:Coefficient | None=None
    C9:Coefficient
    C10:Coefficient
    C11:Coefficient
    C12:Coefficient
    C13:Coefficient
    C14:Positive
    e2:Annotated[Number,Field(ge=-100,lt=0)]


class Source(plate.Source):
    method:Literal['EN16798-5-1-source-owned-detailed-rotary-recovery-v1']
    recovery_type:Literal['ROT_NH','ROT_HYG','ROT_SORP']
    heat_recovery_control:Literal['NO_CTRL','SPEED_from_defining_D1']
    nominal_moisture_effectiveness:Fraction
    moisture_effectiveness_basis:Basis
    constants:Constants
    maximum_rotor_speed_rpm:Annotated[Number,Field(gt=0,le=2000)]
    maximum_rotor_motor_input_kw:Annotated[Number,Field(ge=0,le=1e6)]
    rotor_motor_basis:Basis
    rotor_operation_fraction:Fractions
    rotor_operation_basis:Basis
    rotor_time_boundary:Literal['actual_motor_duration88a_mean_airflow_state_no_second_fraction_on_air_exchange']
    stopped_rotor_boundary:Literal['source_declared_zero_exchange_at_zero_speed_without_parasitic_core_transfer']
    motor_heat_boundary:Literal['outside_conditioned_air_and_not_second_fan_heat']
    stopped_and_motor_heat_basis:Basis
    speed_solution:Literal['printed_D3_diagnostic','D1_defining_relation_real_root_source_review_required'] | None=Field(
        default=None,description='Volba kontrolní tištěné D.3 nebo numerického řešení D.1. Identifikátory zachovávají kompatibilitu uložených vstupů.')
    speed_solution_basis:Basis | None=None
    indirect_preheat_control_boundary:Literal['printed_D2_ODApreh_speed_and_actual47_39_states_no_ideal_outlet'] | None=Field(default=None,exclude_if=lambda v:v is None)
    indirect_preheat_control_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    indirect_preheat_request_boundary:Literal['main_owned34_before_modulation_no_external_NOCTRL_setpoint'] | None=Field(default=None,exclude_if=lambda v:v is None)
    air_boundary:Literal['source_documented_no_dry_air_cross_leakage_carryover_purge_or_external_condensate_drain',
        'normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed']

    @model_validator(mode='after')
    def own_rotor(self):
        preheat=self.frost_protection.method=='INDIRECT_PREHEAT'
        if any(preheat!=(v is not None)for v in (self.indirect_preheat_control_boundary,self.indirect_preheat_control_basis,self.indirect_preheat_request_boundary)):
            raise ValueError('Rotační47/D2 potřebuje vlastní společný rozsah i požadavek34; deskový předehřev se nepřebírá.')
        if (self.recovery_type=='ROT_HYG')!=(self.constants.C8 is not None):
            raise ValueError('C8 patří právě vlastnímu hygroskopickému typu D5b/c.')
        speed=self.heat_recovery_control=='SPEED_from_defining_D1'
        if speed!=(self.speed_solution is not None)or speed!=(self.speed_solution_basis is not None):
            raise ValueError('Otáčková regulace potřebuje výslovnou metodu a podklad D.1/D.3.')
        if speed and self.frost_protection.method=='DIRECT':
            raise ValueError('Společné řízení otáček a výsledných přímých odmrazovacích účinností potřebuje samostatný výrobkový rozsah.')
        if preheat and speed and self.speed_solution!='D1_defining_relation_real_root_source_review_required':
            raise ValueError('Skutečná rotační větev 47/D.2 vyžaduje numerické řešení D.1.')
        if self.frost_protection.method=='INDIRECT_BYPASS':
            raise ValueError('Tato vlastní rotační větev nemá druhý současný obtokový regulátor.')
        return self


def rotation_factor(constants,rpm,maximum_rpm):
    try:value=constants.C3-constants.C4*(rpm/maximum_rpm+constants.C5)**constants.e1
    except (OverflowError,ZeroDivisionError)as error:raise ValueError('D1 není numericky reprezentovatelná pro tyto vlastní operandy.')from error
    if not math.isfinite(value):raise ValueError('D1 nemá konečný reálný výsledek pro vlastní zdrojové operandy.')
    return value


def speed(source,*,required_factor):
    c=source.constants;maximum=source.maximum_rotor_speed_rpm
    low=0.;high=maximum;fmin=rotation_factor(c,low,maximum);fmax=rotation_factor(c,high,maximum)
    if not fmin<=required_factor<=fmax:raise ValueError('Požadovaný činitel není v doloženém reálném oboru definující D1.')
    if source.speed_solution=='printed_D3_diagnostic':
        if required_factor == fmin:
            return 0., 0.
        # The Czech edition prints a minus before (f_required - C3)/C4.
        base=(c.C3-required_factor)/c.C4
        if base<=0:raise ValueError('Tištěná D.3 potřebuje kladný základ mocniny.')
        rpm=maximum*min(1.,base**(1./c.e1)-c.C5)
        if rpm<0 or not math.isfinite(rpm):raise ValueError('Tištěná D.3 dala nepřípustné skutečné otáčky.')
        return rpm,rotation_factor(c,rpm,maximum)-required_factor
    # Monotone D.1 on [0, nmax].
    for _ in range(70):
        middle=(low+high)/2
        if rotation_factor(c,middle,maximum)<required_factor:low=middle
        else:high=middle
    rpm=(low+high)/2
    return rpm,rotation_factor(c,rpm,maximum)-required_factor


def hour(source,*,outdoor_x,_owned_D2_full_capability=False,_upstream_D2_before_c=None,**args):
    k=args['k'];q=args['supply_m3_h'];qe=args['extract_m3_h'];te=args['outdoor_c'];tr=args['return_temperature_c'];xr=args['return_x']
    rho=args['rho_kg_m3'];cp=args['cp_kwh_kgk'];before=args['before_temperature_c'];xb=args['before_x']
    d2_before=before if _upstream_D2_before_c is None else _upstream_D2_before_c
    if _upstream_D2_before_c is not None and (
        not math.isfinite(d2_before) or d2_before!=te
        or source.heat_recovery_control!='SPEED_from_defining_D1'
        or source.frost_protection.preheater is not None
        or args.get('_include_temperature_partials')
    ):
        raise ValueError('Vlastní upstream D.2 vyžaduje venkovní stav před protimrazovou směsí a samostatnou návaznost.')
    operation=source.rotor_operation_fraction[k]if isinstance(source.rotor_operation_fraction,list)else source.rotor_operation_fraction
    c=source.constants;maximum=source.maximum_rotor_speed_rpm;rpm=maximum if operation else 0.;residual=0.;limited=False
    correction_factors=plate.operating_corrections(source,supply_m3_h=q,extract_m3_h=qe,minimum_outdoor_factor35=args.get('_minimum_outdoor_factor35'))
    fq=correction_factors['flow_ratio_correction41'];velocity=correction_factors['actual_face_velocity43_m_s'];fv=correction_factors['velocity_correction42']
    base=source.nominal_temperature_effectiveness*fq*fv
    ce=rho*qe*cp;eta_in=tr+args['extract_fan_electricity_kwh']*source.extract_upstream_fan_air_heat_fraction/ce if ce else None
    frost_context=None
    if source.frost_protection.preheater is not None:
        frost_context=plate.prepare_frost_preheater(source,k=k,outdoor_c=te,before_temperature_c=before,
            extract_inlet_c=eta_in,supply_m3_h=q,extract_m3_h=qe,rho_kg_m3=rho,cp_kwh_kgk=cp,
            required_upstream_c=args['required_upstream_c'],upstream_supply_fan_air_heat_kwh=args.get('upstream_supply_fan_air_heat_kwh'),
            minimum_outdoor_factor35=args.get('_minimum_outdoor_factor35'),
            actual_outdoor_factor38=args.get('_actual_outdoor_factor38'),
            ground_preheater_before_fan_temperature_c=args.get('_ground_preheater_before_fan_temperature_c'))
    if source.heat_recovery_control=='SPEED_from_defining_D1'and operation and q and qe:
        eta_req=(args['required_upstream_c']-d2_before)/(eta_in-d2_before)if eta_in!=d2_before else 0.
        fnmax=rotation_factor(c,maximum,maximum)
        # An owned full 34 request is already the upper D.1 endpoint.
        # Roundoff in inverse 36b followed by D.2 must not switch branches.
        if _owned_D2_full_capability and (frost_context is not None or _upstream_D2_before_c is not None) and eta_in!=d2_before and base*fnmax>0.:
            rpm=maximum;limited=True
        elif eta_req<=0:rpm=0.
        elif base<=0 or fnmax<=0:raise ValueError('Otáčková regulace potřebuje kladnou skutečnou kapacitu40 a D1.')
        elif eta_req>=base*fnmax:rpm=maximum;limited=True
        else:rpm,residual=speed(source,required_factor=eta_req/base)
    fn=rotation_factor(c,rpm,maximum)if rpm else 0.
    if fn<0:raise ValueError('D1 je mimo doloženou nezápornou provozní oblast, bez automatického oříznutí.')
    # Derived hourly context only; original source/product hashes stay intact.
    equivalent=source.model_copy(update=dict(nominal_temperature_effectiveness=source.nominal_temperature_effectiveness*fn,heat_recovery_control='NO_CTRL'))
    if not rpm and source.frost_protection.method=='DIRECT':
        equivalent=equivalent.model_copy(update=dict(frost_protection=source.frost_protection.model_copy(update=dict(direct_effectiveness_at_minus15=0.,direct_effectiveness_at_minus7=0.))))
    result=plate.hour(equivalent,**args);requirements=result['requirements'];modular=plate.normative_exhaust_boundary(source)
    xr=result.get('extract_before_recovery_humidity_ratio_kg_kg',xr)
    if source.heat_recovery_control=='SPEED_from_defining_D1'and q and qe and operation and not limited:
        derivative=0.
        if _upstream_D2_before_c is not None and rpm and eta_in!=d2_before:
            derivative=result['actual_temperature_effectiveness']*(before-d2_before)/(eta_in-d2_before)
        result['supply_temperature_derivative_by_extract_before_recovery']=derivative
    if args.get('_include_temperature_partials')and source.heat_recovery_control=='SPEED_from_defining_D1'and q and qe:
        partials=result['temperature_partials']
        if operation and 0<rpm<maximum and not limited and source.speed_solution=='D1_defining_relation_real_root_source_review_required':
            partials.update(return_at_fixed_core_request=0.,core_request_at_fixed_return=1.)
        partials['rotor_actual_stopped_modulating_or_maximum_branch_checked']=True
    if frost_context is not None:
        if frost_context!=result['frost_preheater']:
            raise ArithmeticError('Rotační rychlost a jádro nepoužily stejné vlastní těleso47/90.')
        if q and qe:
            branch='fixed_NO_CTRL'if source.heat_recovery_control=='NO_CTRL'else 'stopped'if not rpm else 'maximum'if limited or rpm==maximum else 'modulating_literal_D2'
            thermal=preheat_control.actual_partials(before_ODApreh_c=before,extract_HR_inlet_c=eta_in,required_HR_c=args['required_upstream_c'],
                attained_frost_inlet_c=frost_context['numeric_after_preheater_temperature_c'],
                frost_request_partial=1. if frost_context['requested_useful_heat_kwh']>0 and frost_context['actual_useful_heat_kwh']==frost_context['requested_useful_heat_kwh']else 0.,
                frost_return_partial=frost_context['derivative_by_actual_extract_inlet_k_k'],
                actual_temperature_effectiveness=result['actual_temperature_effectiveness'],branch=branch)
            if not math.isclose(thermal['actual_core_temperature_c'],result['selected_upstream_temperature_c'],rel_tol=0.,abs_tol=128*math.ulp(max(1.,abs(result['selected_upstream_temperature_c'])))):
                raise ArithmeticError('Rotační skutečný47/39 stav není totožný s vlastníD2/D1 větví.')
            result['supply_temperature_derivative_by_extract_before_recovery']=thermal['return_at_fixed_core_request']
            if args.get('_include_temperature_partials'):
                result['temperature_partials'].update({key:thermal[key]for key in ('return_at_fixed_core_request','core_request_at_fixed_return')})
            result['rotary_indirect_preheat_control']=thermal
        else:result['rotary_indirect_preheat_control']=dict(branch='off_no_two_sided_flow',actual_outlet_not_replaced_by_ideal_request=True)
        result['rotary_indirect_preheat_control'].update(same_actual47_in_speed_and_core=True,
            pure_frost_context_not_second90_purchase=True,D5_saturation_uses_outdoor_temperature_as_printed=True,
            indirect_preheat_control_boundary=source.indirect_preheat_control_boundary)
    eta_x=0.;fd=0.;fqx=0.;fvx=0.;fnx=0.;x=xb;xeha=xr
    if q and qe and rpm:
        xsat=moisture.humidity_ratio(te,100.,101325.)
        if source.recovery_type in ('ROT_NH','ROT_SORP'):fd=max(0.,c.C6*(xr-xsat)+c.C7)
        elif outdoor_x-xsat>0:fd=c.C6*(xr-xsat)+c.C7
        else:fd=max(0.,c.C8*(xr-xsat)+c.C7)
        fqx=1-c.C9*correction_factors['flow_ratio_argument41'];fvx=c.C10*(velocity-source.nominal_air_velocity_m_s)+c.C11
        fnx=max(0.,c.C12-c.C13*(rpm+c.C14)**c.e2)
        eta_x=source.nominal_moisture_effectiveness*fd*fqx*fvx*fnx
        if not math.isfinite(eta_x)or not 0<=eta_x<=1:raise ValueError('D5–D10/45a daly účinnost přenosu vody mimo vlastní pasivní oblast; bez tichého oříznutí.')
        x=xb+eta_x*(xr-xb);xeha=xr-q/qe*(x-xb)
        if xeha<0:requirements.append('rotary_exhaust_water_transfer_exceeds_available_vapour')
        requirements[:]=[r for r in requirements if r not in ('recovery_supply_condensation_or_ice_method_required','recovery_exhaust_condensation_or_ice_method_required')]
        if x>moisture.humidity_ratio(result['selected_upstream_temperature_c'],100.,101325.)+1e-12:
            requirements.append('rotary_supply_condensation_or_ice_method_required')
        # Replace plate's unchanged-water exhaust test with the actual
        # conserved rotary exhaust. No latent water is manufactured.
        if not modular and xeha>moisture.humidity_ratio(result['extract_after_recovery_temperature_c'],100.,101325.)+1e-12:
            requirements.append('rotary_exhaust_condensation_or_ice_method_required')
    water=rho*q*(x-xb);latent=moisture.AHU_EVAPORATION_KWH_KG*water
    if source.heat_recovery_control=='SPEED_from_defining_D1'and source.speed_solution=='printed_D3_diagnostic'and abs(residual)>1e-10:
        requirements.append('printed_D3_does_not_satisfy_defining_D1')
    result.update(method=METHOD,source_nominal_temperature_effectiveness=source.nominal_temperature_effectiveness,
        actual_rotor_speed_rpm=rpm,rotation_correction_D1=fn,defining_D1_solution_residual=residual,
        speed_solution=source.speed_solution,rotor_operation_fraction=operation,
        rotor_auxiliary_electricity88a_kwh=source.maximum_rotor_motor_input_kw*rpm/maximum*operation,
        actual_moisture_effectiveness45a=eta_x,condensation_potential_correction_D5=fd,
        moisture_flow_correction_D8=fqx,moisture_velocity_correction_D9=fvx,moisture_rotation_correction_D10=fnx,
        selected_upstream_humidity_ratio_kg_kg=x,extract_after_recovery_humidity_ratio_kg_kg=None if modular else xeha,
        water_transfer_kg_h=water,signed_recovered_latent_heat_kwh=latent,
        signed_recovered_total_heat77_kwh=result['signed_recovered_sensible_heat_kwh']+latent,
        water_exchange_residual_kg_h=water-(rho*qe*(xr-xeha)if qe else 0.),
        total_enthalpy_exchange_residual_kwh=None if modular else result['heat_exchange_residual_kwh']+moisture.AHU_EVAPORATION_KWH_KG*(water-(rho*qe*(xr-xeha)if qe else 0.)),
        defining_D1_speed_interpretation_review_required=False)
    if source.speed_solution is not None:
        result['csn_511613_d1_d3_equivalence_verified'] = abs(residual) <= 1e-10
    if modular:
        diagnostics=result['exterior_exhaust_diagnostics'];dry_t=result['dry_reference_exhaust_temperature_c']
        diagnostics[:]=[name for name in diagnostics if name!='recovery_exhaust_condensation_or_ice_method_required']
        if qe and dry_t is not None and -80<=dry_t<=80 and xeha>moisture.humidity_ratio(dry_t,100.,101325.)+1e-12:
            diagnostics.append('dry_reference_total_water_exceeds_saturation_not_exterior_phase_solution')
        result.update(normative_total_exhaust_water_ratio_kg_kg_dry=xeha,
            dry_reference_total_enthalpy_exchange_residual_kwh=result['dry_reference_heat_exchange_residual_kwh']+
                moisture.AHU_EVAPORATION_KWH_KG*result['water_exchange_residual_kg_h'])
    return result
