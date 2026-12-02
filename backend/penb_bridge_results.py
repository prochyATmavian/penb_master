"""ISO 10211 result decomposition, not a claimed 2-D/3-D field solver.

Current Czech adoption read through licensed Windows Reader: 2020, 510855,
11.1/(12), 11.2/(13,14), 12.3/(18), pp34–35. A numerical model's
applicability and validation remain source evidence, not inferred from L.
"""
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_opening_transmittance import digest
from .penb_constructions import Correction

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE=dict(standard='ČSN EN ISO10211:2020 / ISO10211:2017',catalogue='510855',
    sha256='5d45ba67a4897acffec5e4be612a4fbda70a0197c31e8411d3d0e3840a05ffcf',
    url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=510855',
    clauses=['11.1/(12)','11.2/(13,14)','12.3/(18)'],pages=[34,35])
Positive=Annotated[float,Field(gt=0,le=1e6)]
Signed=Annotated[float,Field(ge=-1e6,le=1e6)]


class Operand(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    u_w_m2k: Annotated[float,Field(gt=0,le=100)]


class Section(Operand):
    section_length_m: Positive


class Area(Operand):
    area_m2: Positive


class LinearContribution(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    psi_w_mk: Signed
    length_m: Positive


class Context(Model):
    source_basis: Basis
    dimension_system: Literal['internal','external']
    consistent_geometry_and_boundary_basis: Basis
    numerical_model_validation_basis: Basis
    environment_scope: Literal['one_declared_pair_of_environments_no_ground_interface']
    base_contributions_excluded_from_bridge: Literal[True]


class Linear(Context):
    method: Literal['ISO10211-linear-from-L2D']
    l2d_w_mk: Positive
    sections: list[Section] = Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def identifiers(self):
        if len({s.id for s in self.sections})!=len(self.sections):
            raise ValueError('Dílčí průřezy musí mít jedinečná ID; opakovaná cesta nesmí být odečtena dvakrát.')
        return self


class Point(Context):
    method: Literal['ISO10211-point-from-L3D']
    l3d_w_k: Positive
    areas: list[Area] = Field(min_length=1,max_length=1000)
    linear_contributions: list[LinearContribution] = Field(max_length=1000)
    residual_scope: Literal['one_isolated_point_bridge_after_all_area_and_line_terms']

    @model_validator(mode='after')
    def identifiers(self):
        ids=[s.id for s in self.areas+self.linear_contributions]
        if len(set(ids))!=len(ids):
            raise ValueError('Plošné a délkové příspěvky vyžadují jedinečná ID.')
        return self


def _evidence(r):
    raw=r.model_dump(mode='json')
    return dict(input=raw,input_sha256=digest(raw),implementation_sha256=IMPLEMENTATION_SHA256,
        source=SOURCE,numerical_field_solved_here=False,
        supplied_numerical_model_validated_here=False,whole_PENB_accepted=False,can_issue=False)


def linear(raw):
    r=Linear.model_validate(raw)
    rows=[dict(id=s.id,base_conductance_w_mk=s.u_w_m2k*s.section_length_m) for s in r.sections]
    base=math.fsum(s['base_conductance_w_mk'] for s in rows)
    value=r.l2d_w_mk-base
    return dict(**_evidence(r),method=r.method,psi_w_mk=value,
        base_conductance_w_mk=base,terms=rows,reconstructed_l2d_w_mk=base+value,
        negative_residual_clamped=False,formula='psi=L2D-sum(U_j*l_j)')


def point(raw):
    r=Point.model_validate(raw)
    areas=[dict(id=s.id,base_conductance_w_k=s.u_w_m2k*s.area_m2) for s in r.areas]
    lines=[dict(id=s.id,line_conductance_w_k=s.psi_w_mk*s.length_m) for s in r.linear_contributions]
    base=math.fsum(s['base_conductance_w_k'] for s in areas)
    line=math.fsum(s['line_conductance_w_k'] for s in lines)
    value=r.l3d_w_k-math.fsum([base,line])
    return dict(**_evidence(r),method=r.method,chi_w_k=value,areas=areas,lines=lines,
        base_conductance_w_k=base,line_conductance_w_k=line,
        reconstructed_l3d_w_k=math.fsum([base,line,value]),
        negative_residual_clamped=False,formula='chi=L3D-sum(U_i*A_i)-sum(psi_j*l_j)')


class PointFastener(Model):
    source_basis: Basis
    point_result: Point
    density_per_m2: Annotated[float,Field(ge=0,le=1e5)]
    applicability_to_the_actual_fastener_basis: Basis
    counted_in_base_model: Literal[False]


def fastener(raw):
    r=PointFastener.model_validate(raw)
    result=point(r.point_result)
    if not 0<=result['chi_w_k']<=10:
        raise ValueError('Tato bodová bilance není přípustným kladným χ izolované kotvy pro korekci ISO6946; záporný most nelze oříznout.')
    raw=r.model_dump(mode='json')
    basis=dict(title='ISO10211 isolated-fastener result decomposition',edition='2026-11-01',
        sha256=digest(dict(request=raw,implementation=IMPLEMENTATION_SHA256)),
        locator='ISO10211 11.2/(14); request SHA256 '+digest(raw))
    correction=Correction.model_validate(dict(kind='mechanical_fasteners',status='calculated',
        basis=basis,note='Source-bound isolated fastener chi; all area/line terms subtracted; not counted in base assembly.',
        calculation=dict(method='fasteners_point_f3_1',density_per_m2=r.density_per_m2,
            point_transmittance_w_k=result['chi_w_k'],counted_in_base_model=False)))
    return dict(**_evidence(r),point_result=result,correction=correction.model_dump(mode='json'),
        delta_u_w_m2k=r.density_per_m2*result['chi_w_k'],
        original_applicability_basis=r.applicability_to_the_actual_fastener_basis.model_dump(mode='json'),
        source_geometry_or_mesh_approval_inferred=False)


OPERATORS={'thermal_bridge_linear_iso10211':(Linear,linear),
    'thermal_bridge_point_iso10211':(Point,point),
    'construction_point_fastener_iso10211':(PointFastener,fastener)}
