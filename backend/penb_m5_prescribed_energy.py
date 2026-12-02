"""Printed M5 intensive states -> prescribed energy quantities.

Source: current EN16798-5-1 printed40 (47/48),45 (76/77/79) and47
(88/90). These quantities are not additional room gains or purchases.
The no-intentional-RCA caller owns both minimum35 and actual38; this
module never infers microscopic purge paths or an exterior phase state.
"""
import math
from .penb_humidity_path import AHU_EVAPORATION_KWH_KG


def finite(*values):
    if any(type(v)not in(int,float)or not math.isfinite(v)for v in values):
        raise ValueError('Normové množství M5 potřebuje vlastní konečné číselné operandy.')


def capacity(rho,cp,flow,factor):
    finite(rho,cp,flow,factor)
    if min(rho,cp)<=0 or min(flow,factor)<0:raise ValueError('Normové množství M5 potřebuje kladnou hustotu/kapacitu a nezáporný činitel i průtok.')
    mass=rho*flow*factor;heat=mass*cp
    if not math.isfinite(heat)or not math.isfinite(mass)or(flow and factor and(not mass or not heat)):
        raise ValueError('Kladný normový proud M5 nemá reprezentovatelnou hmotnost nebo tepelnou kapacitu.')
    return mass,heat


def frost_ratio47_48(*,supply_m3_h,extract_m3_h,minimum35):
    finite(supply_m3_h,extract_m3_h,minimum35)
    if min(supply_m3_h,extract_m3_h)<0 or minimum35<=0:raise ValueError('47/48 potřebují nezáporné proudy a vlastní kladný35.')
    if not supply_m3_h or not extract_m3_h:return None
    denominator=extract_m3_h-supply_m3_h*(1.-minimum35)
    numerator=supply_m3_h*minimum35
    if denominator<=0 or not numerator or not math.isfinite(denominator)or not math.isfinite(numerator):
        raise ValueError('47/48 nemají kladný reprezentovatelný vlastní odvodní jmenovatel; bez oříznutí nebo ideálního tepla.')
    result=numerator/denominator
    if not math.isfinite(result):raise ValueError('Poměr47/48 překročil konečný číselný rozsah.')
    return result


def recovery77(*,rho,cp,supply_m3_h,actual38,before_temperature_c,after_temperature_c,before_x,after_x):
    finite(before_temperature_c,after_temperature_c,before_x,after_x)
    if min(before_x,after_x)<0:raise ValueError('77 potřebuje skutečné nezáporné vlhkosti, nikoli oříznutý záporný stav.')
    mass,cap=capacity(rho,cp,supply_m3_h,actual38)
    sensible=cap*(after_temperature_c-before_temperature_c);water=mass*(after_x-before_x)
    latent=AHU_EVAPORATION_KWH_KG*water;total=math.fsum([sensible,latent])
    finite(sensible,water,latent,total)
    return dict(equation='77',actual_outdoor_factor38=actual38,prescribed_recovery_air_volume_m3=supply_m3_h*actual38,
        air_density_kg_m3=rho,air_capacity_kwh_kgk=cp,
        volume_temperature_difference_m3_k=supply_m3_h*actual38*(after_temperature_c-before_temperature_c),
        volume_humidity_difference_m3=supply_m3_h*actual38*(after_x-before_x),
        signed_recovered_sensible_heat_kwh=sensible,signed_recovered_latent_heat_kwh=latent,
        signed_recovered_total_heat77_kwh=total,signed_recovered_water_kg=water,
        not_extra_M2_or_M3_heat=True,base_producer_quantities_are_separate=True)


def upstream76_or90(*,rho,cp,supply_m3_h,actual38,outdoor_c,upstream_c,equation):
    if equation not in('76','90a'):raise ValueError('Neznámá normová přenosová rovnice M5.')
    finite(outdoor_c,upstream_c);_,cap=capacity(rho,cp,supply_m3_h,actual38)
    heat=cap*(upstream_c-outdoor_c);finite(heat)
    return dict(equation=equation,actual_outdoor_factor38=actual38,signed_prescribed_energy_kwh=heat,
        not_an_additional_generator_input=True,physical_source_input_must_remain_separately_owned=True)


def recirculation79(*,installed,rho,cp,extract_m3_h,actual38,extract_inlet_c,outdoor_c):
    if type(installed)is not bool:raise ValueError('79 potřebuje skutečnou přítomnost RCA, nikoli odhad z činitele netěsnosti.')
    finite(rho,cp,extract_m3_h,actual38,extract_inlet_c,outdoor_c)
    if min(rho,cp)<=0 or min(actual38,extract_m3_h)<0:raise ValueError('79 má neplatné zdrojové operandy.')
    heat=rho*cp*extract_m3_h*(1.-actual38)*(extract_inlet_c-outdoor_c)if installed else 0.;finite(heat)
    return dict(equation='79',installed=installed,signed_prescribed_energy_kwh=heat,
        absent_RCA_not_inferred_from_leakage_coefficient=True,not_extra_M2_or_M3_heat=True)
