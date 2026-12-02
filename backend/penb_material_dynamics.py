"""Source-bound plane-layer dynamic properties, ISO13786:2017 clauses7/8.

This is a component property calculation, not an hourly building solver.
Its capacity is never silently assigned to ISO52016 air/furniture or C_R165.
The supplied edition prints arg(Z12) in Eq26. The physical cross-admittance
phase arg(Y12) is therefore exposed in a separate namespace, not substituted.
"""
import cmath
import hashlib
import math
from pathlib import Path
from typing import Literal, Annotated

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

VERSION = 'iso13786-plane-layer-properties-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE_SHA256 = '3a8b99c8afc21608c48a956635576e6e5c0409f1962789d87b61baa7a4bbdb22'


class SolidLayer(Model):
    kind: Literal['solid']
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    thickness_m: float = Field(gt=0, le=20)
    conductivity_w_mk: float = Field(gt=0, le=1000)
    density_kg_m3: float = Field(gt=0, le=100000)
    specific_heat_j_kgk: float = Field(gt=0, le=100000)


class ResistanceLayer(Model):
    """Explicit plane air-cavity/contact R, with no invented material storage."""
    kind: Literal['massless_resistance']
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    resistance_m2k_w: float = Field(gt=0, le=1000)


Layer = Annotated[SolidLayer | ResistanceLayer, Field(discriminator='kind')]


class Request(Model):
    method: Literal['ISO13786:2017-plane-homogeneous-layers']
    name: str = Field(min_length=1, max_length=200)
    source_basis: Basis
    input_status: Literal['documented', 'synthetic_control', 'assumed']
    component_use: Literal['envelope', 'internal_partition']
    area_m2: float = Field(gt=0, le=1000000)
    period_s: float = Field(gt=0, le=1000000000)
    layer_order: Literal['inside_to_outside']
    surface_resistance_inside_m2k_w: float = Field(ge=0, le=1000)
    surface_resistance_outside_m2k_w: float = Field(ge=0, le=1000)
    surface_resistance_basis: Basis
    layers: list[Layer] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def identity(self):
        if len({layer.id for layer in self.layers}) != len(self.layers):
            raise ValueError('Each physical layer requires a unique ID.')
        if not any(isinstance(layer, SolidLayer) for layer in self.layers):
            raise ValueError('A dynamic component needs at least one declared solid layer.')
        return self


def _mul(a, b):
    return [[sum(a[i][k]*b[k][j] for k in range(2)) for j in range(2)] for i in range(2)]


def _resistance(r):
    return [[1+0j, -complex(r)], [0j, 1+0j]]


def _layer(layer, period):
    if isinstance(layer, ResistanceLayer):
        return _resistance(layer.resistance_m2k_w), {'id': layer.id, 'storage_j_m2k': 0.0, 'massless': True}
    volumetric = layer.density_kg_m3*layer.specific_heat_j_kgk
    delta = math.sqrt(layer.conductivity_w_mk*period/(math.pi*volumetric))
    xi = layer.thickness_m/delta
    if xi > 300:
        raise ValueError('Layer attenuation exceeds this finite-double matrix implementation; no clipping is applied.')
    gamma = complex(1, 1)/delta
    z = gamma*layer.thickness_m
    co, si = cmath.cosh(z), cmath.sinh(z)
    matrix = [[co, -si/(layer.conductivity_w_mk*gamma)], [-layer.conductivity_w_mk*gamma*si, co]]
    return matrix, dict(id=layer.id, periodic_penetration_depth_m=delta,
                        thickness_over_penetration_depth=xi,
                        storage_j_m2k=layer.thickness_m*volumetric, massless=False)


def _complex(z):
    return dict(real=z.real, imag=z.imag, modulus=abs(z), argument_rad=cmath.phase(z))


def _phase(z, *, nonpositive=False):
    argument = cmath.phase(z)
    if nonpositive:
        return argument-2*math.pi if argument > 0 else argument
    return argument+2*math.pi if argument < 0 else argument


