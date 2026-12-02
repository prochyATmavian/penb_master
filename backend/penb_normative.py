"""Independent, deliberately bounded EPB calculation primitives. No EnergyPlus.

ISO 52016-1:2017, 6.6: monthly continuous heating of one zone, prescribed
monthly climate and solar irradiation on each plane. System and accounting
primitives are separate. This is NOT yet a complete Czech PENB implementation.
Unsupported ground/adjacent-zone and hourly systems fail closed. A single
explicit recurring setback period uses ISO 52016-1:2017, 6.6.11.3.
"""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from .models import Model

VERSION = 'epb-monthly-components-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
DECREE_URL = 'https://www.zakonyprolidi.cz/cs/2020-264'
EPB_URL = 'https://epb.center/document/demo-en-iso-52016-1/'
# 264/2020, consolidated 222/2024, annex 3. Export is deliberately excluded:
# its eligibility/allocation needs its own hourly accounting implementation.
CZ_NREN = dict(gas=1., electricity=2.1, coal=1., lpg=1.2, fuel_oil=1.2,
               pellets=.1, wood=.1, ambient=0., district_renewable_over_80=.1,
               district_efficient_other=.7, district_other=1.3, other=1.2,
               onsite_solar=0.,waste_heat_onsite=0.,waste_heat_offsite=.1,
               # Separate physical solar heat from the PV resource book.
               # Both use Annex3 environmental energy (heat/electricity)0;
               # this producer output is not a generic purchased input.
               onsite_solar_thermal=0.)
# Annex 2 upper bounds for classes A..F. C is not a blanket 1.0 ratio.
CZ_CLASS_LIMITS = dict(nonrenewable_primary=[.8,1.2,1.6,2.3,3.,3.7],
    delivered=[.7,.9,1.2,1.5,2.,2.5], dhw_humidity=[.7,.8,1.,1.2,1.4,1.6],
    heating_cooling=[.6,.8,1.1,1.5,2.,2.5], lighting_ventilation=[.5,.7,.9,1.2,1.5,2.],
    mean_u=[.7,.9,1.2,1.7,2.3,2.9])


def finite_nonnegative(value):
    value=float(value)
    if not math.isfinite(value) or value<0:raise ValueError('Hodnota musí být konečná a nezáporná.')
    return value


def envelope(elements, delta_u=0., thermal_bridges_w_k=0.):
    """Areas are NET element areas (openings removed), b is explicit, not inferred."""
    area=math.fsum(finite_nonnegative(x['area_m2']) for x in elements)
    if area<=0:raise ValueError('Obálka musí mít nenulovou plochu.')
    h=math.fsum(finite_nonnegative(x['area_m2'])*finite_nonnegative(x['u_w_m2k'])*
                finite_nonnegative(x['b']) for x in elements)
    h+=finite_nonnegative(delta_u)*area+finite_nonnegative(thermal_bridges_w_k)
    return dict(area_m2=area,htr_w_k=h,mean_u_w_m2k=h/area)


def ventilation(flow_m3_h, heat_recovery, air_capacity_wh_m3k):
    if not 0<=heat_recovery<=1:raise ValueError('Účinnost ZZT musí být 0 až 1.')
    return finite_nonnegative(flow_m3_h)*(1-heat_recovery)*finite_nonnegative(air_capacity_wh_m3k)


def system_delivery(need_kwh, generation, distribution, emission):
    """Prescribed constant performance factors, including explicit COP if supplied.

    Does not replace detailed EN 15316 part-load / pump / recoverable-loss models.
    """
    factors=[float(x) for x in [generation,distribution,emission]]
    if any(not math.isfinite(x) or x<=0 for x in factors):raise ValueError('Faktory soustavy musí být kladné.')
    if distribution>1 or emission>1:raise ValueError('Účinnost sdílení a distribuce nemůže přesáhnout 1.')
    return finite_nonnegative(need_kwh)/math.prod(factors)


