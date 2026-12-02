"""Independent closed-form RC checks of the current sensible hourly solver.

Expected temperatures and controls are derived by scalar heat balance of an
air capacitance and one massless envelope. No production matrix, nodal builder,
stored result, external program or changed reference tolerance is used here.
These are mathematical checks, not published normative acceptance cases.
"""
import hashlib
import math
from pathlib import Path

from . import penb_hourly

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def case_data(kind, control, *, radiant=False):
    basis = dict(title='Analytical one-capacitance thermal balance; synthetic diagnostic, not a norm example',
                 edition='2026-10-21', sha256=IMPLEMENTATION_SHA256,
                 locator='Scalar backward-Euler RC recurrence and algebraic massless inside surface')
    surface = dict(id='envelope',kind=kind,boundary='outdoors',area_m2=2.,
        resistance_m2k_w=1.,capacity_j_m2k=0.,mass_class='D',solar_plane='P',
        solar_absorptance=.6 if kind=='opaque' else 0.,
        window_solar_transmittance=.5 if kind=='window' else 0.,
        hci_w_m2k=2.,hri_w_m2k=5.13,hce_w_m2k=10.,hre_w_m2k=4.,sky_view=.5)
    hours=[]
    for n,month in enumerate([12]*744+[m for m,count in enumerate(penb_hourly.MONTH_HOURS,1) for _ in range(count)]):
        hours.append(dict(month=month,hour_ending=n%24+1,
            temperature_c=10+20*math.sin(n*2*math.pi/167),
            irradiation_w_m2={'P':max(0.,300*math.sin((n%24-6)*math.pi/12))},
            heating_setpoint_c=18.,cooling_setpoint_c=24.,
            airflow_m3_h=20. if n%48<24 else 35., internal_gains_w=50. if n%24<12 else 180.))
    return dict(name=f'Analytical RC {kind} {control} radiant={radiant}',
        method='ISO-52016-1:2017-6.5-sensible',scope='single_zone_outdoor_sensible',
        source_basis=basis,solar_data_policy='nonnegative',floor_area_m2=3.,
        air_furniture_capacity_j_m2k=10000.,air_capacity_wh_m3k=.33,
        internal_convective_fraction=.4 if radiant else 1.,solar_convective_fraction=.1 if radiant else 1.,
        heating_convective_fraction=.3 if radiant else 1.,cooling_convective_fraction=.7 if radiant else 1.,
        heating_capacity_w={'free':0.,'ideal':1e6,'limited':80.}[control],
        cooling_capacity_w={'free':0.,'ideal':1e6,'limited':30.}[control],
        thermal_bridges_w_k=2.,sky_temperature_difference_k=11.,initial_temperature_c=0.,
        warmup_hours=744,surfaces=[surface],hours=hours)


