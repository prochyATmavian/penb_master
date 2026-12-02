"""Bounded EN16798-7:2017 pressure balance for explicit envelope leaks.

Read in current ČSN EN16798-7:2021 (513771), §§6.4.2.1–4,
6.4.3.6.5,6.4.3.8–10 and B.3.3.13–16, 2026-10-21.
No fitted n50/20 approximation, guessed height, shielding, paths or wind.
The standalone API is a pressure component; the Building integration iterates
the same equations against the current-hour air temperature.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
import numpy as np
from scipy.optimize import brentq
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class LeakPath(Model):
    id: str = Field(min_length=1,max_length=100)
    fraction: float = Field(gt=0,le=1)
    height_m: float = Field(ge=0,le=500)
    wind_pressure_coefficient: float = Field(ge=-5,le=5)


class AltitudeDensity(Model):
    method: Literal['EN16798-7:2017-table-11-altitude']
    altitude_m: float = Field(ge=-500,le=9000)
    source_basis: Basis
    # All known reference-volume flows must use this SAME density at 20 °C.
    # The standard requires consistency with the ventilation module M5-6.
    same_reference_density_for_known_flows_confirmed: Literal[True]


class Envelope(Model):
    method: Literal['EN16798-7:2017-explicit-envelope-leaks']
    source_basis: Basis
    n50_air_changes_h: float = Field(ge=0,le=100)
    air_volume_m3: float = Field(gt=0,le=1e8)
    exponent: float = Field(gt=0,le=1)
    altitude_density: AltitudeDensity | None = None
    paths: list[LeakPath] = Field(min_length=1,max_length=100)
    other_pressure_dependent_paths_absent_confirmed: Literal[True]

    @model_validator(mode='after')
    def distribution(self):
        if abs(math.fsum(p.fraction for p in self.paths)-1)>1e-10:
            raise ValueError('Podíly netěsností musí přesně pokrýt celý měřený součinitel obálky.')
        if len({p.id for p in self.paths})!=len(self.paths):raise ValueError('Trasy netěsností mají duplicitní ID.')
        return self


class Hour(Model):
    outdoor_c: float = Field(ge=-80,le=80)
    indoor_c: float = Field(ge=-80,le=80)
    site_wind_m_s: float = Field(ge=0,le=100)
    # Other known flows are mass, or volume at the common reference density;
    # never add current outside and current inside volumes as if equal mass.
    other_supply_reference_m3_h: float = Field(ge=0,le=1e7)
    other_extract_reference_m3_h: float = Field(ge=0,le=1e7)


class Request(Model):
    envelope: Envelope
    hours: list[Hour] = Field(min_length=1,max_length=8760)


class ThermalEnvelope(Model):
    envelope: Envelope
    wind_speed_multiplier: float = Field(gt=0,le=10)
    wind_basis: Basis
    balanced_background_flows_only_confirmed: Literal[True]


class DefaultPaths(Model):
    """Explicit selection of informative B.7/B.8/B.12/B.13 defaults.

    Read in current ČSN513771 pp47,49–50,2026-10-21. No implicit geometric
    inference: a ceiling towards an attic is NOT automatically an outdoor roof.
    """
    source_basis: Basis
    n50_air_changes_h: float = Field(ge=0,le=100)
    air_volume_m3: float = Field(gt=0,le=1e8)
    zone_height_m: float = Field(gt=0,le=500)
    zone_base_height_m: float = Field(ge=0,le=500)
    outdoor_facade_area_m2: float = Field(gt=0,le=1e8)
    outdoor_roof_area_m2: float = Field(ge=0,le=1e8)
    roof_tilt_deg: float = Field(ge=0,le=90)
    shielding: Literal['unshielded','normal','shielded']
    cross_ventilation: bool
    terrain: Literal['open','rural','urban']
    informative_default_selection_basis: Basis
    meteorological_roughness_and_topography_one_confirmed: Literal[True]
    site_topography_one_confirmed: Literal[True]
    geometry_is_external_air_boundary_confirmed: Literal[True]
    balanced_background_flows_only_confirmed: Literal[True]


def default_paths(c:DefaultPaths):
    def coefficients(height):
        if not c.cross_ventilation:return (.05,-.05,0.)
        if height>=50:
            if c.shielding!='unshielded':raise ValueError('TabulkaB.7 neuvádí zastíněné vysoké budovy; nelze doplnit domnělou hodnotu.')
            facade=(.8,-.7)
        elif height>=15:facade={'unshielded':(.65,-.7),'normal':(.45,-.5),'shielded':(.25,-.3)}[c.shielding]
        else:facade={'unshielded':(.5,-.7),'normal':(.25,-.5),'shielded':(.05,-.3)}[c.shielding]
        roof_index=0 if c.roof_tilt_deg<10 else 1 if c.roof_tilt_deg<=30 else 2
        roof={'unshielded':[-.7,-.6,-.2],'normal':[-.6,-.5,-.2],'shielded':[-.5,-.4,-.2]}[c.shielding][roof_index]
        return (*facade,roof)
    total=c.outdoor_facade_area_m2+c.outdoor_roof_area_m2
    facade_share=c.outdoor_facade_area_m2/total
    paths=[LeakPath(id=side+str(level),fraction=facade_share/4,height_m=level*c.zone_height_m,
        wind_pressure_coefficient=coefficients(c.zone_base_height_m+level*c.zone_height_m)[index])
        for index,side in enumerate(['wind','lee']) for level in [.25,.75]]
    if c.outdoor_roof_area_m2:
        paths.append(LeakPath(id='roof',fraction=c.outdoor_roof_area_m2/total,height_m=c.zone_height_m,
            wind_pressure_coefficient=coefficients(c.zone_base_height_m+c.zone_height_m)[2]))
    env=Envelope(method='EN16798-7:2017-explicit-envelope-leaks',source_basis=c.source_basis,
        n50_air_changes_h=c.n50_air_changes_h,air_volume_m3=c.air_volume_m3,exponent=.667,paths=paths,
        other_pressure_dependent_paths_absent_confirmed=True)
    thermal=ThermalEnvelope(envelope=env,wind_speed_multiplier={'open':1.,'rural':.9,'urban':.8}[c.terrain],
        wind_basis=c.informative_default_selection_basis,balanced_background_flows_only_confirmed=True)
    return dict(thermal_envelope=thermal.model_dump(mode='json'),
        selection_input=c.model_dump(mode='json'),source_locator='ČSN513771 B.7,B.8,B.12,B.13; exponentB.3.3.14=.667',
        defaults_are_informative=True,national_choice_accepted=False,can_issue=False)


def reference_density(c: Envelope):
    """Table 11 footnote, read in ČAS513771 p23; not an ISA pressure fit."""
    if c.altitude_density is None:return 1.204
    return 1.204*(1-.00651*c.altitude_density.altitude_m/293)**4.255


def solver(c: Envelope):
    """Compile immutable path data once; solve using actual donor densities."""
    rho_ref=reference_density(c);temp_ref=293.15;cp_wh_kgk=.279
    total=c.n50_air_changes_h*c.air_volume_m3/50**c.exponent
    coeff=np.array([p.fraction*total for p in c.paths])
    heights=np.array([p.height_m for p in c.paths]);cp=np.array([p.wind_pressure_coefficient for p in c.paths])
    def solve(hour: Hour):
        re=rho_ref*temp_ref/(hour.outdoor_c+273.15);ri=rho_ref*temp_ref/(hour.indoor_c+273.15)
        pressure=.5*re*cp*hour.site_wind_m_s**2+heights*9.81*(ri-re)
        other=rho_ref*(hour.other_supply_reference_m3_h-hour.other_extract_reference_m3_h)
        def flows(pref):
            delta=pressure-pref
            q=coeff*np.sign(delta)*abs(delta)**c.exponent
            mass=q*np.where(q>=0,re,ri)
            return q,mass
        def residual(pref):return float(flows(pref)[1].sum()+other)
        if not total:
            if abs(other)>1e-10:raise ValueError('Nulová netěsnost nemůže vyrovnat nevyvážené známé průtoky.')
            pref=None;q=np.zeros(len(coeff));mass=q.copy()
        elif not other and np.all(pressure==pressure[0]):
            # All paths have the same external pressure: the zero-flow root
            # is known exactly. A generic pressure xtol at this non-Lipschitz
            # q~|dp|^n origin can otherwise leave a spurious mass residual.
            # No near-zero pressure/flow is clipped and no tolerance relaxed.
            pref=float(pressure[0]);q=np.zeros(len(coeff));mass=q.copy()
        else:
            # A monotone mass residual; expand a genuine bracket, never clip
            # pressure/flow or perturb a matrix to conceal a missing root.
            span=max(1.,abs(other)/(total*min(re,ri)))**(1/c.exponent)
            low=float(pressure.min()-span);high=float(pressure.max()+span)
            for _ in range(30):
                if residual(low)>=0 and residual(high)<=0:break
                span*=2;low=float(pressure.min()-span);high=float(pressure.max()+span)
            else:raise ArithmeticError('Tlakovou bilanci nelze uzavřít v podporovaném číselném rozsahu.')
            pref=float(brentq(residual,low,high,xtol=1e-11,rtol=1e-14))
            q,mass=flows(pref)
        error=abs(float(mass.sum()+other))
        if error>1e-7:raise ArithmeticError('Neuzavřená hmotnostní bilance tlakové infiltrace.')
        incoming=float(mass[mass>0].sum());outgoing=float(-mass[mass<0].sum())
        return dict(reference_pressure_pa=pref,infiltration_m3_h=float(q[q>0].sum()),
            exfiltration_m3_h=float(-q[q<0].sum()),infiltration_mass_kg_h=incoming,
            exfiltration_mass_kg_h=outgoing,infiltration_equivalent_reference_m3_h=incoming/rho_ref,
            infiltration_heat_transfer_w_k=incoming*cp_wh_kgk,
            outdoor_density_kg_m3=re,indoor_density_kg_m3=ri,mass_balance_error_kg_h=error,
            paths=[dict(id=p.id,flow_m3_h=float(v),mass_kg_h=float(m)) for p,v,m in zip(c.paths,q,mass)])
    return solve


def calculate(request: Request):
    c=request.envelope;rho_ref=reference_density(c);cp_wh_kgk=.279
    total=c.n50_air_changes_h*c.air_volume_m3/50**c.exponent
    solve=solver(c)
    rows=[solve(hour) for hour in request.hours]
    maximum=max(row['mass_balance_error_kg_h'] for row in rows)
    return dict(method=c.method,implementation_sha256=IMPLEMENTATION_SHA256,source_basis=c.source_basis.model_dump(mode='json'),
        source_locator='ČSN EN16798-7:2021 §6.4.2 (1),(4)–(6), §6.4.3 (62)–(69), B.3.3.13–16, tab11',
        n50_coefficient_m3_h_pa_n=total,reference_density_kg_m3=rho_ref,specific_heat_wh_kgk=cp_wh_kgk,
        reference_temperature_c=20,
        density_convention='sea_level_20c' if c.altitude_density is None else 'table_11_altitude_20c',
        altitude_density=None if c.altitude_density is None else c.altitude_density.model_dump(mode='json'),
        hours=len(rows),hourly=rows,maximum_mass_balance_error_kg_h=maximum,
        thermal_feedback_integrated=False,default_shielding_assumed=False,can_issue=False,
        limitation='Pressure component for explicitly enumerated leaks and known other flows; no implicit vents, ducts, combustion air or thermal feedback.')
