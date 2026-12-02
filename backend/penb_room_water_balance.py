"""Scalar ISO52016 implicit room-water equation on explicit actual masses.

Caller owns all dry-air streams and their source clocks. This kernel never
creates makeup air, a source device, an air-change default or duct storage.
"""
import math
from .penb_humidity_path import humidity_ratio,saturation_pressure_pa


def advance(*,capacity_kg,previous_x,incoming_water_kg_h,outgoing_dry_mass_kg_h,
        untreated_incoming_water_kg_h,internal_water_kg_h,adsorbed_water_kg_h,temperature_c,min_rh,max_rh,residual_control=None):
    values=[capacity_kg,previous_x,incoming_water_kg_h,outgoing_dry_mass_kg_h,
        untreated_incoming_water_kg_h,internal_water_kg_h,adsorbed_water_kg_h,temperature_c,min_rh,max_rh]
    if any(not math.isfinite(v)for v in values)or capacity_kg<=0 or min(previous_x,incoming_water_kg_h,outgoing_dry_mass_kg_h,untreated_incoming_water_kg_h,internal_water_kg_h)<0 or not 0<=min_rh<=max_rh<=100:
        raise ValueError('Neplatné skutečné hmotnostní/vodní operandy místnosti.')
    generated=internal_water_kg_h-adsorbed_water_kg_h
    rhs=math.fsum([capacity_kg*previous_x,incoming_water_kg_h,generated])
    untreated_rhs=math.fsum([capacity_kg*previous_x,untreated_incoming_water_kg_h,generated])
    if min(rhs,untreated_rhs)<0:raise ValueError('Předepsaná adsorpce by vytvořila zápornou vodu v místnosti.')
    denominator=capacity_kg+outgoing_dry_mass_kg_h
    local=residual_control.water(rhs,denominator,temperature_c) if residual_control else 0.
    actual=(rhs+local)/denominator
    if not math.isfinite(actual) or actual < 0.:raise ValueError('Skutečná vlhkost místnosti je mimo konečný fyzikální rozsah.')
    storage=capacity_kg*(actual-previous_x);net=incoming_water_kg_h-outgoing_dry_mass_kg_h*actual
    residual=math.fsum([storage,-net,-generated,-local]);budget=256*math.ulp(max(1.,abs(storage),abs(net),abs(generated),abs(rhs),abs(local)))
    if abs(residual)>budget:raise ArithmeticError('Neuzavřená skutečná vodní bilance místnosti.')
    xmin=humidity_ratio(temperature_c,min_rh,101325.);xmax=humidity_ratio(temperature_c,max_rh,101325.)
    rh=100.*101325.*actual/(.622+actual)/saturation_pressure_pa(temperature_c)
    add=max(denominator*xmin-untreated_rhs,0.);remove=max(untreated_rhs-denominator*xmax,0.)
    return dict(actual_humidity_ratio_kg_kg=actual,actual_relative_humidity_percent=rh,
        air_water_storage_coefficient_kg=capacity_kg,storage_change_water_kg=storage,net_airborne_water_kg=net,
        incoming_air_water_kg_h=incoming_water_kg_h,actual_outgoing_dry_air_mass_kg_h=outgoing_dry_mass_kg_h,
        humidification_need_water_kg_h=add,dehumidification_need_water_kg_h=remove,
        minimum_zone_humidity_ratio_kg_kg=xmin,maximum_zone_humidity_ratio_kg_kg=xmax,
        below_minimum=actual<xmin-1e-12,above_maximum=actual>xmax+1e-12,
        water_balance_residual_kg=residual,roundoff_budget_kg=budget,
        unresolved_requirements=['zone_condensation_model']if rh>100.+1e-9 else [],
        surface_condensation_method='not_calculated',delivered_device_energy_kwh=None,
        **(dict(local_residual_humidity=residual_control.receipt(local,rhs/denominator,actual)) if residual_control else {}))


def common_limits(*,capacity_kg,previous_x,other_incoming_water_kg_h,outgoing_dry_mass_kg_h,
        source_supply_dry_mass_kg_h,internal_water_kg_h,adsorbed_water_kg_h,temperature_c,min_rh,max_rh,
        local_water_kg_h=0.):
    if source_supply_dry_mass_kg_h<=0:return None
    den=capacity_kg+outgoing_dry_mass_kg_h
    other=math.fsum([capacity_kg*previous_x,other_incoming_water_kg_h,internal_water_kg_h,-adsorbed_water_kg_h,
        local_water_kg_h])
    low=(den*humidity_ratio(temperature_c,min_rh,101325.)-other)/source_supply_dry_mass_kg_h
    high=(den*humidity_ratio(temperature_c,max_rh,101325.)-other)/source_supply_dry_mass_kg_h
    if not all(math.isfinite(v)for v in [low,high]):raise ValueError('Společný vodní požadavek překročil konečný numerický rozsah.')
    return max(0.,low),min(.5,high)