def scalar_reference(data):
    """Eliminate the massless envelope algebraically, then advance one RC.

    G_i(T_air-T_si) + G_o(T_eq-T_si) + Q_r = 0 yields the
    inside surface. Substitution into C*dT_air/dt gives a scalar recurrence.
    Operative control solves that scalar response and respects finite power.
    """
    s, = data['surfaces']
    gi=s['area_m2']*s['hci_w_m2k']
    go=s['area_m2']/(s['resistance_m2k_w']+1/(s['hce_w_m2k']+s['hre_w_m2k']))
    alpha=gi/(gi+go)
    beta=(1+alpha)/2
    conductance=gi*go/(gi+go)
    cdt=data['floor_area_m2']*data['air_furniture_capacity_j_m2k']/3600
    old=data['initial_temperature_c'];result=[]
    for n,h in enumerate(data['hours']):
        irradiance=h['irradiation_w_m2'][s['solar_plane']]
        effective_outdoor=h['temperature_c']+(s['solar_absorptance']*irradiance
            -s['hre_w_m2k']*s['sky_view']*data['sky_temperature_difference_k'])/(s['hce_w_m2k']+s['hre_w_m2k'])
        solar=s['area_m2']*s['window_solar_transmittance']*irradiance
        radiant=(1-data['internal_convective_fraction'])*h['internal_gains_w']+(1-data['solar_convective_fraction'])*solar
        convective=data['internal_convective_fraction']*h['internal_gains_w']+data['solar_convective_fraction']*solar
        ventilation=h['airflow_m3_h']*data['air_capacity_wh_m3k']+data['thermal_bridges_w_k']
        denominator=cdt+conductance+ventilation
        air=(cdt*old+convective+alpha*radiant+conductance*effective_outdoor+ventilation*h['temperature_c'])/denominator
        operative=beta*air+(1-beta)*effective_outdoor+radiant/(2*(gi+go))
        power=0.;fraction=1.
        if operative<h['heating_setpoint_c']:
            fraction=data['heating_convective_fraction']
            response=beta*(fraction+alpha*(1-fraction))/denominator+(1-fraction)/(2*(gi+go))
            power=min(data['heating_capacity_w'],(h['heating_setpoint_c']-operative)/response)
        elif operative>h['cooling_setpoint_c']:
            fraction=data['cooling_convective_fraction']
            response=beta*(fraction+alpha*(1-fraction))/denominator+(1-fraction)/(2*(gi+go))
            power=max(-data['cooling_capacity_w'],(h['cooling_setpoint_c']-operative)/response)
        air+=power*(fraction+alpha*(1-fraction))/denominator
        inside=alpha*air+(1-alpha)*effective_outdoor+(radiant+(1-fraction)*power)/(gi+go)
        old=air
        if n>=data['warmup_hours']:
            result.append(dict(air_temperature_c=air,radiant_temperature_c=inside,
                operative_temperature_c=(air+inside)/2,power_w=power))
    return result


def run():
    cases=[]
    for kind in ('opaque','window'):
        for control in ('free','ideal','limited'):
            for radiant in (False,True):
                data=case_data(kind,control,radiant=radiant)
                target=scalar_reference(data)
                actual=penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(data),trace_hours=[0,72,4982])
                errors={k:max(abs(a[k]-b[k]) for a,b in zip(actual['hourly'],target))
                        for k in target[0]}
                heating=math.fsum(max(0.,h['power_w'])/1000 for h in target)
                cooling=math.fsum(max(0.,-h['power_w'])/1000 for h in target)
                energy_errors=dict(heating_kwh=actual['annual_heating_need_kwh']-heating,
                                   cooling_kwh=actual['annual_cooling_need_kwh']-cooling)
                nodal_error=max(t['maximum_node_balance_error_w'] for t in actual['nodal_trace'])
                passed=bool(all(v<1e-8 for k,v in errors.items() if k!='power_w') and errors['power_w']<1e-7 and max(abs(v) for v in energy_errors.values())<1e-7 and nodal_error<1e-7)
                cases.append(dict(id=f'analytical-{kind}-{control}-'+('radiant' if radiant else 'convective'),
                    passed=passed,hours_compared=8760,maximum_absolute_errors=errors,
                    annual_energy_errors=energy_errors,maximum_node_balance_error_w=nodal_error,
                    scalar_heating_kwh=heating,scalar_cooling_kwh=cooling,
                    synthetic=True,published_normative_case=False))
    return dict(method='independent-scalar-RC-recurrence',implementation_sha256=IMPLEMENTATION_SHA256,
        cases=cases,executed_cases=len(cases),passed_cases=sum(c['passed'] for c in cases),
        all_passed=all(c['passed'] for c in cases),hours_per_case=8760,
        numerics_limits=dict(temperature_k=1e-8,power_w=1e-7,annual_energy_kwh=1e-7),
        numerical_limits_are_normative_tolerances=False,independently_published_acceptance_cases=0,
        reference_results_read_by_solver=False,full_czech_penb_validated=False,can_issue=False,
        limitations=['Single massless envelope plus one air capacitance; no test of normative mass distribution, interzone coupling, ground or systems.',
                     'Scalar identities validate numerical physics, not Czech normative choices or complete PENB.'])
