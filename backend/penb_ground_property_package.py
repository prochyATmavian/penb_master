"""Literal ISO52016 Eq48 consumer for a complete source-owned ground package.

This is an input/operand contract, not a basement spatial model. In particular
it never infers independent floor/wall packages from a whole-basement U. The
source-owned package and any allocation still need independent authentication
and verification before PENB acceptance. No production default is modified.
"""
import hashlib
import json
import math
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

VERSION = 'iso52016-source-owned-ground-property-package-1'
WEIGHTS = dict(I=(0., 0., 1.), E=(1., 0., 0.), IE=(.5, 0., .5), D=(.25, .5, .25), M=(0.,1.,0.))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def context_digest(*, calculation_role, current_zone):
    """Hash the rebuilt physical input without a recursively embedded package.

    Include the complete zone (ISO13370 source book, every physical face,
    capacity, gains, weather and temperature calendar, including warmup).
    This opt-in package field is removed to avoid a recursive hash. Only the
    nonnumeric zone provenance locator ("project revision N") is omitted:
    recording prepared inputs advances revision without changing physics.
    Separately validated signed system heat is a right-hand-side input of
    the room solver and does not replace the ground package's source data.
    The zone source SHA/title/edition and the complete ground source remain.
    A new role/R/C/area/film/calendar therefore needs a new package even when
    the old aggregate U happens to remain unchanged.
    """
    if calculation_role not in ('actual', 'classification', 'requirement'):
        raise ValueError('A source ground context requires its current role and zone identifier.')
    raw = current_zone.model_dump(mode='json') if hasattr(current_zone, 'model_dump') else dict(current_zone)
    raw.pop('ground_source_packages', None)
    raw.pop('signed_room_system_heat', None)
    if raw.pop('active_ground_airflow_seed', None) is not None:
        raw.pop('active_ahu_supply', None)
    if isinstance(raw.get('source_basis'),dict):
        raw['source_basis']={key:value for key,value in raw['source_basis'].items() if key!='locator'}
    if not raw.get('id') or not raw.get('ground') or not raw.get('surfaces') or not raw.get('hours'):
        raise ValueError('A source ground context requires its complete current physical zone and hourly climate/calendar.')
    if raw['ground'].get('method')=='ISO13370-source-numerical-ground-domain-1':
        # The optional B7 transform appends adiabatic copies of partitions.
        # They are not physical ground operands and cannot invalidate a
        # complete external ground-domain result. All other zone/climate and
        # source inputs remain bound exactly as before.
        raw['surfaces']=[s for s in raw['surfaces'] if s['boundary']!='adiabatic']
    return _digest(dict(schema='rebuild.penb.ground-semantic-context/v1',calculation_role=calculation_role, zone=raw))


def virtual_boundary_temperature(element, *, month, hour_of_year):
    hourly = element.get('hourly_virtual_temperature_c')
    return hourly[hour_of_year] if hourly is not None else element['monthly'][month - 1]['virtual_temperature_c']


