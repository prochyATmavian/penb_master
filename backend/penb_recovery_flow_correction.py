"""Prescribed M5 recovery leakage corrections, not measured purge paths.

Primary: EN16798-5-1:2020 printed35/38/55,25/26,35–38 and TableB5.
In particular B5's1.02 outdoor factor is retained as printed. No physical
0..1 clipping, invented microscopic air path or whole exhaust proof.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_prescribed_recirculation as rca

METHOD='EN16798-source-owned-M5-HR-correction25-26-35-38-v1'
Factor=Annotated[Number,Field(ge=1,le=10)]
OutdoorFactor=Annotated[Number,Field(gt=0,le=2)]
YearFactor=Factor | Annotated[list[Factor],Field(min_length=8760,max_length=8760)]
YearOutdoor=OutdoorFactor | Annotated[list[OutdoorFactor],Field(min_length=8760,max_length=8760)]
RecoveryType=Literal['PLATE','ROT_NH','ROT_HYG','ROT_SORP','PUMP_CIRC','OTHER']
Layout=Literal['UP_HR','DOWN_HR']


class TableB5(Model):
    selection:Literal['printed_current_B5_default']
    source_basis:Basis


class Product(Model):
    selection:Literal['documented_product_correction_factors']
    source_basis:Basis
    supply_recovery_leakage_factor:YearFactor
    extract_recovery_leakage_factor:YearFactor
    outdoor_factor_after_recovery:YearOutdoor
    operating_domain_basis:Basis


class Source(Model):
    method:Literal['EN16798-source-owned-M5-HR-correction25-26-35-38-v1']
    source_basis:Basis
    recovery_type:RecoveryType
    SUP_FAN_LOC:Layout
    ETA_FAN_LOC:Layout
    coefficients:Annotated[TableB5 | Product,Field(discriminator='selection')]
    recirculation_boundary:Literal['no_intentional_recirculation_printed35c',
        'intentional_recirculation_printed35a_b_standardized_M5_ports']
    recirculation:rca.Control | None=Field(default=None,exclude_if=lambda v:v is None)
    module_boundary:Literal['standardized_Table4_M5_cut_not_measured_crossleak_carryover_purge_paths']
    boundary_basis:Basis
    controlled_temperature_interpretation:Literal['printed34_full_capability_post36b_to39_inverse35c_actual_attainment_source_review_required',
        'printed34_39_request_and36b_38_attained_mixture'] | None=Field(default=None,exclude_if=lambda v:v is None)
    controlled_temperature_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    adiabatic50_interpretation:Literal['printed50_limit_separate_from_actual51_52_attainment_no_free_cold'] | None=Field(default=None,exclude_if=lambda v:v is None)
    adiabatic50_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def own_default(self):
        if (self.recirculation is not None)!=(self.recirculation_boundary=='intentional_recirculation_printed35a_b_standardized_M5_ports'):
            raise ValueError('35a/b vyžaduje vlastní recirkulační porty; bez nich patří zdroj do35c.')
        if self.controlled_temperature_interpretation is not None and (
                (self.controlled_temperature_interpretation==rca.CONTROL)!=(self.recirculation is not None)):
            raise ValueError('Řízená35a/b a původní35c mají odlišný převod34/39; nelze zaměnit jejich zdroje.')
        if self.recovery_type=='OTHER'and self.coefficients.selection=='printed_current_B5_default':
            raise ValueError('B.5 neposkytuje výchozí koeficient OTHER; je nutný vlastní výrobkový podklad.')
        if (self.controlled_temperature_interpretation is None)!=(self.controlled_temperature_basis is None)or(self.adiabatic50_interpretation is None)!=(self.adiabatic50_basis is None):
            raise ValueError('Vlastní výklady34/36b a dosažené50 potřebují každý svůj skutečný podklad.')
        return self


def at(value,k):return value[k]if isinstance(value,list)else value


def factors(source,k):
    if type(k)is not int or not 0<=k<8760:raise ValueError('25/26 potřebují skutečnou hodinu0–8759.')
    c=source.coefficients
    if c.selection=='documented_product_correction_factors':
        values=(at(c.supply_recovery_leakage_factor,k),at(c.extract_recovery_leakage_factor,k),at(c.outdoor_factor_after_recovery,k))
    elif source.recovery_type=='PLATE':values=(1.02,1.02,1.02)
    elif source.recovery_type=='PUMP_CIRC':values=(1.,1.,1.)
    elif source.recovery_type in('ROT_NH','ROT_HYG','ROT_SORP'):
        values={('UP_HR','UP_HR'):(1.04,1.,1.),('UP_HR','DOWN_HR'):(1.10,1.10,1.),
            ('DOWN_HR','UP_HR'):(1.10,1.10,.909),('DOWN_HR','DOWN_HR'):(1.02,1.,.98)}[source.SUP_FAN_LOC,source.ETA_FAN_LOC]
    else:raise ValueError('B.5 neposkytuje výchozí koeficient OTHER; je nutný vlastní výrobkový podklad.')
    sup,eta,outdoor=values
    minimum=rca.minimum(source.recirculation,k,outdoor)if source.recirculation is not None else outdoor
    return dict(supply_recovery_leakage_factor=sup,extract_recovery_leakage_factor=eta,
        outdoor_factor_after_recovery=outdoor,minimum_outdoor_factor35c=minimum,
        **(dict(minimum_outdoor_equation='35b'if source.recirculation.control=='FIX'else '35a')if source.recirculation is not None else {}),
        supply_multiplier25=(1.-minimum)+minimum*sup,
        extract_multiplier26=(1.-minimum)+minimum*eta,
        outdoor_factor_is_preserved_normative_coefficient_not_physical_probability=True)


def flows(source,*,k,supply_distribution_m3_h,extract_distribution_m3_h,
          supply_AHU_casing_correction=1.,extract_AHU_casing_correction=1.):
    nums=(supply_distribution_m3_h,extract_distribution_m3_h,supply_AHU_casing_correction,extract_AHU_casing_correction)
    if not all(type(v)in(int,float)and math.isfinite(v)for v in nums)or min(nums[:2])<0 or min(nums[2:])<1:
        raise ValueError('25/26 potřebují vlastní skutečné distribuce a samostatné AHU korekce.')
    f=factors(source,k);qs=supply_AHU_casing_correction*f['supply_multiplier25']*supply_distribution_m3_h
    qe=extract_AHU_casing_correction*f['extract_multiplier26']*extract_distribution_m3_h
    if not math.isfinite(qs)or not math.isfinite(qe):raise ValueError('25/26 překročily konečný číselný rozsah.')
    return dict(method=METHOD,**f,supply_fan25_m3_h=qs,extract_fan26_m3_h=qe,
        supply_HR_standardized_surplus_m3_h=qs-supply_AHU_casing_correction*supply_distribution_m3_h,
        extract_HR_standardized_surplus_m3_h=qe-extract_AHU_casing_correction*extract_distribution_m3_h,
        existing_AHU_casing_correction_not_applied_twice=True,whole_physical_internal_paths_claimed=False)


def required_HR34(source,*,k,before_recovery_c,extract_HR_inlet_c,full_temperature_effectiveness,required_AHU_supply_c):
    """Literal34b-e and own local return derivative before core modulation.

    Own full-effectiveness interpretation is explicit. This is not a second
    coil input or a fictitious external NO_CTRL temperature requirement.
    """
    values=(before_recovery_c,extract_HR_inlet_c,full_temperature_effectiveness)
    if not all(type(v)in(int,float)and math.isfinite(v)for v in values)or not 0<=full_temperature_effectiveness<=1:
        raise ValueError('34 potřebuje konečný vstup, vlastní odvod a doloženou plnou účinnost jádra.')
    if required_AHU_supply_c is not None and(type(required_AHU_supply_c)not in(int,float)or not math.isfinite(required_AHU_supply_c)):
        raise ValueError('Vnější AHU požadavek34 musí být konečný, nebo skutečně nepřítomný.')
    f=factors(source,k)['minimum_outdoor_factor35c'];eta=full_temperature_effectiveness
    slope=1.-(1.-eta)*f;full=slope*extract_HR_inlet_c+f*(1.-eta)*before_recovery_c
    if source.recirculation is not None and source.recirculation.control=='FIX'and required_AHU_supply_c is not None:
        if not f:raise ValueError('Nulové jádro musí obejít singularitu34a před voláním regulátoru.')
        t=(required_AHU_supply_c-(1.-f)*extract_HR_inlet_c)/f
        derivative=-(1.-f)/f;eq='34a'
    elif required_AHU_supply_c is None:t=full;derivative=slope;eq='34b'
    elif before_recovery_c<extract_HR_inlet_c and before_recovery_c<required_AHU_supply_c:
        t=min(required_AHU_supply_c,full);derivative=slope if full<=required_AHU_supply_c else 0.;eq='34c'
    elif before_recovery_c>extract_HR_inlet_c and before_recovery_c>required_AHU_supply_c:
        t=max(required_AHU_supply_c,full);derivative=slope if full>=required_AHU_supply_c else 0.;eq='34d'
    else:t=before_recovery_c;derivative=0.;eq='34e'
    if not math.isfinite(t)or not math.isfinite(derivative):raise ValueError('34 překročila konečný číselný rozsah.')
    return dict(method=METHOD,equation=eq,required_HR_supply_temperature_c=t,
        required_HR_derivative_by_return=derivative,full_temperature_effectiveness_before_modulation=eta,
        full_post_correction_capability_temperature_c=full,
        external_AHU_temperature_request_present=required_AHU_supply_c is not None,
        full_before_modulation_interpretation_review_required=True,
        discarded_capability_probe_is_not_second_energy_input=True)


def raw_core_request36b(source,*,k,post34_c,post34_derivative_by_return,extract_HR_inlet_c):
    """Own36b post-state target transformed to the actual39 controller port."""
    values=(post34_c,post34_derivative_by_return,extract_HR_inlet_c)
    if not all(type(v)in(int,float)and math.isfinite(v)for v in values):raise ValueError('Převod36b potřebuje vlastní konečný požadavek34 a skutečný odvod.')
    if source.recirculation is not None:
        return dict(raw_core39_temperature_request_c=post34_c,
            raw_core39_request_derivative_by_return=post34_derivative_by_return,
            core39_receives_printed34_request_not_second_inverse35=True)
    f=factors(source,k)['minimum_outdoor_factor35c']
    raw=(post34_c-(1.-f)*extract_HR_inlet_c)/f
    derivative=(post34_derivative_by_return-(1.-f))/f
    if not math.isfinite(raw)or not math.isfinite(derivative):raise ValueError('Vlastní převod36b/39 překročil konečný číselný rozsah.')
    return dict(raw_core39_temperature_request_c=raw,raw_core39_request_derivative_by_return=derivative,
        post36b_to_core39_inverse_mixing_interpretation_review_required=True)


def attained_controlled36(source,*,k,core_supply_c,core_supply_x,extract_HR_inlet_c,extract_distribution_x,
                          actual_core_derivative_by_return,required_post34_c,required_post34_derivative_by_return):
    r=state(source,k=k,core_supply_c=core_supply_c,core_supply_x=core_supply_x,
        extract_HR_inlet_c=extract_HR_inlet_c,extract_distribution_x=extract_distribution_x,
        core_temperature_derivative_by_return=actual_core_derivative_by_return,HR_controlled=True,
        required_HR_supply_c=required_post34_c,required_HR_derivative_by_return=required_post34_derivative_by_return)
    f=r['actual_normative_outdoor_factor38']
    actual=(1.-f)*extract_HR_inlet_c+f*core_supply_c
    r.update(temperature_equation='36b_requested_and_36_38_actual_source_attainment',
        formal_required_post36b_temperature_c=required_post34_c,
        actual_post36_temperature_residual_from_request_k=actual-required_post34_c,
        selected_upstream_temperature_c=actual,
        supply_temperature_derivative_by_distribution_return=(1.-f)+f*actual_core_derivative_by_return,
        intermediate_target_is_not_free_generator_energy=True)
    if source.recirculation is not None:
        fac=factors(source,k)
        r.update(rca.attained(minimum=fac['minimum_outdoor_factor35c'],upper=fac['outdoor_factor_after_recovery'],
            core_c=core_supply_c,return_c=extract_HR_inlet_c,request_c=required_post34_c,
            core_derivative=actual_core_derivative_by_return,request_derivative=required_post34_derivative_by_return))
        r['selected_upstream_humidity_ratio_kg_kg']=(1.-r['actual_normative_outdoor_factor38'])*extract_distribution_x+r['actual_normative_outdoor_factor38']*core_supply_x
        r['standardized_internal_water_cut_per_kg_dry_air']=r['selected_upstream_humidity_ratio_kg_kg']-core_supply_x
    return r


def attained_adiabatic50(source,*,k,core_supply_c,core_supply_x,extract_HR_inlet_c,extract_distribution_x,
                        actual_core_derivative_by_return,required_AHU_supply_c):
    r=state(source,k=k,core_supply_c=core_supply_c,core_supply_x=core_supply_x,
        extract_HR_inlet_c=extract_HR_inlet_c,extract_distribution_x=extract_distribution_x,
        core_temperature_derivative_by_return=actual_core_derivative_by_return,
        adiabatic_cooling_active=True,required_AHU_supply_c=required_AHU_supply_c)
    formal=r['selected_upstream_temperature_c']
    r.update(temperature_equation='50_formal_limit_and_actual51_52_attainment',formal_post50_limit_temperature_c=formal,
        unserved_free_cooling50_temperature_k=max(core_supply_c-formal,0.),
        selected_upstream_temperature_c=core_supply_c,
        supply_temperature_derivative_by_distribution_return=actual_core_derivative_by_return,
        residual50_must_be_served_by_real_downstream_coil_not_free_cold=True)
    return r


def state(source,*,k,core_supply_c,core_supply_x,extract_HR_inlet_c,extract_distribution_x,
          core_temperature_derivative_by_return,HR_controlled=False,required_HR_supply_c=None,
          required_HR_derivative_by_return=None,adiabatic_cooling_active=False,required_AHU_supply_c=None,
          two_sided_recovery_active=True):
    """Literal36/37/38 and50 ports; no physical-probability reinterpretation.

    A controlled caller owns34 and its derivative. None external request
    under actual NO_CTRL is an unbounded50 limit, explicitly reported.
    """
    if not two_sided_recovery_active:
        if not all(type(v)in(int,float)and math.isfinite(v)for v in (core_supply_c,core_supply_x))or core_supply_x<0:
            raise ValueError('Neaktivní jádro potřebuje konečný nezměněný číselný vstup, nikoli domyšlený vratný stav.')
        return dict(method=METHOD,temperature_equation='no_two_sided_recovery_core_passthrough',moisture_equation='no_return_mixing_state_inferred',
            outdoor_equation='35c_coefficient_without_mixing_state',selected_upstream_temperature_c=core_supply_c,
            selected_upstream_humidity_ratio_kg_kg=core_supply_x,actual_normative_outdoor_factor38=factors(source,k)['minimum_outdoor_factor35c']if source.recirculation is not None else factors(source,k)['outdoor_factor_after_recovery'],
            supply_temperature_derivative_by_distribution_return=0.,no_external_NOCTRL_bound50_is_invented=False,
            standardized_internal_water_cut_per_kg_dry_air=0.,whole_physical_internal_paths_claimed=False,
            no_two_sided_recovery_mixing_state_not_attained=True,requirements=[])
    values=(core_supply_c,core_supply_x,extract_HR_inlet_c,extract_distribution_x,core_temperature_derivative_by_return)
    if not all(type(v)in(int,float)and math.isfinite(v)for v in values)or min(core_supply_x,extract_distribution_x)<0:
        raise ValueError('36–38 potřebují konečné vlastní stavy stejného jádra a odvodu.')
    f=factors(source,k);minimum=f['minimum_outdoor_factor35c'];upper=f['outdoor_factor_after_recovery']
    if source.recirculation is not None and minimum==0.:
        return dict(method=METHOD,temperature_equation='zero_outdoor_core_return_only',moisture_equation='37_zero_outdoor',
            outdoor_equation='35_zero_core_guard_before_singular34a_41_47',selected_upstream_temperature_c=extract_HR_inlet_c,
            selected_upstream_humidity_ratio_kg_kg=extract_distribution_x,actual_normative_outdoor_factor38=0.,
            supply_temperature_derivative_by_distribution_return=1.,no_external_NOCTRL_bound50_is_invented=False,
            standardized_internal_water_cut_per_kg_dry_air=extract_distribution_x-core_supply_x,
            whole_physical_internal_paths_claimed=False,requirements=[])
    if adiabatic_cooling_active:
        t=min(required_AHU_supply_c,core_supply_c)if required_AHU_supply_c is not None else core_supply_c
        derivative=core_temperature_derivative_by_return if required_AHU_supply_c is None or core_supply_c<=required_AHU_supply_c else 0.
        eq='50';outdoor=upper
    elif HR_controlled:
        if required_HR_supply_c is None or required_HR_derivative_by_return is None or not all(math.isfinite(v)for v in (required_HR_supply_c,required_HR_derivative_by_return)):
            raise ValueError('Řízená36b potřebuje vlastní skutečně vypočtenou34 i její teplotní vazbu, ne domyšlený setpoint.')
        t=required_HR_supply_c;derivative=required_HR_derivative_by_return;eq='36b'
        outdoor=minimum if core_supply_c==extract_HR_inlet_c else max(minimum,min(upper,(t-extract_HR_inlet_c)/(core_supply_c-extract_HR_inlet_c)))
    else:
        t=(1.-minimum)*extract_HR_inlet_c+minimum*core_supply_c
        derivative=(1.-minimum)+minimum*core_temperature_derivative_by_return;eq='36a'
        outdoor=minimum if core_supply_c==extract_HR_inlet_c else max(minimum,min(upper,(t-extract_HR_inlet_c)/(core_supply_c-extract_HR_inlet_c)))
    x=(1.-outdoor)*extract_distribution_x+outdoor*core_supply_x
    if not math.isfinite(t)or not math.isfinite(x)or not math.isfinite(derivative):raise ValueError('36–38 překročily konečný číselný rozsah.')
    return dict(method=METHOD,temperature_equation=eq,moisture_equation='37',outdoor_equation='38a'if core_supply_c==extract_HR_inlet_c else '38b',
        selected_upstream_temperature_c=t,selected_upstream_humidity_ratio_kg_kg=x,actual_normative_outdoor_factor38=outdoor,
        supply_temperature_derivative_by_distribution_return=derivative,
        no_external_NOCTRL_bound50_is_invented=adiabatic_cooling_active and required_AHU_supply_c is None,
        standardized_internal_water_cut_per_kg_dry_air=x-core_supply_x,
        whole_physical_internal_paths_claimed=False,
        requirements=['normative_recovery_correction_negative_humidity_domain']if x<0 else [])
