"""Opt-in ISO52016 Eq69 obstacle port, separate from ISO52010 geometry shading.

Only the pure direct beam is attenuated. The diffuse term retains the
circumsolar contribution; ISO52010's direct-and-circumsolar output is a
different boundary and must not be substituted here.
"""
import hashlib
import math
from dataclasses import dataclass
from numbers import Real
from pathlib import Path
from typing import Literal
import numpy as np

METHOD='ISO52016-1:2017-6.5.13.2-Eq69-constant-direct-coefficient'
SUFFIX='__iso52016_eq69_fixed_obstacles'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def selected(configuration):
    evidence=getattr(configuration,'solar_evidence',None)
    return evidence is not None and evidence.method=='iso52016_eq69_constant_direct_obstacle'


def aggregate_selected(configuration):
    evidence=getattr(configuration,'solar_evidence',None)
    return evidence is not None and evidence.method=='cz264_annex5_c5_simplified'


def pure_beam(direct_normal_w_m2, geometry, plane):
    """Project explicit DNI with the existing public ISO52010 sun-path inputs."""
    dni=np.asarray(direct_normal_w_m2,dtype=float)
    dec=np.asarray(geometry['declination_rad'],dtype=float)
    omega=np.asarray(geometry['omega_rad'],dtype=float)
    lat=float(geometry['latitude_rad'])
    az=float(plane['azimuth_deg']);tilt=float(plane['tilt_deg'])
    if dni.ndim!=1 or not len(dni) or dec.shape!=dni.shape or omega.shape!=dni.shape or not all(
            np.isfinite(v).all() for v in (dni,dec,omega)) or np.any(dni<0) or not math.isfinite(lat) or not 0<=az<360 or not 0<=tilt<=180:
        raise ValueError('Eq69 requires finite ordered explicit DNI and matching sun-path/plane geometry.')
    gamma=np.radians(180-az);beta=np.radians(tilt)
    cosine=(np.sin(dec)*math.sin(lat)*math.cos(beta)-np.sin(dec)*math.cos(lat)*math.sin(beta)*math.cos(gamma)
        +np.cos(dec)*math.cos(lat)*math.cos(beta)*np.cos(omega)
        +np.cos(dec)*math.sin(lat)*math.sin(beta)*math.cos(gamma)*np.cos(omega)
        +np.cos(dec)*math.sin(beta)*math.sin(gamma)*np.sin(omega))
    return dni*np.maximum(cosine,0.)


def fixed_obstacle_irradiance(total_w_m2, beam_w_m2, factor):
    """Return I_diff(including circumsolar)+Fsh*I_beam, without clipping."""
    total=np.asarray(total_w_m2,dtype=float);beam=np.asarray(beam_w_m2,dtype=float)
    if type(factor) not in (int,float) or isinstance(factor,bool) or not math.isfinite(factor) or not 0<=factor<=1:
        raise ValueError('Eq69 obstacle factor must be finite and between0 and1.')
    if total.ndim!=1 or not len(total) or beam.shape!=total.shape or not np.isfinite(total).all() or not np.isfinite(beam).all() or np.any(total<0) or np.any(beam<0):
        raise ValueError('Eq69 requires matching finite nonnegative total and pure-beam series.')
    diffuse=total-beam
    if np.any(diffuse<0):
        raise ValueError('Eq69 diffuse-including-circumsolar port is negative; no hidden clipping is allowed.')
    corrected=diffuse+factor*beam
    return dict(total_w_m2=corrected.tolist(),pure_beam_w_m2=beam.tolist(),
        diffuse_including_circumsolar_w_m2=diffuse.tolist(),
        audit=dict(method=METHOD,source_locator='ČSN EN ISO52016-1 §6.5.13.2 Eq69, explicit constant direct coefficient; NOT an AnnexF EqF1-to-Eq69 composition',
            factor=float(factor),selected_obstacle_operator='ISO52016_Eq69_pure_beam_only',
            Annex_F_weighted_factor_identity_established=False,full_ISO_detailed_obstacle_choice_verified=False,applied_to='pure_direct_beam_excluding_circumsolar',
            diffuse_including_circumsolar_unchanged=True,
            fixed_factor_embedded_in_glass_transmittance=False,
            source_total_wh_m2=float(math.fsum(total)),pure_beam_wh_m2=float(math.fsum(beam)),
            diffuse_including_circumsolar_wh_m2=float(math.fsum(diffuse)),
            corrected_total_wh_m2=float(math.fsum(corrected)),
            implementation_sha256=IMPLEMENTATION_SHA256,can_issue=False))