def build_for_zone(zone, *, calculation_role):
    """Fresh typed-zone consumer used before the existing matrix assembly."""
    raw = zone.model_dump(mode='json') if hasattr(zone, 'model_dump') else dict(zone)
    selected = raw.get('ground_source_packages')
    if selected is None:
        return None
    if not selected:
        raise ValueError('A selected source ground route cannot have an empty property package inventory.')
    if raw.get('ground_hourly_interface') is not None or (raw.get('ground') or {}).get('hourly_resistance_mapping') is not None:
        raise ValueError('Source ground packages and another physical/effective hourly ground selector are mutually exclusive.')
    physical = [s for s in raw['surfaces'] if s['boundary'] == 'ground']
    if any(s['kind'] != 'opaque' or s.get('window_solar_transmittance', 0) != 0 for s in physical):
        raise ValueError('A source ground package cannot create a glazed or solar ground path.')
    projected = [{key: row[key] for key in Face.model_fields} for row in physical]
    source = raw['ground']
    if not source.get('ground_conductivity_w_mk') or not source.get('ground_volumetric_capacity_j_m3k'):
        raise ValueError('A source-owned ground package requires the current physical soil R/C source operands.')
    for record in selected:
        package = Package.model_validate(record)
        if (not math.isclose(package.half_metre_ground_resistance_m2k_w,
                .5/source['ground_conductivity_w_mk'], rel_tol=1e-12, abs_tol=1e-10) or
                not math.isclose(package.half_metre_ground_capacity_j_m2k,
                .5*source['ground_volumetric_capacity_j_m3k'], rel_tol=1e-12, abs_tol=1e-7)):
            raise ValueError('Source ground package half-metre soil R/C differs from the current physical soil source.')
        key = 'wall_interior_surface_resistance_m2k_w' if package.ground_role == 'wall' else 'interior_surface_resistance_m2k_w'
        if source.get('method')!='ISO13370-source-numerical-ground-domain-1' and (key not in source or not math.isclose(package.static_interior_resistance_m2k_w,
                source[key], rel_tol=0, abs_tol=1e-10)):
            raise ValueError('Source package static film differs from the actual ISO13370 source film; hourly films remain separate.')
    return build(selected, projected, calculation_role=calculation_role,
        source_model_sha256=context_digest(calculation_role=calculation_role, current_zone=raw))


def preparation_contexts(cases_by_role):
    """Public preview operands, not guessed complete normative packages.

    Returns source context hashes and current physical operands only. Missing
    U/virtualR/virtualT/allocation/source-basis values must be prepared by the
    extractor/specialist; they are deliberately not manufactured here.
    """
    rows = {}
    for role, case in cases_by_role.items():
        if case is None:
            continue
        raw = case.model_dump(mode='json') if hasattr(case, 'model_dump') else case
        zones = {}
        for zone in raw['zones']:
            faces = [s for s in zone['surfaces'] if s['boundary'] == 'ground']
            if not faces:
                continue
            source = zone['ground']
            zones[zone['id']] = dict(calculation_role=role,
                source_model_sha256=context_digest(calculation_role=role,current_zone=zone),
                useful_area_m2=zone['floor_area_m2'],
                current_ground_source_input=source,
                physical_faces=[{key: face[key] for key in Face.model_fields} for face in faces],
                hourly_context_sha256=_digest(zone['hours']),
                missing_source_fields=['source_basis','scope','allocation_basis_if_component',
                    'u_ground_w_m2k','effective_resistance_m2k_w','virtual_layer_resistance_m2k_w',
                    'monthly_ground_and_edge_flows','monthly_virtual_temperatures'],
                package_source_claims_are_not_accepted_physics=True)
        rows[role] = zones
    return dict(schema='rebuild.penb.explicit-ground-preparation/v1',contexts_by_role=rows,
        context_policy=dict(schema='rebuild.penb.ground-semantic-context/v1',
            excluded_fields=['ground_source_packages','zone.source_basis.locator','signed_room_system_heat',
                'active_ground_airflow_seed','active_ahu_supply when active_ground_airflow_seed is present'],
            source_SHA_ground_source_and_all_physical_hourly_operands_preserved=True),
        package_schema=Package.model_json_schema(),
        whole_basement_to_face_map_inferred=False,solver_calls=0,
        complete_package_generated=False,whole_PENB_acceptance=False,can_issue=False)


class MonthlyBoundary(Model):
    month: int = Field(ge=1, le=12)
    internal_temperature_c: float = Field(ge=-80, le=80)
    whole_scope_ground_heat_flow_w: float = Field(ge=-1e9, le=1e9)
    # Explicit edge flow already separated by the source AnnexF package.
    # Its derivation is not invented here from an ambiguous monthly/annual psi.
    separately_removed_edge_heat_flow_w: float = Field(ge=-1e9, le=1e9)
    virtual_temperature_c: float = Field(ge=-1000, le=1000)