def dhw(volume_m3, hot_c, cold_c, storage_l, storage_loss_wh_l_day,
        pipes_m, pipe_loss_wh_m_day, generation, days, water_capacity_j_kgk):
    if hot_c<cold_c:raise ValueError('Teplá voda nesmí být chladnější než studená.')
    useful=finite_nonnegative(volume_m3)*1000*finite_nonnegative(water_capacity_j_kgk)*(hot_c-cold_c)/3.6e6
    losses=finite_nonnegative(days)*(finite_nonnegative(storage_l)*finite_nonnegative(storage_loss_wh_l_day)+
        finite_nonnegative(pipes_m)*finite_nonnegative(pipe_loss_wh_m_day))/1000
    return dict(useful_kwh=useful,losses_kwh=losses,delivered_kwh=system_delivery(useful+losses,generation,1,1))


def primary_energy(carriers, factors):
    if set(carriers)-set(factors):raise ValueError('Chybí faktor primární energie pro energonositel.')
    return math.fsum(finite_nonnegative(v)*finite_nonnegative(factors[k]) for k,v in carriers.items())


def reference_primary_energy(uses):
    """Current Czech REFERENCE building uses annex 1 table 4 by end use.

    Do not apply the actual building's gas/wood/PV factors to the reference.
    The reduction delta_ep,R and reference systems are NOT computed here.
    """
    factors=dict(heating=1.,dhw=1.,cooling=2.1,humidity=2.1,ventilation=2.1,lighting=2.1,auxiliary=2.1)
    return primary_energy(uses,factors)


def classify(indicator, actual, reference):
    if indicator not in CZ_CLASS_LIMITS:raise ValueError('Neznámý klasifikační ukazatel.')
    actual=finite_nonnegative(actual);reference=finite_nonnegative(reference)
    if reference==0:return dict(energy_class=None,ratio=None,reason='Nulový referenční ukazatel vyžaduje zvláštní posouzení.')
    ratio=actual/reference
    return dict(energy_class=next((chr(65+i) for i,x in enumerate(CZ_CLASS_LIMITS[indicator]) if ratio<=x),'G'),ratio=ratio)


class Basis(Model):
    title: str = Field(min_length=5,max_length=1000)
    edition: str = Field(min_length=3,max_length=200)
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    locator: str = Field(min_length=3,max_length=2000)


class Plane(Model):
    id: str = Field(min_length=1,max_length=100)
    kind: Literal['opaque','window']
    boundary: Literal['outdoors']  # Ground/party wall are NOT treated as outdoors.
    area_m2: float = Field(gt=0,le=1e6)
    u_w_m2k: float = Field(gt=0,le=20)
    solar_plane: str = Field(min_length=1,max_length=100)
    solar_aperture_m2: float = Field(ge=0,le=1e6)
    # window: area*g_total*shading, opaque: alpha*Rse*U*area*shading.
    # Explicit to avoid silently assuming absorptance/glazing fractions.
    sky_loss_w: float = Field(ge=0,le=1e7)


class ClimateMonth(Model):
    month: int = Field(ge=1,le=12)
    hours: int = Field(ge=672,le=744)
    temperature_c: float = Field(ge=-80,le=60)
    irradiation_kwh_m2: dict[str,float] = Field(min_length=1,max_length=50)

    @model_validator(mode='after')
    def values(self):
        if any(not math.isfinite(x) or x<0 or x>1500 for x in self.irradiation_kwh_m2.values()):
            raise ValueError('Neplatné měsíční ozáření (kWh/m²).')
        return self


class Setback(Model):
    duration_h: float = Field(gt=0,le=24)
    repeats_per_week: float = Field(gt=0,le=7)
    lower_setpoint_c: float = Field(ge=5,le=35)


