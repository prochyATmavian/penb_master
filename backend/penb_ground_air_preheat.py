"""Own ground-air exchanger, EN16798-5-1 AnnexC and source bypass.

This is not floor/basement soilISO13370. PrintedC5 and documented inner-
area U are explicit different source choices; no silent dimensional fix.
"""
import calendar,math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='EN16798-5-1-source-owned-ground-air-AnnexC-v1'
Positive=Annotated[Number,Field(gt=0,le=1e9)]
U=Annotated[Number,Field(ge=0,le=1e6)]


class Source(Model):
    method:Literal['EN16798-5-1-source-owned-ground-air-AnnexC-v1']
    source_basis:Basis
    soil_conductivity_w_mk:Positive
    soil_density_kg_m3:Positive
    soil_capacity_j_kgk:Positive
    burial_depth_m:Annotated[Number,Field(ge=0,le=1000)]
    soil_basis:Basis
    pipe_inner_diameter_m:Annotated[Number,Field(gt=0,le=100)]
    pipe_outer_diameter_m:Annotated[Number,Field(gt=0,le=100)]
    pipe_length_m:Annotated[Number,Field(gt=0,le=1e6)]
    identical_parallel_pipes:Annotated[int,Field(strict=True,ge=1,le=1000)]
    geometry_basis:Basis
    phase_method:Literal['source_declared_minimum_month_time','unique_minimum_month_C1_default_table']
    minimum_month_time_h:Annotated[Number,Field(ge=0,lt=8760)] | None=Field(default=None,exclude_if=lambda v:v is None)
    phase_basis:Basis
    heat_transmittance_method:Literal['printed_C5_numeric_expression_dimensional_review_required','documented_inner_area_U_W_m2K']
    pipe_conductivity_w_mk:Positive | None=Field(default=None,exclude_if=lambda v:v is None)
    documented_inner_area_U_w_m2k:U | Annotated[list[U],Field(min_length=8760,max_length=8760)] | None=Field(default=None,exclude_if=lambda v:v is None)
    transmittance_basis:Basis
    mean_air_temperature_method:Literal['outside_air_temperature_C6_allowed_simplification']
    ground_preheat_control:Literal['NO_CTRL','BYPASS']
    control_basis:Basis
    bypass_state_interpretation:Literal['source_declared_full_flow_C1_performance_then_explicit_dry_mass_bypass_mixing']
    bypass_state_basis:Basis
    maximum_outlet_relative_humidity_percent:Annotated[Number,Field(gt=0,le=100)]
    humidity_limit_basis:Basis
    atmospheric_pressure_pa:Literal[101325]
    atmospheric_pressure_basis:Basis
    exchanger_pressure_accounting:Literal['already_in_source_owned_whole_system_fan_pressure_or_SFP_not_second_electricity']
    pressure_accounting_basis:Basis

    @model_validator(mode='after')
    def own_inputs(self):
        if self.pipe_outer_diameter_m<self.pipe_inner_diameter_m:raise ValueError('Vnější průměr zemního potrubí nesmí být menší než vnitřní.')
        if (self.phase_method=='source_declared_minimum_month_time')!=(self.minimum_month_time_h is not None):raise ValueError('Časové posunutí potřebuje vlastní zdroj nebo jednoznačný měsíc z tabulkyC.1.')
        literal=self.heat_transmittance_method=='printed_C5_numeric_expression_dimensional_review_required'
        if literal!=(self.pipe_conductivity_w_mk is not None)or literal==(self.documented_inner_area_U_w_m2k is not None):raise ValueError('Zemní výměník potřebuje právě jednu vlastní metoduU; tištěnáC5 se nesmí potichu opravit ani míchat s doloženýmU.')
        return self


def climate(source,hours):
    if len(hours)!=8760:raise ValueError('Zemní výměník potřebuje stejný úplný8760hodinový rok.')
    monthly=[];index=0
    for m in range(1,13):
        count=calendar.monthrange(2001,m)[1]*24;part=hours[index:index+count]
        if any(h.month!=m or h.hour_ending!=i%24+1 for i,h in enumerate(part)):raise ValueError('Zemní výměník potřebuje stejný místní normový kalendář bez letního času.')
        monthly.append(math.fsum(h.temperature_c for h in part)/count);index+=count
    mean=math.fsum(h.temperature_c for h in hours)/8760.;maximum=max(monthly)
    if source.phase_method=='source_declared_minimum_month_time':tmin=source.minimum_month_time_h
    else:
        minima=[i+1 for i,t in enumerate(monthly)if t==min(monthly)]
        defaults={1:350.,2:1100.,3:1800.,11:7650.,12:8400.}
        if len(minima)!=1 or minima[0]not in defaults:raise ValueError('Nejednoznačné nebo tabulkouC.1 nepokryté minimum potřebuje vlastní zdroj časového posunutí, nikoli odhad.')
        tmin=defaults[minima[0]]
    xi=source.burial_depth_m*math.sqrt(math.pi*source.soil_density_kg_m3*source.soil_capacity_j_kgk/(source.soil_conductivity_w_mk*8760*3600))
    return dict(annual_outdoor_mean_c=mean,monthly_outdoor_means_c=monthly,maximum_monthly_outdoor_mean_c=maximum,
        minimum_month_time_h=tmin,soil_depth_damping_xi=xi,phase_radians=math.pi*(2*tmin/8760+1))