class NumericalHourlyBoundary(Model):
    domain_id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    internal_temperatures_c: list[float] = Field(min_length=8760,max_length=8760)
    ground_heat_flow_without_edge_w: list[float] = Field(min_length=8760,max_length=8760)


class Package(Model):
    id: str = Field(min_length=1, max_length=100)
    calculation_role: Literal['actual', 'classification', 'requirement']
    # Bind to the freshly rebuilt role input; copied actual Tv cannot be
    # accepted for a changed reference merely by changing a display name.
    source_model_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    source_basis: Basis
    scope: Literal['single_slab', 'heated_basement_whole', 'heated_basement_component', 'numerical_ground_component']
    ground_role: Literal['floor', 'wall', 'whole_basement']
    member_face_ids: list[str] = Field(min_length=1, max_length=10000)
    allocation_description: str | None = Field(default=None, min_length=5, max_length=2000)
    allocation_basis: Basis | None = None
    area_m2: float = Field(gt=0, le=1e6)
    u_ground_w_m2k: float = Field(gt=0, le=20)
    static_interior_resistance_m2k_w: float = Field(gt=0, le=2)
    physical_construction_resistance_m2k_w: float = Field(gt=0, le=100)
    effective_resistance_m2k_w: float = Field(gt=0, le=10000)
    half_metre_ground_resistance_m2k_w: float = Field(gt=0, le=100)
    half_metre_ground_capacity_j_m2k: float = Field(gt=0, le=1e8)
    virtual_layer_resistance_m2k_w: float = Field(gt=0, le=10000)
    virtual_layer_capacity_j_m2k: Literal[0.]
    construction_capacity_j_m2k: float = Field(ge=0, le=1e8)
    mass_class: Literal['I', 'E', 'IE', 'D', 'M']
    monthly: list[MonthlyBoundary] = Field(min_length=12, max_length=12)
    numerical_hourly: NumericalHourlyBoundary | None = Field(default=None,exclude_if=lambda value: value is None)
    physical_f3_circuit_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Explicit ISO 13370 Annex F.1 physical layer allocation for a numerical F.3 contact; effective resistance still serves Eq.20 independently.')

    @model_validator(mode='after')
    def scope_and_equations(self):
        if len(set(self.member_face_ids)) != len(self.member_face_ids) or any(not key for key in self.member_face_ids):
            raise ValueError('Ground package physical face identifiers must be nonempty and unique.')
        if [row.month for row in self.monthly] != list(range(1, 13)):
            raise ValueError('The source ground package must contain all twelve months in chronological order.')
        if self.numerical_hourly is not None and self.scope!='numerical_ground_component':
            raise ValueError('Hodinový okraj F.3 vyžaduje skutečnou komponentu numerické zemní domény.')
        if self.physical_f3_circuit_basis is not None and self.numerical_hourly is None:
            raise ValueError('Fyzické rozdělení uzlových odporů F.3 vyžaduje hodinové řešení stejné numerické zemní plochy.')
        if self.scope == 'heated_basement_whole':
            if self.ground_role != 'whole_basement':
                raise ValueError('A whole-basement package cannot be relabelled as an independent physical floor or wall.')
        elif self.ground_role not in (['floor'] if self.scope == 'single_slab' else ['floor', 'wall']):
            raise ValueError('Ground package role differs from its declared spatial scope.')
        component = self.scope in ('heated_basement_component','numerical_ground_component')
        if component != (self.allocation_description is not None and self.allocation_basis is not None):
            raise ValueError('A basement component package requires an explicitly sourced allocation description; other scopes do not select a component allocation.')
        if not component and (self.allocation_description is not None or self.allocation_basis is not None):
            raise ValueError('An allocation field cannot silently convert an aggregate/slab package into independent basement faces.')
        effective = 1/self.u_ground_w_m2k - self.static_interior_resistance_m2k_w
        virtual = effective - self.physical_construction_resistance_m2k_w - self.half_metre_ground_resistance_m2k_w
        if not math.isclose(self.effective_resistance_m2k_w, effective, rel_tol=1e-12, abs_tol=1e-10):
            raise ValueError('ISO13370 Eq20 requires effective Rc=1/U-static Rsi; physical Rf is a different operand.')
        if not math.isclose(self.virtual_layer_resistance_m2k_w, virtual, rel_tol=1e-12, abs_tol=1e-10):
            raise ValueError('AnnexF.1 retains physical Rf and the half-metre soil R; virtual resistance cannot be clipped or compensated.')
        for row in self.monthly:
            expected = row.internal_temperature_c - (
                row.whole_scope_ground_heat_flow_w - row.separately_removed_edge_heat_flow_w
            )/(self.area_m2*self.u_ground_w_m2k)
            if not math.isclose(row.virtual_temperature_c, expected, rel_tol=1e-12, abs_tol=1e-9):
                raise ValueError('AnnexF.2 virtual temperature must retain the same source area/U/monthly heat-flow scope.')
        return self