def _properties(layers, period, rsi, rse):
    matrix = [[1+0j, 0j], [0j, 1+0j]]
    layer_audit = []
    for layer in layers:
        z, audit = _layer(layer, period)
        # Eq16: layer1 is inside; later/outside matrices multiply on the left.
        matrix = _mul(z, matrix)
        layer_audit.append(audit)
    surface_matrix = matrix
    matrix = _mul(_resistance(rse), _mul(matrix, _resistance(rsi)))
    a, b, c, d = matrix[0][0], matrix[0][1], matrix[1][0], matrix[1][1]
    if b == 0 or any(not math.isfinite(v.real) or not math.isfinite(v.imag) for row in matrix for v in row):
        raise ValueError('Non-finite or singular transfer matrix; no computed property is returned.')
    omega = 2*math.pi/period
    y11, y22, y12 = -a/b, -d/b, -1/b
    determinant = a*d-b*c
    if not all(math.isfinite(v.real) and math.isfinite(v.imag) for v in (y11, y22, y12, determinant)):
        raise ValueError('Transfer-property arithmetic exceeds a finite-double result; no clipping is applied.')
    total_r = math.fsum([rsi, rse, *[(layer.thickness_m/layer.conductivity_w_mk if isinstance(layer, SolidLayer)
                     else layer.resistance_m2k_w) for layer in layers]])
    u0 = 1/total_r
    return dict(
        matrix=matrix, surface_matrix=surface_matrix, layers=layer_audit,
        Y11=y11, Y22=y22, Y12=y12,
        kappa_inside=abs((a-1)/b)/omega, kappa_outside=abs((d-1)/b)/omega,
        steady_u=u0, decrement=abs(y12)/u0,
        determinant=determinant,
        printed_eq26_shift_s=period/(2*math.pi)*_phase(b, nonpositive=True),
        physical_cross_admittance_shift_s=period/(2*math.pi)*_phase(y12, nonpositive=True),
        inside_admittance_shift_s=period/(2*math.pi)*_phase(y11),
        outside_admittance_shift_s=period/(2*math.pi)*_phase(y22))


def calculate(case: Request):
    case = Request.model_validate(case.model_dump(mode='json') if isinstance(case, Model) else case)
    r = _properties(case.layers, case.period_s, case.surface_resistance_inside_m2k_w,
                    case.surface_resistance_outside_m2k_w)
    reverse = _properties(list(reversed(case.layers)), case.period_s,
                          case.surface_resistance_inside_m2k_w, case.surface_resistance_outside_m2k_w)
    bare = _properties(case.layers, case.period_s, 0., 0.)
    def encode_matrix(matrix):
        return [[_complex(z) for z in row] for row in matrix]
    return dict(
        engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        source_pdf_sha256=SOURCE_SHA256,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        source_basis=case.source_basis.model_dump(mode='json'),
        name=case.name, input_status=case.input_status, component_use=case.component_use,
        period_s=case.period_s, area_m2=case.area_m2,
        surface_resistance_inside_m2k_w=case.surface_resistance_inside_m2k_w,
        surface_resistance_outside_m2k_w=case.surface_resistance_outside_m2k_w,
        surface_resistance_basis=case.surface_resistance_basis.model_dump(mode='json'),
        layer_order='inside_to_outside', layer_inventory=[v.model_dump(mode='json') for v in case.layers],
        layer_audit=r['layers'], environment_to_environment_matrix=encode_matrix(r['matrix']),
        surface_to_surface_matrix=encode_matrix(r['surface_matrix']),
        reversed_layers_same_boundary_films_matrix=encode_matrix(reverse['matrix']),
        matrix_determinant=_complex(r['determinant']),
        steady_u_w_m2k=r['steady_u'], periodic_thermal_transmittance=_complex(r['Y12']),
        inside_admittance=_complex(r['Y11']), outside_admittance=_complex(r['Y22']),
        decrement_factor=r['decrement'],
        inside_areal_heat_capacity_j_m2k=r['kappa_inside'],
        outside_areal_heat_capacity_j_m2k=r['kappa_outside'],
        inside_heat_capacity_j_k=r['kappa_inside']*case.area_m2,
        outside_heat_capacity_j_k=r['kappa_outside']*case.area_m2,
        surface_to_surface_areal_capacity_j_m2k=dict(inside=bare['kappa_inside'], outside=bare['kappa_outside']),
        total_physical_material_capacity_j_m2k=math.fsum(a['storage_j_m2k'] for a in r['layers']),
        phases=dict(
            source_literal_eq26_Z12_shift_s=r['printed_eq26_shift_s'],
            source_literal_eq26_Z12_shift_hours=r['printed_eq26_shift_s']/3600,
            physical_Y12_response_shift_s=r['physical_cross_admittance_shift_s'],
            physical_Y12_response_shift_hours=r['physical_cross_admittance_shift_s']/3600,
            inside_admittance_lead_s=r['inside_admittance_shift_s'],
            outside_admittance_lead_s=r['outside_admittance_shift_s'],
            namespace_note='Printed Eq26 arg(Z12) and physical arg(Y12) are distinct and never silently substituted; positive=lead, negative=lag.'),
        modified_internal_partition_admittance=(dict(inside=_complex(r['Y11']-r['Y12']), outside=_complex(r['Y22']-r['Y12']))
                                               if case.component_use == 'internal_partition' else None),
        report_scope=dict(source_clauses=['ISO13786:2017 3.2, 6.3-6.5,7.2-7.5,8.2,9'],
            thermal_bridges_included=False, plane_homogeneous_layers_only=True,
            reference_CR165_or_ISO52016_air_capacity_modified=False,
            full_building_or_native_validation=False, can_issue=False))