# The following arithmetic boundary does not select a Czech legal method or
# accept an obstacle geometry. It keeps a component coefficient distinct from
# the weighted total ratio returned by Annex F, Eq F.1.
DirectBasis = Literal['pure_beam_excluding_circumsolar', 'beam_and_circumsolar']
CoefficientKind = Literal['direct_component', 'aggregate_total']


def _finite_series(values, *, name, upper=None):
    if isinstance(values, (str, bytes)):
        raise ValueError(name + ' must be an ordered numeric series.')
    try:
        result=tuple(values)
    except TypeError as exc:
        raise ValueError(name + ' must be an ordered numeric series.') from exc
    if not result:
        raise ValueError(name + ' must be nonempty.')
    normalized=[]
    for value in result:
        try:
            if not isinstance(value,Real) or isinstance(value,(bool,np.bool_)):
                raise ValueError(name + ' contains a nonnumeric operand.')
            value=float(value)
        except (OverflowError,TypeError) as exc:
            raise ValueError(name + ' contains an unrepresentable numeric operand.') from exc
        if not math.isfinite(value) or value<0 or upper is not None and value>upper:
            raise ValueError(name + ' contains an invalid finite nonnegative operand.')
        normalized.append(value)
    return tuple(normalized)


@dataclass(frozen=True)
class ObstacleCoefficient:
    """A named coefficient, never implicitly cast between direct and total.

    ``source_kind`` identifies the calculation's origin; it is not a normative
    approval or substitute for source evidence. A singleton is a constant
    coefficient, otherwise values are in the caller's explicitly ordered clock.
    """
    values: tuple[float,...]
    kind: CoefficientKind
    source_kind: str
    direct_basis: DirectBasis | None = None

    def __post_init__(self):
        object.__setattr__(self,'values',_finite_series(self.values,name='Obstacle coefficient',upper=1))
        if self.kind not in ('direct_component','aggregate_total') or not isinstance(self.source_kind,str) or not self.source_kind.strip():
            raise ValueError('An obstacle coefficient needs its explicit kind and origin.')
        if self.kind=='direct_component' and self.direct_basis not in ('pure_beam_excluding_circumsolar','beam_and_circumsolar'):
            raise ValueError('A direct coefficient needs an explicit circumsolar convention.')
        if self.kind=='aggregate_total' and self.direct_basis is not None:
            raise ValueError('An aggregate coefficient is a total ratio, not a direct coefficient.')


@dataclass(frozen=True)
class IrradiancePort:
    """Total incident irradiance with an explicit fixed-obstacle stage."""
    total_w_m2: tuple[float,...]
    stage: Literal['before_fixed_obstacles','after_fixed_obstacles']
    source_kind: str

    def __post_init__(self):
        object.__setattr__(self,'total_w_m2',_finite_series(self.total_w_m2,name='Incident irradiance'))
        if self.stage not in ('before_fixed_obstacles','after_fixed_obstacles') or not isinstance(self.source_kind,str) or not self.source_kind.strip():
            raise ValueError('An irradiance port needs its explicit obstacle stage and origin.')


def c5_aggregate_coefficient(factor):
    """Name the simplified aggregate coefficient, without asserting F.1 identity."""
    if not isinstance(factor,Real) or isinstance(factor,(bool,np.bool_)) or not 0<=factor<=.75:
        raise ValueError('The C.5 simplified aggregate coefficient must lie in [0,0.75].')
    return ObstacleCoefficient((float(factor),),'aggregate_total','CZ264_Annex5_C5_simplified')


def _coefficient_values(coefficient, count):
    values=coefficient.values
    if len(values)==1:
        return values*count
    if len(values)!=count:
        raise ValueError('Obstacle coefficient and irradiance clocks differ.')
    return values