class MonthlyZone(Model):
    name: str = Field(min_length=1,max_length=200)
    method: Literal['ISO-52016-1:2017-6.6-continuous','ISO-52016-1:2017-6.6-recurring-setback']
    scope: Literal['single_zone_continuous_heating','single_zone_recurring_setback_heating']
    setback: Setback | None = None
    climate_basis: Basis
    profile_basis: Basis
    parameter_basis: Basis
    floor_area_m2: float = Field(gt=0,le=1e6)
    capacity_j_m2k: float = Field(gt=0,le=1e7)
    air_capacity_wh_m3k: float = Field(gt=0,le=1)
    airflow_m3_h: float = Field(ge=0,le=1e7)
    recovery_efficiency: float = Field(ge=0,le=1)
    heating_setpoint_c: float = Field(ge=5,le=35)
    internal_gains_w: float = Field(ge=0,le=1e8)
    thermal_bridges_w_k: float = Field(ge=0,le=1e7)
    utilization_a0: float = Field(gt=0,le=10)
    utilization_tau0_h: float = Field(gt=0,le=100)
    surfaces: list[Plane] = Field(min_length=1,max_length=1000)
    climate: list[ClimateMonth] = Field(min_length=12,max_length=12)

    @model_validator(mode='after')
    def supported(self):
        intermittent=self.method.endswith('recurring-setback')
        if intermittent!=(self.setback is not None) or intermittent!=('setback' in self.scope):
            raise ValueError('Rozsah, metoda a deklarovaný útlum musí souhlasit.')
        if self.setback and self.setback.lower_setpoint_c>self.heating_setpoint_c:
            raise ValueError('Útlumová teplota nesmí převyšovat běžnou teplotu.')
        if [x.month for x in self.climate]!=list(range(1,13)):raise ValueError('Klimadata musí obsahovat leden až prosinec právě jednou.')
        days=[31,28,31,30,31,30,31,31,30,31,30,31]
        for m,d in zip(self.climate,days):
            if m.hours!=24*d:raise ValueError('Použijte nepřestupný úplný rok (8760 h).')
            if {x.solar_plane for x in self.surfaces}-set(m.irradiation_kwh_m2):raise ValueError('Chybí ozáření roviny konstrukce.')
        if len({x.id for x in self.surfaces})!=len(self.surfaces):raise ValueError('Duplicitní konstrukce.')
        return self


def gain_utilization(gains, losses, exponent):
    """ISO 52016-1 monthly gain utilization, stable at gamma≈1 and large gamma."""
    if losses<=0:return losses/gains if gains>0 else 1.
    gamma=gains/losses
    if gamma<=0:return 1.
    if abs(gamma-1)<1e-9:return exponent/(exponent+1)
    z=math.log(gamma)
    if z>0:
        return math.exp(-z)*(-math.expm1(-exponent*z))/(-math.expm1(-(exponent+1)*z))
    return math.expm1(exponent*z)/math.expm1((exponent+1)*z)


def setback_temperature(setpoint, outdoor, gains, continuous_losses, tau, schedule):
    """6.6.11.3: cooling during setback, lower limit and average reduction.

    One recurring interval only; no guessed calendar/overlapping schedules.
    """
    if schedule is None:return setpoint
    dt=setpoint-outdoor
    if dt<=0:return setpoint
    gamma=gains/continuous_losses if continuous_losses else 1.
    floating=min(1.,max(0.,gamma))
    lower=max(0.,(schedule.lower_setpoint_c-outdoor)/dt)
    period=schedule.duration_h/tau
    unrestricted=floating+(1-floating)*(-math.expm1(-period))/period
    if lower>floating and floating<1:
        reach=-math.log((lower-floating)/(1-floating))
        reach_fraction=reach/period
    else:reach_fraction=1.
    reduction=unrestricted if reach_fraction>=1 else (1-lower)/period+reach_fraction*floating+(1-reach_fraction)*lower
    fraction=schedule.duration_h*schedule.repeats_per_week/(24*7)
    return outdoor+(1-fraction*(1-reduction))*dt