class EffectiveThicknessRequest(Model):
    """Explicit AnnexC.2.4 choice; not an automatic national default."""
    source_basis: Basis
    method: Literal['ISO13786:2017-C2.4-effective-thickness']
    period_s: Literal[3600, 86400, 604800]
    layers_from_side_of_interest: list[SolidLayer] = Field(min_length=1, max_length=100)
    first_thermal_insulation_layer_id: str | None
    insulation_inventory_basis: Basis
    excluded_noncomponent_coatings_confirmed: Literal[True]
    surface_resistance_m2k_w: float = Field(ge=0, le=1000)
    overlying_negligible_mass_resistance_m2k_w: float = Field(ge=0, le=1000)


def simplified_capacity(case: EffectiveThicknessRequest):
    case = EffectiveThicknessRequest.model_validate(case.model_dump(mode='json') if isinstance(case, Model) else case)
    layers = case.layers_from_side_of_interest
    if len({x.id for x in layers}) != len(layers):
        raise ValueError('Duplicate physical layers in effective thickness inventory.')
    if case.first_thermal_insulation_layer_id is not None and case.first_thermal_insulation_layer_id not in {x.id for x in layers}:
        raise ValueError('The explicitly identified insulation layer is not in this component.')
    total = math.fsum(layer.thickness_m for layer in layers)
    before_insulation = 0.
    for layer in layers:
        if layer.id == case.first_thermal_insulation_layer_id:
            break
        before_insulation += layer.thickness_m
    maximum = {3600:.02, 86400:.1, 604800:.25}[case.period_s]
    effective = min(total/2, before_insulation, maximum)
    depth, capacity, parts = 0., 0., []
    for layer in layers:
        used = max(0., min(layer.thickness_m, effective-depth))
        contribution = used*layer.density_kg_m3*layer.specific_heat_j_kgk
        capacity += contribution
        parts.append(dict(id=layer.id, included_thickness_m=used, capacity_j_m2k=contribution))
        depth += layer.thickness_m
    omega = 2*math.pi/case.period_s
    resistance = case.surface_resistance_m2k_w+case.overlying_negligible_mass_resistance_m2k_w
    corrected = capacity/math.sqrt(1+(omega*capacity*resistance)**2)
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256, source_pdf_sha256=SOURCE_SHA256,
        method=case.method, source_basis=case.source_basis.model_dump(mode='json'),
        period_s=case.period_s,
        effective_thickness_m=effective, maximum_effective_thickness_m=maximum,
        half_component_thickness_m=total/2, thickness_before_insulation_m=before_insulation,
        uncorrected_areal_capacity_j_m2k=capacity,
        surface_corrected_areal_capacity_j_m2k=corrected, included_layers=parts,
        C5_corrected_symbol='omega squared per ISO13786 corrected version2018-03',
        method_choice_and_inventory_require_source=True, product_characterization=False,
        reference_CR165_or_hourly_state_modified=False, can_issue=False)