class Face(Model):
    id: str = Field(min_length=1, max_length=100)
    ground_role: Literal['floor', 'wall']
    area_m2: float = Field(gt=0, le=1e6)
    resistance_m2k_w: float = Field(gt=0, le=100)
    capacity_j_m2k: float = Field(ge=0, le=1e8)
    mass_class: Literal['I', 'E', 'IE', 'D', 'M']
    hci_w_m2k: float = Field(gt=0, le=1000)
    hri_w_m2k: float = Field(ge=0, le=1000)


def build(packages: list[Package | dict], faces: list[Face | dict], *,
          calculation_role: Literal['actual', 'classification', 'requirement'],
          source_model_sha256: str):
    """Validate original source package and construct literal kernel operands.

    Only ordinary physical faces are consumable; an aggregate basement is
    intentionally refused at this boundary until its spatial mapping is
    supplied. Package validation alone is not validation of that mapping.
    """
    selected = [Package.model_validate(row) for row in packages]
    physical = [Face.model_validate(row) for row in faces]
    if not selected or not physical:
        raise ValueError('Explicit source-owned ground packages and physical faces are required.')
    if len({p.id for p in selected}) != len(selected) or len({f.id for f in physical}) != len(physical):
        raise ValueError('A source package and a physical ground face must each occur exactly once.')
    all_members = [key for p in selected for key in p.member_face_ids]
    if len(set(all_members)) != len(all_members) or set(all_members) != {f.id for f in physical}:
        raise ValueError('Each physical ground face must belong to exactly one complete source package.')
    by_id = {f.id: f for f in physical}
    elements = {}; audit_rows = []
    for package in selected:
        if package.calculation_role != calculation_role or package.source_model_sha256 != source_model_sha256:
            raise ValueError('Ground source package belongs to a different current actual/reference input.')
        if package.scope == 'heated_basement_whole':
            raise ValueError('Whole-basement U/R/C/Tv cannot be independently instantiated on floor/wall faces without a source-owned spatial mapping.')
        members = [by_id[key] for key in package.member_face_ids]
        if not math.isclose(math.fsum(f.area_m2 for f in members), package.area_m2, rel_tol=0, abs_tol=1e-7):
            raise ValueError('Source ground package area differs from its original physical face inventory.')
        rc = (package.physical_construction_resistance_m2k_w if package.physical_f3_circuit_basis is not None
              else package.effective_resistance_m2k_w)
        rg = package.half_metre_ground_resistance_m2k_w
        weights = WEIGHTS[package.mass_class]
        conductances = [2/rg, 1/(rc/4 + rg/2), 2/rc, 4/rc]
        capacities = [0., package.half_metre_ground_capacity_j_m2k,
                      *(package.construction_capacity_j_m2k*w for w in weights)]
        hourly = package.numerical_hourly
        if hourly is not None:
            conductance = package.area_m2*package.u_ground_w_m2k
            hourly_boundary = tuple(t-q/conductance for t,q in zip(hourly.internal_temperatures_c,
                hourly.ground_heat_flow_without_edge_w,strict=True))
            if any(not math.isfinite(t) or not -1000<=t<=1000 for t in hourly_boundary):
                raise ValueError('Numerický hodinový okraj F.3 je mimo rozsah přenosové teploty.')
        for face in members:
            if (face.ground_role != package.ground_role or
                    face.mass_class != package.mass_class or
                    not math.isclose(face.resistance_m2k_w, package.physical_construction_resistance_m2k_w, rel_tol=0, abs_tol=1e-10) or
                    not math.isclose(face.capacity_j_m2k, package.construction_capacity_j_m2k, rel_tol=0, abs_tol=1e-7)):
                raise ValueError('Ground source package physical R/C/role differs from its current physical face.')
            elements[face.id] = dict(method=VERSION, source_package_id=package.id,
                area_m2=face.area_m2, nodal_floor_resistance_m2k_w=rc,
                physical_construction_resistance_m2k_w=face.resistance_m2k_w,
                half_metre_ground_resistance_m2k_w=rg,
                half_metre_ground_capacity_j_m2k=package.half_metre_ground_capacity_j_m2k,
                virtual_layer_resistance_m2k_w=package.virtual_layer_resistance_m2k_w,
                inter_node_conductance_w_m2k=conductances.copy(),
                node_capacity_j_m2k=capacities.copy(),
                exterior_boundary_conductance_w_m2k=1/package.virtual_layer_resistance_m2k_w,
                monthly=[row.model_dump(mode='json') for row in package.monthly],
                **(dict(hourly_virtual_temperature_c=hourly_boundary) if hourly is not None else {}),
                static_rsi_m2k_w=package.static_interior_resistance_m2k_w,
                hourly_rsi_m2k_w=1/(face.hci_w_m2k+face.hri_w_m2k),
                no_solar_or_sky_forcing=True)
        audit_rows.append(dict(package_id=package.id, scope=package.scope,
            area_m2=package.area_m2, package_sha256=_digest(package.model_dump(mode='json')),
            allocation_description=package.allocation_description,
            allocation_source_claim_authenticated=False,
            literal_local_Eq48_operator_verified=True))
        if hourly is not None:
            audit_rows[-1].update(numerical_hourly_boundary_method='ISO13370 Annex F.3',
                numerical_domain_id=hourly.domain_id, numerical_source_basis=hourly.source_basis.model_dump(mode='json'))
        if package.physical_f3_circuit_basis is not None:
            assembled_r = (package.static_interior_resistance_m2k_w + sum(1/h for h in conductances)
                           + package.virtual_layer_resistance_m2k_w)
            if not math.isclose(1/assembled_r, package.u_ground_w_m2k, rel_tol=1e-10):
                raise ArithmeticError('Ustálená vodivost sestavené sítě F.3 neodpovídá předanému U.')
            audit_rows[-1].update(literal_local_Eq48_operator_verified=False,
                nodal_layer_mapping='ISO13370_F1_physical_construction_separate_from_soil_and_virtual_layer',
                steady_u_using_declared_film_w_m2k=1/assembled_r,
                physical_f3_circuit_basis=package.physical_f3_circuit_basis.model_dump(mode='json'))
    audit = dict(method=VERSION, calculation_role=calculation_role,
        source_model_sha256=source_model_sha256, packages=audit_rows,
        source_faces_sha256=_digest([f.model_dump(mode='json') for f in physical]),
        source_owned_property_equations_and_inventory_verified=True,
        whole_basement_to_face_allocation_derived=False,
        independent_ground_dynamic_validation_performed=False,
        mandatory_Czech_ground_default_selected=False,
        production_default_modified=False, whole_PENB_acceptance=False, can_issue=False)
    audit['observation_sha256'] = _digest(audit)
    return dict(elements=elements, audit=audit)
