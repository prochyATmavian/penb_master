"""Own plate product, EN16798-5-1 39–43/45c/46–49/77.

All-outdoor tight-core source boundary. Exhaust is an actual conserved
stream, not a second water/heat source. No implicit condensation or heater.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_humidity_path as moisture
from . import penb_ahu_frost_preheat as frost_preheat
from . import penb_m5_prescribed_energy as prescribed
from . import penb_extract_adiabatic as extract_adiabatic

METHOD='EN16798-5-1-source-owned-detailed-plate-recovery-v1'
Temperature=Annotated[Number,Field(ge=-80,le=80)]
Fraction=Annotated[Number,Field(ge=0,le=1)]


class FrostProtection(Model):
    method:Literal['source_documented_frost_free_domain','DIRECT','INDIRECT_BYPASS','INDIRECT_PREHEAT']
    source_basis:Basis
    minimum_outdoor_temperature_c:Temperature | None=None
    maximum_outdoor_temperature_c:Temperature | None=None
    direct_lower_outdoor_limit_c:Temperature | None=None
    direct_upper_outdoor_limit_c:Temperature | None=None
    direct_effectiveness_at_minus15:Fraction | None=None
    direct_effectiveness_at_minus7:Fraction | None=None
    minimum_exhaust_leaving_temperature_c:Temperature
    indirect_limit_interpretation:Literal['printed48c','source_declared_conserved_exhaust_capacity_normative_review_required'] | None=None
    preheater:frost_preheat.Source | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def own_method(self):
        domain=[self.minimum_outdoor_temperature_c,self.maximum_outdoor_temperature_c]
        direct=[self.direct_lower_outdoor_limit_c,self.direct_upper_outdoor_limit_c,self.direct_effectiveness_at_minus15,self.direct_effectiveness_at_minus7]
        if self.method=='source_documented_frost_free_domain':
            if any(v is None for v in domain)or any(v is not None for v in direct)or domain[0]>domain[1]:
                raise ValueError('Oblast bez námrazy potřebuje vlastní správně seřazené meze, bez skrytých odmrazovacích údajů.')
        elif self.method=='DIRECT':
            if any(v is None for v in direct)or any(v is not None for v in domain)or direct[0]>=direct[1]:
                raise ValueError('Přímé odmrazování46 potřebuje vlastní obě teplotní meze a obě výrobkové výsledné účinnosti.')
        elif any(v is not None for v in domain+direct):
            raise ValueError('Nepřímý obtok používá vlastní mez odpadního vzduchu, nikoli skrytou druhou protimrazovou metodu.')
        if (self.method=='INDIRECT_BYPASS')!=(self.indirect_limit_interpretation is not None):
            raise ValueError('Nepřímý obtok musí výslovně rozlišit tištěnou48c od zdrojově deklarovaného výkladu podle bilance odpadního proudu.')
        if (self.method=='INDIRECT_PREHEAT')!=(self.preheater is not None):
            raise ValueError('Nepřímý předehřev potřebuje právě jeden vlastní předehřívač47b/90.')
        return self


class Source(Model):
    method:Literal['EN16798-5-1-source-owned-detailed-plate-recovery-v1']
    source_basis:Basis
    product_test_standard:Literal['EN308_core']
    recovery_type:Literal['PLATE_sensible_no_moisture_transfer']
    nominal_temperature_effectiveness:Fraction
    nominal_air_velocity_m_s:Annotated[Number,Field(gt=0,le=100)]
    design_maximum_air_velocity_m_s:Annotated[Number,Field(gt=0,le=100)]
    nominal_recovery_supply_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    velocity_factor_C1_s_m:Annotated[Number,Field(ge=-100,le=100)]
    velocity_factor_C2:Annotated[Number,Field(ge=0,le=100)]
    product_correction_basis:Basis
    heat_recovery_control:Literal['NO_CTRL','controlled_bypass']
    controlled39_temperature_symbols:Literal['source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required'] | None=None
    control_basis:Basis
    frost_protection:FrostProtection
    extract_upstream_fan_air_heat_fraction:Fraction
    extract_downstream_fan_air_heat_fraction:Fraction | None=Field(default=None,exclude_if=lambda v:v is None)
    fan_layout:Literal['SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery',
        'SUP_fan_downstream_of_all_treatment_ETA_fan_downstream_of_recovery',
        'SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery',
        'SUP_fan_upstream_of_recovery_ETA_fan_downstream_of_recovery']
    fan_layout_basis:Basis
    air_boundary:Literal['tight_core_all_outdoor_no_internal_leakage_recirculation_moisture_transfer_or_condensate',
        'normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed']
    air_boundary_basis:Basis

    @model_validator(mode='after')
    def frost_control(self):
        downstream=self.fan_layout.endswith('_ETA_fan_downstream_of_recovery')
        if downstream!=(self.extract_downstream_fan_air_heat_fraction is not None)or(downstream and self.extract_upstream_fan_air_heat_fraction!=0.):
            raise ValueError('Odvodní ventilátor za ZZT potřebuje vlastní dolní tepelný podíl a nulový horní podíl; nesmí být na obou místech.')
        if (self.heat_recovery_control=='controlled_bypass')!=(self.controlled39_temperature_symbols is not None):
            raise ValueError('Řízené39b–d potřebují výslovný zdrojový výklad nejednotných teplotních symbolů; nelze jej vydat za neoznačenou opravu normy.')
        if self.frost_protection.method=='INDIRECT_BYPASS'and self.heat_recovery_control!='controlled_bypass':
            raise ValueError('Nepřímé odmrazování obtokem potřebuje skutečně regulované ZZT39b/48c, nikoli NO_CTRL39a.')
        rotor_preheat=getattr(self,'indirect_preheat_control_boundary',None)=='printed_D2_ODApreh_speed_and_actual47_39_states_no_ideal_outlet'
        other_preheat=getattr(self,'frost_control_boundary',None)=='owned_OTHER_34_39_46_49_and_44_at_attained_frost_inlet'
        if self.frost_protection.method=='INDIRECT_PREHEAT'and self.heat_recovery_control not in('controlled_bypass','controlled_liquid_loop')and not (rotor_preheat or other_preheat):
            raise ValueError('Vybraná nepřímá ochrana předehřevem potřebuje vlastní řízený teplotní požadavek39/47b.')
        return self


def normative_exhaust_boundary(source):
    """Table4 does not export a general attained exterior EHA phase state.

    A source must explicitly select that modular boundary. The original
    dry physical/exterior stream boundary retains all of its checks.
    """
    return source.air_boundary.startswith('normative_M5_ports_')



def operating_corrections(source,*,supply_m3_h,extract_m3_h,minimum_outdoor_factor35=None):
    """Same source35 operand in41/43 and rotorD8; None retains old tight core."""
    qs=supply_m3_h;qe=extract_m3_h
    if any(type(v)not in(int,float)or not math.isfinite(v)or v<0 for v in (qs,qe)):
        raise ValueError('Opravy41/43 potřebují skutečné konečné nezáporné průtoky.')
    if minimum_outdoor_factor35 is None:
        argument=qe/qs if qs else None
        velocity=source.design_maximum_air_velocity_m_s*qs/source.nominal_recovery_supply_flow_m3_h
    else:
        f=minimum_outdoor_factor35
        if type(f)not in(int,float)or not math.isfinite(f)or f<=0:
            raise ValueError('Vlastní41/43 potřebují stejný konečný kladný činitel35; nulový podíl nemá aktivní jádro.')
        denominator=qs*f
        if qs and qe and not denominator:raise ValueError('Vlastní jmenovatel41 není numericky reprezentovatelný.')
        argument=1.+(qe-qs)/denominator if qs and qe else None
        velocity=source.design_maximum_air_velocity_m_s*qs*f/source.nominal_recovery_supply_flow_m3_h
    if argument is not None and(not math.isfinite(argument)or argument<0):
        raise ValueError('Vlastní poměr41 nemá nezápornou konečnou reálnou oblast; bez komplexního výsledku nebo oříznutí.')
    fq=argument**.4 if argument is not None else 0.
    fv=source.velocity_factor_C1_s_m*(velocity-source.nominal_air_velocity_m_s)+source.velocity_factor_C2
    if any(not math.isfinite(v)for v in (fq,velocity,fv)):
        raise ValueError('Opravy41/43 překročily konečný číselný rozsah.')
    return dict(flow_ratio_argument41=argument,flow_ratio_correction41=fq,
        velocity_correction42=fv,actual_face_velocity43_m_s=velocity)


def prepare_frost_preheater(source,*,k,outdoor_c,before_temperature_c,extract_inlet_c,
        supply_m3_h,extract_m3_h,rho_kg_m3,cp_kwh_kgk,required_upstream_c,
        upstream_supply_fan_air_heat_kwh=None,minimum_outdoor_factor35=None,
        ground_preheater_before_fan_temperature_c=None,actual_outdoor_factor38=None):
    """Same actual47/90 inlet and bounded body for core and speed context.

    A pure context evaluation does not add another device or purchase.
    The rotor's normative D2 operand remains ODApreh, independently.
    """
    frost=source.frost_protection
    if frost.method!='INDIRECT_PREHEAT' or frost.preheater is None:
        raise ValueError('Společný47/90 kontext potřebuje vlastní skutečný předehřívač.')
    prescribed.finite(outdoor_c,before_temperature_c,supply_m3_h,extract_m3_h,rho_kg_m3,cp_kwh_kgk,required_upstream_c)
    if min(supply_m3_h,extract_m3_h)<0 or min(rho_kg_m3,cp_kwh_kgk)<=0:
        raise ValueError('Společný47/90 kontext potřebuje vlastní platné proudy a tepelnou kapacitu.')
    cs=rho_kg_m3*supply_m3_h*cp_kwh_kgk
    expected=outdoor_c
    ground_inlet=frost_preheat.uses_ground_inlet(frost.preheater)
    if ground_inlet:
        value=ground_preheater_before_fan_temperature_c
        if type(value)not in(int,float)or not math.isfinite(value)or not -80<=value<=80:
            raise ValueError('Zemní47/90 potřebuje skutečně dosažený vlastní zemní stav před týmž ventilátorem.')
        expected=value
    elif ground_preheater_before_fan_temperature_c is not None:
        raise ValueError('Původní47/90 bez zemního výměníku nesmí převzít cizí předhřátý vstup.')
    if upstream_supply_fan_air_heat_kwh is not None:
        if not source.fan_layout.startswith('SUP_fan_upstream_of_recovery_')or type(upstream_supply_fan_air_heat_kwh)not in(int,float)or not math.isfinite(upstream_supply_fan_air_heat_kwh)or upstream_supply_fan_air_heat_kwh<0 or(not cs and upstream_supply_fan_air_heat_kwh):
            raise ValueError('Horní přívodní ohřev musí patřit stejnému vlastnímu ventilátoru a průtoku.')
        expected+=upstream_supply_fan_air_heat_kwh/cs if cs else 0.
    if not math.isclose(before_temperature_c,expected,rel_tol=0.,abs_tol=1e-10):
        raise ValueError('Vybraná elektrická90 potřebuje totožný vlastní venkovní nebo výslovný zemní vstup a stejný ventilátor.')
    return frost_preheat.hour(frost.preheater,k=k,before_c=before_temperature_c,
        required_hr_supply_c=required_upstream_c,extract_inlet_c=extract_inlet_c,minimum_exhaust_c=frost.minimum_exhaust_leaving_temperature_c,
        supply_m3_h=supply_m3_h,extract_m3_h=extract_m3_h,rho_kg_m3=rho_kg_m3,cp_kwh_kgk=cp_kwh_kgk,
        **(dict(minimum_outdoor_factor35=minimum_outdoor_factor35 if minimum_outdoor_factor35 is not None else 1.,
            actual_outdoor_factor38=actual_outdoor_factor38 if actual_outdoor_factor38 is not None else minimum_outdoor_factor35 if minimum_outdoor_factor35 is not None else 1.,
            outdoor_temperature_c=outdoor_c)if minimum_outdoor_factor35 is not None or ground_inlet else {}))


def hour(source,*,k,outdoor_c,before_temperature_c,before_x,return_temperature_c,return_x,
         supply_m3_h,extract_m3_h,extract_fan_electricity_kwh,rho_kg_m3,cp_kwh_kgk,required_upstream_c,_check_supply_moisture_phase=True,
         extract_adiabatic_cooling=None,upstream_supply_fan_air_heat_kwh=None,_include_temperature_partials=False,_minimum_outdoor_factor35=None,_include_recovery_air_path=False,
         _ground_preheater_before_fan_temperature_c=None,_actual_outdoor_factor38=None):
    if type(k)is not int or not 0<=k<8760:raise ValueError('ZZT potřebuje skutečnou hodinu.')
    nums=[outdoor_c,before_temperature_c,before_x,supply_m3_h,extract_m3_h,extract_fan_electricity_kwh,rho_kg_m3,cp_kwh_kgk,required_upstream_c]
    if any(type(v)not in (int,float)or not math.isfinite(v)for v in nums)or min(supply_m3_h,extract_m3_h,extract_fan_electricity_kwh,before_x)<0 or min(rho_kg_m3,cp_kwh_kgk)<=0:
        raise ValueError('ZZT potřebuje konečné skutečné stavy, průtoky a správné jednotky.')
    if extract_m3_h and (return_temperature_c is None or return_x is None or not all(math.isfinite(v)for v in [return_temperature_c,return_x])or return_x<0):
        raise ValueError('Nenulový odtah potřebuje skutečný vlastní vratný stav.')
    requirements=[];diagnostics=[];modular=normative_exhaust_boundary(source)
    original_before_frost_c=before_temperature_c;original_before_frost_x=before_x
    fan_heat=extract_fan_electricity_kwh*source.extract_upstream_fan_air_heat_fraction
    ce=rho_kg_m3*extract_m3_h*cp_kwh_kgk;cs=rho_kg_m3*supply_m3_h*cp_kwh_kgk
    eta_in=return_temperature_c+fan_heat/ce if ce else None
    correction_factors=operating_corrections(source,supply_m3_h=supply_m3_h,extract_m3_h=extract_m3_h,minimum_outdoor_factor35=_minimum_outdoor_factor35)
    fq=correction_factors['flow_ratio_correction41'];fv=correction_factors['velocity_correction42'];velocity=correction_factors['actual_face_velocity43_m_s']
    efficiency=source.nominal_temperature_effectiveness*fq*fv
    frost=source.frost_protection
    if _ground_preheater_before_fan_temperature_c is not None and frost.method!='INDIRECT_PREHEAT':
        raise ValueError('Společný zemní vstup musí patřit vlastnímu protimrazovému tělesu; nesmí změnit nepoužitou metodu.')
    preheater=None;preheater_request_partial=0.
    if frost.method=='INDIRECT_PREHEAT':
        preheater=prepare_frost_preheater(source,k=k,outdoor_c=outdoor_c,before_temperature_c=before_temperature_c,
            extract_inlet_c=eta_in,supply_m3_h=supply_m3_h,extract_m3_h=extract_m3_h,rho_kg_m3=rho_kg_m3,
            cp_kwh_kgk=cp_kwh_kgk,required_upstream_c=required_upstream_c,
            upstream_supply_fan_air_heat_kwh=upstream_supply_fan_air_heat_kwh,
            minimum_outdoor_factor35=_minimum_outdoor_factor35,
            actual_outdoor_factor38=_actual_outdoor_factor38,
            ground_preheater_before_fan_temperature_c=_ground_preheater_before_fan_temperature_c)
        before_temperature_c=preheater['numeric_after_preheater_temperature_c']
        if preheater['requested_useful_heat_kwh']>0 and preheater['actual_useful_heat_kwh']==preheater['requested_useful_heat_kwh']:
            preheater_request_partial=1.
        requirements.extend(preheater['requirements'])
    if frost.method=='DIRECT':
        if outdoor_c<frost.direct_lower_outdoor_limit_c:efficiency=frost.direct_effectiveness_at_minus15
        elif outdoor_c<frost.direct_upper_outdoor_limit_c:efficiency=frost.direct_effectiveness_at_minus7
    if not math.isfinite(efficiency)or not 0<=efficiency<=1:
        raise ValueError('Doložené opravy40–43 daly účinnost mimo pasivní oblast0–1; nelze ji potichu oříznout.')
    original_return_x=return_x;evaporator=None
    if extract_adiabatic_cooling is not None:
        if source.heat_recovery_control!='NO_CTRL'or frost.method!='source_documented_frost_free_domain'or not modular:
            raise ValueError('Odvodní51/52 potřebují vlastní plný NO_CTRL výměník bez námrazy a výslovnou M5 hranici.')
        if fan_heat and extract_adiabatic_cooling.temperature_symbols_interpretation=='printed51_distribution_state_no_upstream_extract_fan_heat':
            raise ValueError('Tištěná51 používá stav distribuce, nikoli neoznačený vstup po ohřevu horním ventilátorem.')
        evaporator=extract_adiabatic.hour(extract_adiabatic_cooling,k=k,before_extract_c=eta_in,before_extract_x=return_x,
            before_supply_c=before_temperature_c,recovery_efficiency=efficiency,supply_m3_h=supply_m3_h,
            extract_m3_h=extract_m3_h,rho_kg_m3=rho_kg_m3,cp_kwh_kgk=cp_kwh_kgk)
        eta_in=evaporator['actual_extract_after_temperature_c'];return_x=evaporator['actual_extract_after_humidity_ratio_kg_kg']
        requirements.extend(evaporator['requirements'])
    t=before_temperature_c;derivative=0.;equation='off_no_two_sided_flow';full_exchange=False;request_partial=0.
    if cs and ce:
        if frost.method=='source_documented_frost_free_domain'and not frost.minimum_outdoor_temperature_c<=outdoor_c<=frost.maximum_outdoor_temperature_c:
            requirements.append('recovery_outdoor_state_outside_documented_frost_free_domain')
        full=before_temperature_c+efficiency*(eta_in-before_temperature_c)
        if source.heat_recovery_control=='NO_CTRL':t=full;derivative=efficiency;equation='39a';full_exchange=True;request_partial=(1.-efficiency)*preheater_request_partial
        elif before_temperature_c<eta_in and before_temperature_c<required_upstream_c:
            limit=required_upstream_c;limit_derivative=0.;limit_request_partial=1.
            if frost.method=='INDIRECT_BYPASS':
                delta=max(0.,eta_in-frost.minimum_exhaust_leaving_temperature_c)
                if _minimum_outdoor_factor35 is None:
                    ratio48=(supply_m3_h/extract_m3_h if frost.indirect_limit_interpretation=='printed48c'else extract_m3_h/supply_m3_h)
                else:
                    printed_ratio=prescribed.frost_ratio47_48(supply_m3_h=supply_m3_h,extract_m3_h=extract_m3_h,minimum35=_minimum_outdoor_factor35)
                    ratio48=printed_ratio if frost.indirect_limit_interpretation=='printed48c'else 1./printed_ratio
                frost_limit=before_temperature_c+delta*ratio48
                if frost_limit<limit:limit=frost_limit;limit_derivative=ratio48 if delta else 0.;limit_request_partial=0.
            if full<=limit:t=full;derivative=efficiency;full_exchange=True;request_partial=(1.-efficiency)*preheater_request_partial
            else:t=limit;derivative=limit_derivative;request_partial=limit_request_partial
            equation='39b/48c'if frost.method=='INDIRECT_BYPASS'else '39b'
        elif before_temperature_c>eta_in and before_temperature_c>required_upstream_c:
            if full>=required_upstream_c:t=full;derivative=efficiency;full_exchange=True;request_partial=(1.-efficiency)*preheater_request_partial
            else:t=required_upstream_c;request_partial=1.
            equation='39c'
        else:equation='39d';request_partial=preheater_request_partial
    heat=cs*(t-before_temperature_c)
    exhaust=eta_in-heat/ce if ce else None
    if cs and ce and (t<min(before_temperature_c,eta_in)-1e-10 or t>max(before_temperature_c,eta_in)+1e-10 or exhaust<min(before_temperature_c,eta_in)-1e-10 or exhaust>max(before_temperature_c,eta_in)+1e-10):
        destination=(requirements if t<min(before_temperature_c,eta_in)-1e-10 or t>max(before_temperature_c,eta_in)+1e-10 else diagnostics if modular else requirements)
        destination.append('dry_recovery_exchange_outside_passive_stream_capacity')
    if ce:
        if exhaust<frost.minimum_exhaust_leaving_temperature_c-1e-10:
            (diagnostics if modular else requirements).append('recovery_exhaust_below_source_frost_limit')
        if modular and not -80<=exhaust<=80:
            diagnostics.append('dry_exhaust_projection_outside_saturation_correlation_domain')
        elif return_x>moisture.humidity_ratio(exhaust,100.,101325.)+1e-12:
            (diagnostics if modular else requirements).append('recovery_exhaust_condensation_or_ice_method_required')
    if _check_supply_moisture_phase and cs and before_x>moisture.humidity_ratio(t,100.,101325.)+1e-12:
        requirements.append('recovery_supply_condensation_or_ice_method_required')
    evaporative_heat=evaporator['signed_extract_sensible_change_kwh']if evaporator is not None else 0.
    residual=heat-(ce*(return_temperature_c-exhaust)+fan_heat+evaporative_heat if ce else 0.)
    result=dict(method=METHOD,equation=equation,source_nominal_temperature_effectiveness=source.nominal_temperature_effectiveness,
        actual_temperature_effectiveness=efficiency,flow_ratio_correction41=fq,velocity_correction42=fv,actual_face_velocity43_m_s=velocity,
        actual_return_temperature_c=return_temperature_c,actual_return_humidity_ratio_kg_kg=original_return_x,
        extract_before_recovery_temperature_c=eta_in,extract_upstream_fan_air_heat_kwh=fan_heat,
        selected_upstream_temperature_c=t,selected_upstream_humidity_ratio_kg_kg=before_x,
        extract_after_recovery_temperature_c=exhaust,extract_after_recovery_humidity_ratio_kg_kg=return_x,
        supply_temperature_derivative_by_extract_before_recovery=derivative,
        signed_recovered_sensible_heat_kwh=heat,signed_recovered_latent_heat_kwh=0.,signed_recovered_total_heat77_kwh=heat,
        additional_generation_energy_kwh=0.,water_transfer_kg_h=0.,heat_exchange_residual_kwh=residual,
        controlled39_or_indirect48_interpretation_review_required=source.controlled39_temperature_symbols is not None,
        indirect48c_interpretation=frost.indirect_limit_interpretation,
        no_flow_supply_state_is_not_attained=not supply_m3_h,requirements=requirements)
    if modular:
        result.update(exterior_exhaust_physics_claimed=False,
            exterior_boundary='Table4_prescribed_M5_ports_and_total_outgoing_water_no_attained_exterior_phase',
            exterior_exhaust_diagnostics=diagnostics,
            dry_reference_exhaust_temperature_c=exhaust,dry_reference_heat_exchange_residual_kwh=residual,
            normative_total_exhaust_water_ratio_kg_kg_dry=return_x,
            extract_after_recovery_temperature_c=None,extract_after_recovery_humidity_ratio_kg_kg=None,
            heat_exchange_residual_kwh=None)
    if preheater is not None:
        free_heat=heat;formal=math.fsum([heat,preheater['actual_useful_heat_kwh']])
        if _minimum_outdoor_factor35 is not None:
            # Preserve the unweighted producer quantity separately from the
            # actual factor-weighted generator heat. The caller computes77
            # from the same states, not by adding this source twice.
            formal=cs*(t-original_before_frost_c)
        # Literal77 is relative to ODA,pre BEFORE frost preheat. Physical
        # exhaust conservation above uses only the actual recovered heat.
        result.update(frost_preheater=preheater,actual_free_extract_recovery_sensible_heat_kwh=free_heat,
            signed_recovered_sensible_heat_kwh=formal,signed_recovered_total_heat77_kwh=formal,
            formal77_includes_frost_preheater_heat=True,frost_preheater_electricity90_kwh=preheater['electricity90_kwh'])
        dfp=preheater['derivative_by_actual_extract_inlet_k_k']
        # Current controlled39b/c full-exchange branch, clipped target or
        # complete bypass; chain actual47b through the before-HR state.
        if equation=='39d':derivative=dfp
        elif full_exchange:derivative=efficiency+(1.-efficiency)*dfp
        result['supply_temperature_derivative_by_extract_before_recovery']=derivative
    if evaporator is not None:
        result.update(extract_adiabatic_cooling=evaporator,
            extract_before_recovery_humidity_ratio_kg_kg=return_x,
            supply_temperature_derivative_by_extract_before_recovery=derivative*evaporator['derivative_by_before_extract_temperature'],
            recovery_sensible_budget_includes_same_extract_evaporation_once=True)
    if _minimum_outdoor_factor35 is not None:
        result.update(minimum_outdoor_factor35_used_in41_43=_minimum_outdoor_factor35,
            flow_ratio_argument41=correction_factors['flow_ratio_argument41'],same_owned35_factor_in_core41_43=True,
            quantity_reference_before_recovery_temperature_c=original_before_frost_c,
            quantity_reference_before_recovery_humidity_ratio_kg_kg=original_before_frost_x,
            quantity_reference_after_frost_preheat_temperature_c=before_temperature_c)
    if _include_recovery_air_path:
        if not (cs and ce):path_fraction=0.
        elif source.heat_recovery_control=='NO_CTRL'or full_exchange:path_fraction=1.
        elif equation=='39d':path_fraction=0.
        else:
            difference=efficiency*(eta_in-before_temperature_c)
            if not difference:raise ValueError('Řízená výrobková45b nemá konečný vlastní argument skutečného obtoku.')
            path_fraction=(t-before_temperature_c)/difference
        if not math.isfinite(path_fraction)or not 0<=path_fraction<=1:
            raise ValueError('Skutečný obtok39 je mimo doložený fyzikální výrobkový obor0–1.')
        result['actual_recovery_air_path_fraction']=path_fraction
        result['air_path_fraction_from_same_selected39_branch_not_eta_x_guess']=True
    if _include_temperature_partials:
        result['temperature_partials']=dict(return_at_fixed_core_request=result['supply_temperature_derivative_by_extract_before_recovery'],
            core_request_at_fixed_return=request_partial,preheater_request_at_fixed_return=preheater_request_partial,
            partials_are_for_same_selected_branch=True)
    if source.extract_downstream_fan_air_heat_fraction is not None:
        down_heat=extract_fan_electricity_kwh*source.extract_downstream_fan_air_heat_fraction
        if not ce and down_heat:
            raise ValueError('Bez odpadního proudu nelze předat nenulové teplo ventilátoru do jeho vzduchu.')
        fan_out=exhaust+down_heat/ce if ce else None
        if fan_out is not None and not math.isfinite(fan_out):raise ValueError('Výstup odvodního ventilátoru není numericky reprezentovatelný.')
        error=math.fsum([heat,ce*(fan_out-return_temperature_c),-fan_heat,-down_heat,-evaporative_heat])if ce else 0.
        budget=256*math.ulp(max(1.,abs(heat),abs(fan_heat),abs(down_heat)))
        if not math.isfinite(error)or abs(error)>budget:raise ArithmeticError('Neuzavřená citelná bilance ZZT a téhož odvodního ventilátoru.')
        result.update(extract_downstream_fan_air_heat_kwh=down_heat,
            extract_after_downstream_fan_temperature_c=fan_out if not modular else None,
            downstream_extract_fan_heat_not_recovered_into_supply=True,
            downstream_extract_fan_is_same_existing_extract_fan=True,
            downstream_extract_fan_sensible_balance_residual_kwh=error if not modular else None,
            downstream_extract_fan_roundoff_budget_kwh=budget)
        if modular:
            result.update(dry_reference_exhaust_after_downstream_fan_temperature_c=fan_out,
                dry_reference_downstream_extract_fan_sensible_balance_residual_kwh=error)
    return result
