"""Monthly services from declared physical inputs, never vendor results.

Lighting: explicit P=Af*p_lx*E*area/source/maintenance factors and LENI
operating factors. PV: explicit EN15316 monthly performance-ratio branch.
This component does not choose normative table values or allocate PV use.
"""
import math


def nonnegative(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError('Je nutná konečná nezáporná hodnota.')
    return value


def fraction(value):
    value = nonnegative(value)
    if value > 1:
        raise ValueError('Činitel musí být v intervalu 0 až 1.')
    return value


def redistribute_lighting(annual_kwh, monthly_redistribution):
    if len(monthly_redistribution) != 12:
        raise ValueError('Je nutných dvanáct redistribučních činitelů.')
    weights = [nonnegative(w) for w in monthly_redistribution]
    if not math.isclose(math.fsum(weights),12.,abs_tol=1e-8,rel_tol=0):
        raise ValueError('Průměr redistribučních činitelů musí být 1; hodnoty se skrytě nenormalizují.')
    annual = nonnegative(annual_kwh)
    return [annual*w/12 for w in weights]


def annual_lighting(*, power_w, constant_illuminance_factor, occupancy_factor,
                    daylight_factor, daylight_hours, night_hours):
    return nonnegative(power_w)*fraction(constant_illuminance_factor)*fraction(occupancy_factor)*(
        fraction(daylight_factor)*nonnegative(daylight_hours)+nonnegative(night_hours))/1000


def lighting(*, area_m2, power_w_m2_lx, illuminance_lx, area_factor,
             source_factor, maintenance_factor, constant_illuminance_factor,
             occupancy_factor, daylight_factor, daylight_hours, night_hours,
             luminous_efficiency, monthly_redistribution):
    power = math.prod(nonnegative(v) for v in [area_m2,power_w_m2_lx,illuminance_lx,
                                            area_factor,source_factor,maintenance_factor])
    annual = annual_lighting(power_w=power, constant_illuminance_factor=constant_illuminance_factor,
        occupancy_factor=occupancy_factor, daylight_factor=daylight_factor,
        daylight_hours=daylight_hours, night_hours=night_hours)
    monthly = redistribute_lighting(annual, monthly_redistribution)
    heat = [v*(1-fraction(luminous_efficiency)) for v in monthly]
    return dict(power_w=power, annual_electricity_kwh=annual,
                monthly_electricity_kwh=monthly,monthly_heat_gains_kwh=heat,
                annual_heat_gains_kwh=math.fsum(heat),can_issue=False)


def photovoltaic(*, gross_area_m2, active_area_fraction, peak_w_m2_active,
                 tilt_orientation_factor, performance_ratio, inverter_efficiency,
                 wiring_efficiency, monthly_horizontal_kwh_m2):
    if len(monthly_horizontal_kwh_m2) != 12:
        raise ValueError('Je nutných dvanáct měsíčních dávek ozáření.')
    peak = nonnegative(gross_area_m2)*fraction(active_area_fraction)*nonnegative(peak_w_m2_active)/1000
    factor = nonnegative(tilt_orientation_factor)*fraction(performance_ratio)*fraction(inverter_efficiency)*fraction(wiring_efficiency)
    monthly = [peak*factor*nonnegative(v) for v in monthly_horizontal_kwh_m2]
    return dict(peak_kwp=peak, monthly_generation_kwh=monthly,
                annual_generation_kwh=math.fsum(monthly),
                onsite_use_or_export_computed=False,battery_simulated=False,can_issue=False)