def apply_aggregate_coefficient(port, coefficient):
    """Apply a TOTAL ratio exactly once; a direct coefficient is rejected.

    The returned port deliberately contains only total irradiance. A weighted
    total ratio alone does not identify the remaining beam/diffuse split.
    """
    if not isinstance(port,IrradiancePort) or not isinstance(coefficient,ObstacleCoefficient):
        raise ValueError('Use explicit irradiance and coefficient types.')
    if port.stage!='before_fixed_obstacles':
        raise ValueError('Fixed obstacles have already been applied to this irradiance port.')
    if coefficient.kind!='aggregate_total':
        raise ValueError('A direct-component coefficient cannot be applied as a total ratio.')
    factors=_coefficient_values(coefficient,len(port.total_w_m2))
    return IrradiancePort(tuple(i*f for i,f in zip(port.total_w_m2,factors)),
        'after_fixed_obstacles',coefficient.source_kind)


def annex_f_weighted_factor(direct_and_circumsolar_w_m2, remaining_diffuse_w_m2, coefficient):
    """Literal Eq F.1 arithmetic, preserving the named radiation boundary.

    The direct term includes circumsolar radiation, as specified by F.1's
    method-1 boundary. The result is a TOTAL ratio. It cannot be passed to a
    direct-only Eq69 port as though it were the component coefficient.
    Night-time zero/zero follows the public EPB shading workbook's value 0;
    the resulting incident flux is zero under either conventional ratio.
    """
    direct=_finite_series(direct_and_circumsolar_w_m2,name='Direct and circumsolar irradiance')
    diffuse=_finite_series(remaining_diffuse_w_m2,name='Remaining diffuse irradiance')
    if len(direct)!=len(diffuse):
        raise ValueError('Annex F component clocks differ.')
    if not isinstance(coefficient,ObstacleCoefficient) or coefficient.kind!='direct_component' or coefficient.direct_basis!='beam_and_circumsolar':
        raise ValueError('Annex F requires a direct-and-circumsolar coefficient, not a total ratio or pure-beam coefficient.')
    factors=_coefficient_values(coefficient,len(direct))
    try:
        before=tuple(math.fsum((b,d)) for b,d in zip(direct,diffuse))
        after=tuple(math.fsum((f*b,d)) for b,d,f in zip(direct,diffuse,factors))
    except OverflowError as exc:
        raise ValueError('Annex F component summation overflowed.') from exc
    if any(not math.isfinite(v) for v in (*before,*after)):
        raise ValueError('Annex F component summation overflowed.')
    aggregate=ObstacleCoefficient(tuple(a/b if b else 0. for a,b in zip(after,before)),
        'aggregate_total','ISO52016_AnnexF_EqF1')
    port=IrradiancePort(after,'after_fixed_obstacles','ISO52016_AnnexF_EqF1')
    return dict(coefficient=aggregate,incident=port,
        direct_after_fixed_w_m2=tuple(f*b for f,b in zip(factors,direct)),
        remaining_diffuse_w_m2=diffuse,
        source_direct_basis='beam_and_circumsolar',
        coefficient_equivalence='weighted_total_ratio_only_not_Eq69_direct_coefficient',
        legal_operator_choice_fully_verified=False,
        detailed_obstacle_geometry_verified=False)


def monthly_irradiance_ratios(unshaded_w_m2, shaded_w_m2, period_hours):
    unshaded = _finite_series(unshaded_w_m2, name='Unshaded irradiance')
    shaded = _finite_series(shaded_w_m2, name='Shaded irradiance')
    hours = tuple(period_hours)
    if (any(type(count) is not int or count <= 0 for count in hours)
            or sum(hours) != len(unshaded) or len(unshaded) != len(shaded)):
        raise ValueError('Měsíční činitel stínění vyžaduje úplné a shodné časové řady.')
    start = 0
    monthly = []
    for count in hours:
        end = start + count
        before = math.fsum(unshaded[start:end])/1000.
        after = math.fsum(shaded[start:end])/1000.
        monthly.append(dict(unshaded_kwh_m2=before, shaded_kwh_m2=after,
                            total_irradiation_ratio=after/before if before else 0.))
        start = end
    return monthly
