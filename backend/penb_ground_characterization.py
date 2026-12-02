"""Steady standardized ground transmission for Uem, separate from annual use.

CSN730540-4 H.1/H.2 selects HT consistently with ISO13789; its 9.1/9.2
characterization conditions use steady ISO13370 Hg with soil lambda=2.
That condition is not an instruction to replace the physical soil in the
ISO52016 annual model. Only the local scalar copy below is transformed.
No protected standard text is copied into the module or calculation export.
"""
import hashlib
import math

from . import epb_ground, penb_ground_allocation, penb_ground_basement

POLICY = 'ISO13789:2017-9.2-standardized-ground-Hg'
CONDUCTIVITY_W_MK = 2.0
SOURCE_CLAUSES = [
    'CSN73 0540-4:2005 H.1.1/H.2.1/H.2.2(e), B.5.1; catalogue72542',
    'CSN EN ISO13789:2019 7.4,9.1/9.2; catalogue507363 (ISO2017)',
    'CSN EN ISO13370:2019 steady ground/slab/basement coefficients; catalogue508211',
    'Vyhlaska264/2020 amended222/2024 Annex1(4-6): separate reference floor minimum',
]


def _sha(model):
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def element(ground, role=None,*,face_id=None):
    """Return one steady ground U and its purpose/source audit, without mutation.

    No hourly solver, virtual boundary, heat capacity or physical case is
    replaced. Allocated rooms retain one whole slab and its physical perimeter.
    Unsupported types/roles fail explicitly rather than using a working b=0.5.
    """
    from .penb_ground_numerical_domain import Domain,characterization
    if isinstance(ground,Domain):return characterization(ground,face_id)
    if not isinstance(ground, (epb_ground.ISOSlab,
            penb_ground_basement.Basement, penb_ground_allocation.AllocatedSlab)):
        raise ValueError('Standardizované Uem vyžaduje výslovný model zeminy ISO13370.')
    before = _sha(ground)
    copy = ground.model_copy(deep=True)
    physical = (ground.allocation.slab if isinstance(ground, penb_ground_allocation.AllocatedSlab)
        else ground)
    scalar = (copy.allocation.slab if isinstance(copy, penb_ground_allocation.AllocatedSlab)
        else copy)
    scalar.ground_conductivity_w_mk = CONDUCTIVITY_W_MK
    # Recheck the existing Annex-D insulation domain against the derived
    # characterization soil, not only against the original annual soil.
    if any(e.conductivity_w_mk >= CONDUCTIVITY_W_MK for e in scalar.edge_insulation):
        raise ValueError('Okrajová izolace musí být méně vodivá i než standardizovaná zemina 2 W/(m·K).')
    if isinstance(copy, penb_ground_basement.Basement):
        if copy.operation != 'heated' or role not in ['floor', 'wall']:
            raise ValueError('Tato skalární větev suterénu vyžaduje vytápěný provoz a část floor nebo wall.')
        # Only steady fields are consumed. The existing component calculator's
        # periodic diagnostics are not inputs to this characterization.
        steady = penb_ground_basement.calculate(copy)
        u = steady['basement_floor_u_w_m2k' if role == 'floor' else 'basement_wall_u_w_m2k']
        area = copy.area_m2 if role == 'floor' else copy.exposed_perimeter_m * copy.basement_depth_m
    else:
        if role not in [None, 'floor']:
            raise ValueError('Celá deska nebo její přidělená místnost nemá samostatnou zemní stěnu.')
        geometry = epb_ground.steady_geometry(scalar)
        u = geometry['u_ground_w_m2k']
        area = scalar.area_m2
        if isinstance(copy, penb_ground_allocation.AllocatedSlab):
            allocation = copy.allocation
            edge_area = math.fsum(r.area_m2 for r in allocation.rooms.values() if r.region == 'perimeter')
            central_area = math.fsum(r.area_m2 for r in allocation.rooms.values() if r.region == 'central')
            edge_width = edge_area / scalar.exposed_perimeter_m
            df = geometry['equivalent_thickness_m']
            characteristic = geometry['characteristic_dimension_m']
            edge_share = edge_area / (central_area * (edge_width + df) / (.5 * characteristic + df) + edge_area)
            room = allocation.rooms[copy.zone_id]
            fraction = (edge_share * room.area_m2 / edge_area if room.region == 'perimeter'
                else (1 - edge_share) * room.area_m2 / central_area)
            u = scalar.area_m2 * u * fraction / room.area_m2
            area = room.area_m2
    after = _sha(ground)
    if before != after:
        raise ArithmeticError('Skalární přepočet Uem nesmí změnit fyzický roční model zeminy.')
    if not math.isfinite(u) or u <= 0:
        raise ValueError('Standardizovaný zemní součinitel musí být konečný a kladný.')
    audit = dict(policy=POLICY,purpose='standardized_transmission_coefficient_for_Uem',
        annual_ground_conductivity_w_mk=physical.ground_conductivity_w_mk,
        characterization_ground_conductivity_w_mk=CONDUCTIVITY_W_MK,
        annual_input_before_sha256=before,annual_input_after_sha256=after,
        scalar_derived_input_sha256=_sha(copy),physical_annual_input_changed=False,
        hourly_resistances_capacities_and_boundaries_changed=False,
        standard_condition_is_measured_soil_value=False,
        reference_floor_minimum_applied_here=False,
        source_clauses=list(SOURCE_CLAUSES),role=role or 'floor',
        model_method=ground.method,can_issue=False)
    return dict(u_ground_w_m2k=u,area_m2=area,characterization_audit=audit)


def buffer_ground(zone, surfaces):
    """Reduce the ground exits of one explicitly modelled buffer, not its ceiling."""
    from .penb_ground_numerical_domain import Domain

    ground = zone.ground
    if isinstance(ground, Domain):
        if (set(ground.participating_zone_ids) != {zone.id} or
                any(face.physical_boundary_category != 'direct_ground' for face in ground.physical_declarations.values())):
            raise ValueError(f'{zone.id}: společná numerická zemina vyžaduje úplnou víceuzlovou vazbu. Souhrnné U stropu se nesmí použít jako další zemní výstup.')
    elif isinstance(ground, penb_ground_allocation.AllocatedSlab):
        raise ValueError(f'{zone.id}: podíly společné desky nemohou nahradit tepelnou vazbu různě temperovaných prostorů.')
    elif not isinstance(ground, (epb_ground.ISOSlab, penb_ground_basement.Basement)):
        raise ValueError(f'{zone.id}: zemní výstup návrhové sítě vyžaduje doložený model ISO 13370.')
    terms = {}
    for surface in surfaces:
        result = element(ground, surface.ground_role, face_id=surface.id)
        terms[surface.id] = dict(conductance_w_k=surface.area_m2*result['u_ground_w_m2k'],
            characterization_audit=result['characterization_audit'])
    return dict(conductance_w_k=math.fsum(term['conductance_w_k'] for term in terms.values()), faces=terms,
        outside_exits_belong_to_basement_path=isinstance(ground, penb_ground_basement.Basement))
