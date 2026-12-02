"""Original implementation of bounded ISO 6946 Annex F calculations.

Read-only ČAS review: ČSN EN ISO 6946:2020, catalogue 510854, pp. 38–42.
No protected prose, material defaults, rain data or installation classification.
Explicit recessed/perpendicular and fully penetrating oblique geometries
follow the reviewed final F.5; a full 3D thermal bridge remains external.
"""
import math
from typing import Literal,Union
from pydantic import Field
from .models import Model
from .penb_normative import Basis


class AirVoids(Model):
    method: Literal['air_voids_f2']
    installation_level: Literal[0,1,2]
    insulation_layer_id: str
    homogeneous_reference_section_id: str


class PointFasteners(Model):
    method: Literal['fasteners_point_f3_1']
    density_per_m2: float = Field(ge=0,le=1e5)
    point_transmittance_w_k: float = Field(ge=0,le=10)
    counted_in_base_model: Literal[False]


class ThroughFasteners(Model):
    method: Literal['fasteners_full_f3_2']
    penetration: Literal['full_perpendicular']
    insulation_layer_id: str
    homogeneous_reference_section_id: str
    conductivity_w_mk: float = Field(gt=0,le=1000)
    cross_section_m2: float = Field(gt=0,le=1)
    density_per_m2: float = Field(ge=0,le=1e5)
    counted_in_base_model: Literal[False]
    both_ends_touch_metal_cladding: bool
    only_crosses_unfilled_cavity: bool


class RecessedFasteners(ThroughFasteners):
    method: Literal['fasteners_recessed_f3_2']
    penetration: Literal['recessed_perpendicular']
    penetrated_length_m: float = Field(gt=0,le=5)


class ObliqueFasteners(ThroughFasteners):
    method: Literal['fasteners_oblique_f3_2']
    penetration: Literal['full_oblique']
    penetrated_length_m: float = Field(gt=0,le=100)
    angle_from_normal_deg: float = Field(gt=0,lt=89)


class InvertedRoof(Model):
    method: Literal['inverted_xps_f4']
    insulation_material: Literal['XPS']
    season: Literal['heating']
    insulation_layer_id: str
    rainfall_mm_day: float = Field(ge=0,le=500)
    rainfall_basis: Basis
    water_factor_w_day_m2k_mm: float = Field(ge=0,le=.04)
    water_factor_basis: Basis


Calculation=Union[AirVoids,PointFasteners,ThroughFasteners,RecessedFasteners,ObliqueFasteners,InvertedRoof]


def calculate(model,assembly,grid,total_resistance):
    """F.2/F.3 reference R excludes bridges; it is not the combined mean R."""
    kind=model.method
    if isinstance(model,PointFasteners):
        return dict(method=kind,delta_u_w_m2k=model.density_per_m2*model.point_transmittance_w_k,
            clause='F.3.1 / (F.4)',scope='Externally established ISO 10211 point transmittance; its own 3D calculation is not implemented.')
    try:j=next(i for i,l in enumerate(assembly.layers) if l.id==model.insulation_layer_id)
    except StopIteration:raise ValueError('Korekce odkazuje na neexistující izolační vrstvu.')
    if isinstance(model,InvertedRoof):
        values=[row[j] for row in grid]
        if any(not math.isclose(v,values[0],rel_tol=1e-12,abs_tol=0) for v in values):
            raise ValueError('Větev obrácené střechy vyžaduje souvislou homogenní vrstvu XPS.')
        if any(s.materials[model.insulation_layer_id].kind in ['solid_metal','air_layer'] for s in assembly.sections):
            raise ValueError('Korekce obrácené střechy vyžaduje XPS, nikoli kov nebo vzduchovou vrstvu.')
        r1=values[0];rt=total_resistance
        return dict(method=kind,delta_u_w_m2k=model.rainfall_mm_day*model.water_factor_w_day_m2k_mm*(r1/rt)**2,
            affected_resistance_m2k_w=r1,reference_resistance_m2k_w=rt,clause='F.4.1–F.4.2 / (F.6)',
            scope='Heating-season XPS correction with explicit local rainfall and assessed water factor; no climatic or product defaults.')
    try:i=next(i for i,s in enumerate(assembly.sections) if s.id==model.homogeneous_reference_section_id)
    except StopIteration:raise ValueError('Korekce vyžaduje existující výslovnou homogenní cestu bez tepelných mostů.')
    r1=grid[i][j]
    rt=assembly.surface_resistance_inside_m2k_w+assembly.surface_resistance_outside_m2k_w+math.fsum(grid[i])
    if assembly.sections[i].materials[model.insulation_layer_id].kind in ['solid_metal','air_layer']:
        raise ValueError('Zvolená homogenní cesta korekce musí obsahovat tepelnou izolaci, nikoli kov nebo vzduchovou vrstvu.')
    common=dict(method=kind,affected_resistance_m2k_w=r1,reference_resistance_m2k_w=rt,
        reference_section_id=model.homogeneous_reference_section_id,insulation_layer_id=model.insulation_layer_id)
    if isinstance(model,AirVoids):
        coefficient={0:0.,1:.01,2:.04}[model.installation_level]
        return dict(**common,delta_u_w_m2k=coefficient*(r1/rt)**2,coefficient_w_m2k=coefficient,clause='F.2.2 / (F.3)',
            scope='Installation level must be established from evidence; the program does not classify workmanship.')
    if model.both_ends_touch_metal_cladding:
        raise ValueError('Spoj obou kovových opláštění vyžaduje ISO 10211, nikoli přibližnou korekci kotev.')
    if model.only_crosses_unfilled_cavity or model.conductivity_w_mk<1:
        return dict(**common,delta_u_w_m2k=0.,clause='F.3.2 / exclusions',
            scope='Explicit exclusion: unfilled cavity or fastener conductivity below 1 W/(m K).')
    thickness=assembly.layers[j].thickness_m
    if thickness is None:raise ValueError('Přibližná korekce průchozích kotev vyžaduje tloušťku izolační vrstvy.')
    length=thickness;alpha=.8;affected=r1
    if isinstance(model,RecessedFasteners):
        length=model.penetrated_length_m
        if length>thickness:raise ValueError('Zapuštěná kolmá kotva nesmí mít délku průniku větší než tloušťka izolace.')
        material=assembly.sections[i].materials[model.insulation_layer_id]
        if material.kind!='solid_nonmetal' or material.conductivity_w_mk is None:
            raise ValueError('Zapuštěná kotva vyžaduje výslovnou návrhovou vodivost homogenní izolace pro odpor proniknuté části.')
        alpha=.8*length/thickness
        affected=length/material.conductivity_w_mk
    elif isinstance(model,ObliqueFasteners):
        length=model.penetrated_length_m
        geometrical=thickness/math.cos(math.radians(model.angle_from_normal_deg))
        if not math.isclose(length,geometrical,rel_tol=1e-10,abs_tol=1e-12):
            raise ValueError('Délka šikmé kotvy odporuje úhlu a tloušťce izolace; rozpor nelze nahradit kolmou délkou.')
    common['affected_resistance_m2k_w']=affected
    return dict(**common,delta_u_w_m2k=alpha*model.conductivity_w_mk*model.cross_section_m2*model.density_per_m2/length*(affected/rt)**2,
        coefficient=alpha,insulation_thickness_m=thickness,penetrated_length_m=length,
        clause='F.3.2 / (F.5), '+model.penetration,
        scope='Explicit geometry and homogeneous bridge-free resistance; two metal claddings require ISO 10211 and a tapered layer requires a separately assessed correction.')