def monthly_heating(case: MonthlyZone):
    htr=math.fsum(x.area_m2*x.u_w_m2k for x in case.surfaces)+case.thermal_bridges_w_k
    hve=ventilation(case.airflow_m3_h,case.recovery_efficiency,case.air_capacity_wh_m3k)
    tau=case.floor_area_m2*case.capacity_j_m2k/(3600*(htr+hve))
    exponent=case.utilization_a0+tau/case.utilization_tau0_h
    rows=[]
    for m in case.climate:
        dt=case.heating_setpoint_c-m.temperature_c
        solar=math.fsum(x.solar_aperture_m2*m.irradiation_kwh_m2[x.solar_plane] for x in case.surfaces)
        sky=math.fsum(x.sky_loss_w for x in case.surfaces)*m.hours/1000
        internal=case.internal_gains_w*m.hours/1000
        gains=solar-sky+internal
        theta=setback_temperature(case.heating_setpoint_c,m.temperature_c,gains,(htr+hve)*dt*m.hours/1000,tau,case.setback)
        trans=htr*(theta-m.temperature_c)*m.hours/1000;vent=hve*(theta-m.temperature_c)*m.hours/1000
        losses=trans+vent
        eta=gain_utilization(gains,losses,exponent)
        rows.append(dict(month=m.month,calculation_temperature_c=theta,transmission_kwh=trans,ventilation_kwh=vent,solar_kwh=solar,
            sky_loss_kwh=sky,internal_kwh=internal,gains_kwh=gains,losses_kwh=losses,
            gain_utilization=eta,heating_need_kwh=max(0.,losses-eta*gains)))
    return dict(version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,method=case.method,
        scope=case.scope,energyplus_used=False,can_issue=False,
        htr_w_k=htr,hve_w_k=hve,time_constant_h=tau,utilization_exponent=exponent,
        annual_heating_need_kwh=math.fsum(x['heating_need_kwh'] for x in rows),monthly=rows,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        meaning='Měsíční potřeba tepla jedné zóny v deklarovaném režimu. Není dodaná energie, celá referenční budova ani vydaný PENB.')


def capabilities():
    return dict(version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,energyplus_used=False,
        complete_czech_penb=False,can_issue=False,
        implemented=['ISO 52016-1:2017 §6.6: měsíční bilance jedné zóny, nepřetržitě nebo s jedním opakovaným útlumem podle §6.6.11.3',
            'Hodinová citelná bilance jedné zóny s explicitními venkovními hranicemi, 5/2 uzly, operativní regulací a 744 h inicializace',
            'Česká referenční obálka z explicitních aktuálních UN20 a snížení referenční primární energie podle přílohy 1',
            'Prostup a explicitní tepelné vazby, průtok a ZZT, zisky, dlouhovlnné vyzařování, kapacita a využitelnost zisků',
            'Dílčí předepsané účinnosti soustav, TV, primární energie, české faktory a klasifikační hranice'],
        missing=['Nezávislé přijetí skutečně použitých hodinových hranic a vazeb; latentní potřeby a další nepodporované metody se vyžadují pouze tehdy, když je budova používá.',
            'Přijetí hodinového rozhraní zeminy ISO52016/ISO13370 a dalších použitých větví; deska, alokace, samostatné suterény i vybrané okrajové izolace již mají implementované komponenty.',
            'Ověření příslušné české reference, použitých soustav a případné výroby či alokace OZE; podrobné modely nepoužitých zařízení nejsou obecnou podmínkou každého PENB.',
            'Oddělené ověření normových metod a úplnosti konkrétního pracovního protokolu. ENEX má místní návrh XML a kontrolu s dodaným XSD a číselníkem. Zbývá ověřit oficiální schéma a číselníky. Odložené je autentizované odeslání do ENEX.'],
        applicability_policy='Souhrnný seznam mezer není seznam blokací každé budovy; konkrétní použitý rozsah uvádí verification_scope výsledku.',
        sources=[dict(title='ISO 52016-1 demonstrační příklady EPB Center 2026',url=EPB_URL),
                 dict(title='264/2020 Sb., přílohy 2 a 3, ve znění 222/2024',url=DECREE_URL)])