def hour(source,stats,*,k,outdoor_c,outdoor_x,actual_whole_unit_flow_m3_h,rho_kg_m3,cp_kwh_kgk,required_upstream_temperature_c):
    if type(k)is not int or not 0<=k<8760:raise ValueError('Zemní výměník potřebuje vlastní hodinu0–8759.')
    values=[outdoor_c,outdoor_x,actual_whole_unit_flow_m3_h,rho_kg_m3,cp_kwh_kgk,required_upstream_temperature_c]
    if any(type(v)not in (int,float)or not math.isfinite(v)for v in values)or min(outdoor_x,actual_whole_unit_flow_m3_h)<0 or min(rho_kg_m3,cp_kwh_kgk)<=0:raise ValueError('Zemní výměník potřebuje konečné skutečné vzduchové operandy.')
    q=actual_whole_unit_flow_m3_h;xi=stats['soil_depth_damping_xi']
    tg=stats['annual_outdoor_mean_c']+(stats['maximum_monthly_outdoor_mean_c']-stats['annual_outdoor_mean_c'])*math.exp(-xi)*math.cos(2*math.pi*k/8760-xi-stats['phase_radians'])
    di=source.pipe_inner_diameter_m;do=source.pipe_outer_diameter_m
    area=source.identical_parallel_pipes*math.pi*di*source.pipe_length_m
    velocity=q/3600/(source.identical_parallel_pipes*math.pi*di**2/4)
    hi=(4.13+.23*outdoor_c/100-.0077*(outdoor_c/100)**2)*velocity**.75/di**.25
    if source.documented_inner_area_U_w_m2k is not None:
        u=source.documented_inner_area_U_w_m2k;u=u[k]if isinstance(u,list)else u
    else:u=1/(math.log(do/di)/(2*math.pi*source.pipe_conductivity_w_mk)+1/hi)if hi else 0.
    capacity=rho_kg_m3*q*cp_kwh_kgk
    full=outdoor_c+(tg-outdoor_c)*(-math.expm1(-(u*area/1000)/capacity))if capacity else outdoor_c
    selected=full
    if source.ground_preheat_control=='BYPASS':
        selected=min(required_upstream_temperature_c,full)if required_upstream_temperature_c>outdoor_c else max(required_upstream_temperature_c,full)
    fraction=(selected-outdoor_c)/(full-outdoor_c)if full!=outdoor_c else 1.
    if not -1e-12<=fraction<=1+1e-12:raise ArithmeticError('Předepsaná regulace zemního výměníku nevytvořila fyzický bypass.')
    if not -80<=full<=80:raise ValueError('Stav zemního výměníku je mimo teplotní oblast používaného vzduchového/kapalného modelu.')
    psat=611.2*math.exp(17.62*full/(243.12+full));pp=psat*source.maximum_outlet_relative_humidity_percent/100
    if pp>=source.atmospheric_pressure_pa:raise ValueError('Stav zemního výměníku je mimo platnou oblastC8–C10.')
    full_x=min(outdoor_x,.622*pp/(source.atmospheric_pressure_pa-pp))
    selected_x=outdoor_x+fraction*(full_x-outdoor_x)if q else outdoor_x
    drain=rho_kg_m3*q*(outdoor_x-selected_x)
    heat=capacity*(selected-outdoor_c)
    requirements=[]
    if drain>0 and full<0:requirements.append('ground_exchanger_frozen_condensate_method_required')
    if not all(math.isfinite(v)for v in [tg,area,velocity,hi,u,full,selected,selected_x,drain,heat]):raise ValueError('Zemní výměník překročil konečný numerický rozsah.')
    return dict(method=METHOD,hour_of_year=k+1,actual_whole_unit_flow_m3_h=q,ground_temperature_c=tg,inner_surface_area_m2=area,
        velocity_m_s=velocity,inside_convection_w_m2k=hi,inner_area_U_w_m2k=u,
        full_exchanger_temperature_c=full,full_exchanger_humidity_ratio_kg_kg=full_x,
        selected_upstream_temperature_c=selected,selected_upstream_humidity_ratio_kg_kg=selected_x,
        selected_exchanger_air_fraction=fraction,bypass_fraction=1-fraction,actual_condensate_drain_kg_h=drain,
        signed_sensible_ground_heat_kwh=heat,source_treatment_water_not_generated_steam=True,
        pipe_C5_dimensional_interpretation_review_required=source.heat_transmittance_method=='printed_C5_numeric_expression_dimensional_review_required',
        bypass_humidity_is_explicit_source_mass_mixing_not_unstated_CSN_corrigendum=True,
        fan_pressure_already_owned_no_second_electricity=True,no_flow_outlet_state_not_attained=q==0.,requirements=requirements)
