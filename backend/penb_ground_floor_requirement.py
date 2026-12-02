"""ČSN 73 0540-2:2025 §5.2.12 checks on an actual floor on ground."""
import math
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .models import Model
from .penb_normative import Basis


class EdgeSection(Model):
    arrangement: Literal['a_vertical_connected', 'b_external_horizontal_connected',
        'c_internal_horizontal_connected', 'd_without_continuity']
    perimeter_length_m: float = Field(gt=0, le=1e5)
    minimum_extent_m: float = Field(ge=0, le=100,
        description='Minimální doložený rozměr: a) pod horním lícem podlahové izolace; b) ven od vnějšího líce stěny; '
        'c) dovnitř od vnitřního líce stěny; d) dovnitř nebo ven od vnějšího líce stěny podle čl. 5.2.12.')


class EdgeZone(Model):
    maximum_construction_u_w_m2k: float = Field(gt=0, le=20)
    sections: list[EdgeSection] = Field(min_length=1, max_length=1000,
        description='Nonoverlapping sections covering the complete exposed floor perimeter. The source confirms the arrangement and connection at each section.')
    source_basis: Basis


class DocumentedFinding(Model):
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=4000)]
    source_basis: Basis


class NoHarmToAdjacentStructures(DocumentedFinding):
    kind: Literal['no_adverse_effect']
    adjacent_structures_or_documented_absence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=2000)]


class CondensateDrainage(DocumentedFinding):
    kind: Literal['drainage']
    drainage_destination: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=2000)]


class CondensationAlternative(Model):
    context_sha256: str = Field(pattern=r'^[0-9a-f]{64}$',
        description='Otisk posuzované skladby, geometrie a návrhových podmínek z náhledu kontroly podlahy.')
    equation_10_unattainable: DocumentedFinding
    function_under_surface_condensation: DocumentedFinding
    protection: Annotated[NoHarmToAdjacentStructures | CondensateDrainage, Field(discriminator='kind')]


class HumidityDesign(Model):
    indoor_air_temperature_c: float = Field(ge=-50, le=80)
    adjacent_ground_temperature_c: float = Field(ge=-60, le=40,
        description='Návrhová teplota zeminy pro rovnici (10) podle ČSN 73 0540-3.')
    source_basis: Basis
    condensation_alternative: CondensationAlternative | None = Field(default=None,
        exclude_if=lambda value: value is None)


class FloorCheck(Model):
    element_ids: list[str] = Field(min_length=1, max_length=10000)
    design_relative_humidity_percent: float = Field(ge=0, le=100)
    design_dew_point_c: float = Field(ge=-100, le=60)
    edge_zone: EdgeZone | None = None
    humidity_design: HumidityDesign | None = None
    source_basis: Basis

    @model_validator(mode='after')
    def unique_members(self):
        if len(set(self.element_ids)) != len(self.element_ids) or any(not key for key in self.element_ids):
            raise ValueError('Podlahové posouzení vyžaduje jedinečné neprázdné identifikátory prvků.')
        if (self.design_dew_point_c > 12) != (self.humidity_design is not None):
            raise ValueError('Rosný bod nad 12 °C vyžaduje samostatné návrhové teploty pro rovnici (10).')
        return self


def limits(indoor_c, source_basis):
    from . import penb_reference_values as values

    row = values.select(values.Selection(element='floor', adjacent='ground', source_basis=source_basis))
    required = row['required_un20_w_m2k']
    if not 18 <= indoor_c <= 22:
        required = values.round_changed_element_u(Decimal(str(required)) * values.construction_temperature_factor(indoor_c))
    return dict(required=required,
        recommended=values.changed_element_recommendation(row['recommended_u_w_m2k'], indoor_c),
        target_upper=values.changed_element_recommendation(.22, indoor_c),
        target_lower=values.changed_element_recommendation(.15, indoor_c))


def evaluate(check, *, full_u, indoor_c, outdoor_c, steady_u=None, exposed_perimeter_m=None,
             condensation_context_sha256=None):
    from .penb_reference_values import round_changed_element_u

    if (not all(math.isfinite(value) for value in (full_u, indoor_c, outdoor_c)) or full_u <= 0
            or indoor_c <= outdoor_c):
        raise ValueError('Kontrola podlahy vyžaduje platné U a doložené vzájemně slučitelné návrhové teploty.')
    humidity = check.humidity_design
    humidity_limit = None
    if humidity is not None:
        air = humidity.indoor_air_temperature_c
        adjacent = humidity.adjacent_ground_temperature_c
        if air <= adjacent or check.design_dew_point_c > air:
            raise ValueError('Rovnice (10) vyžaduje vzduch teplejší než přilehlá zemina a rosný bod nejvýše na teplotě vzduchu.')
        humidity_limit = .8 * (air - check.design_dew_point_c) / (.25 * (air - adjacent))
    elif check.design_relative_humidity_percent > 60:
        raise ValueError('Návrhová vlhkost nad 60 % s rosným bodem nejvýše 12 °C je mimo ověřený rozsah čl. 5.2.1 a 5.2.13.')
    edge = check.edge_zone
    used_indoor_c = min(25.3, max(13.1, indoor_c))
    equivalent_u = None
    edge_dimensions = []
    if edge is not None:
        if (steady_u is None or exposed_perimeter_m is None
                or not math.isfinite(steady_u) or steady_u <= 0
                or not math.isclose(math.fsum(s.perimeter_length_m for s in edge.sections),
                    exposed_perimeter_m, rel_tol=1e-9, abs_tol=1e-7)):
            raise ValueError('Okrajová větev vyžaduje ustálené U_g a doložené pokrytí celého exponovaného obvodu.')
        equivalent_u = steady_u * (used_indoor_c - outdoor_c) / (used_indoor_c - 5)
        for section in edge.sections:
            minimum = 2. if section.arrangement == 'd_without_continuity' else 1.
            edge_dimensions.append(dict(**section.model_dump(mode='json'), required_extent_m=minimum,
                passes=section.minimum_extent_m >= minimum))
    full_rounded = round_changed_element_u(full_u)
    edge_rounded = round_changed_element_u(edge.maximum_construction_u_w_m2k) if edge is not None else None
    comparisons = {}
    for name, limit in limits(indoor_c, check.source_basis).items():
        full_pass = full_rounded <= limit
        edge_pass = (edge_rounded <= limit and equivalent_u <= limit
                     and all(row['passes'] for row in edge_dimensions)) if edge is not None else None
        comparisons[name] = dict(limit_u_w_m2k=limit, full_floor_passes=full_pass,
            perimeter_option_passes=edge_pass, passes=full_pass or edge_pass is True)
    required = comparisons['required']
    humidity_audit = None
    if humidity is not None:
        eq10_passes = full_rounded <= humidity_limit
        exception = humidity.condensation_alternative
        if exception is not None and exception.context_sha256 != condensation_context_sha256:
            raise ValueError('Podklad ke kondenzaci nesouhlasí s aktuální skladbou, geometrií nebo návrhovými podmínkami.')
        # The selected documentary route requires the basic construction U
        # across the floor; an edge-only comparison cannot prove this input.
        exception_applied = exception is not None and not eq10_passes and required['full_floor_passes']
        humidity_passes = eq10_passes or exception_applied
        humidity_audit = dict(**humidity.model_dump(mode='json'), surface_resistance_m2k_w=.25,
            eq10_limit_u_w_m2k=humidity_limit, eq10_passes=eq10_passes, whole_floor_passes=humidity_passes,
            condensation_context_sha256=condensation_context_sha256,
            condensation_exception_assessed=exception is not None,
            condensation_exception_applied=exception_applied,
            acceptance_route='equation_10' if eq10_passes else 'documented_condensation_alternative' if exception_applied else 'not_satisfied',
            source_locator='ČSN 73 0540-2:2025 §5.2.13 (10), závěr na str. 17')
        required['passes_without_humidity_check'] = required['passes']
        required['full_floor_passes'] = required['full_floor_passes'] and humidity_passes
        if required['perimeter_option_passes'] is not None:
            required['perimeter_option_passes'] = required['perimeter_option_passes'] and humidity_passes
        required['passes'] = required['passes'] and humidity_passes
        required['limit_with_humidity_u_w_m2k'] = min(required['limit_u_w_m2k'], humidity_limit)
        if exception_applied:
            required['applied_condensation_alternative_limit_u_w_m2k'] = required['limit_u_w_m2k']
    return dict(source_locator='ČSN 73 0540-2:2025 §5.2.1–3, §5.2.6, §5.2.12 (9), tab. 1a',
        source_basis=check.source_basis.model_dump(mode='json'),
        full_floor_maximum_construction_u_w_m2k=full_u, full_floor_rounded_u_w_m2k=full_rounded,
        edge_maximum_construction_u_w_m2k=edge.maximum_construction_u_w_m2k if edge is not None else None,
        edge_rounded_u_w_m2k=edge_rounded, edge_sections=edge_dimensions,
        edge_source_basis=edge.source_basis.model_dump(mode='json') if edge is not None else None,
        design_indoor_c=indoor_c, design_outdoor_c=outdoor_c, design_indoor_used_in_eq9_c=used_indoor_c,
        design_relative_humidity_percent=check.design_relative_humidity_percent, design_dew_point_c=check.design_dew_point_c,
        steady_ground_u_w_m2k=steady_u, eq9_adjusted_u_w_m2k=equivalent_u,
        comparisons=comparisons, humidity_check=humidity_audit, statutory_requirement_comparison_changed=False)


def _physical_scope(zone):
    from .penb_ground_allocation import AllocatedSlab
    from .penb_ground_numerical_domain import Domain

    ground = zone.ground
    if isinstance(ground, AllocatedSlab):
        return 'allocated', ground.assembly_id
    if isinstance(ground, Domain):
        return 'numerical', ground.id
    return 'single_zone', zone.id


def _steady_operands(group, zones, face_ids, area, edge_zone, compiled):
    from . import epb_ground, penb_ground_allocation, penb_ground_basement, penb_ground_numerical_domain

    ground = zones[0].ground
    if isinstance(ground, penb_ground_allocation.AllocatedSlab):
        ground = ground.allocation.slab
    if isinstance(ground, (epb_ground.ISOSlab, penb_ground_basement.Basement)):
        if not math.isclose(area, ground.area_m2, rel_tol=1e-9, abs_tol=1e-7):
            raise ValueError('Plocha pro vztah (9) musí odpovídat celé fyzické podlaze v modelu ISO 13370.')
        if not ground.edge_insulation:
            raise ValueError('Ustálený model pro okrajovou větev musí zahrnovat fyzický detail okrajové izolace.')
        arrangements = {section.arrangement for section in edge_zone.sections}
        if len(arrangements) != 1:
            raise ValueError('Různé typy izolace po obvodu vyžadují numerické U_g celé podlahy, nikoli rozšíření nejsilnějšího detailu na celý obvod.')
        (arrangement,) = arrangements
        expected_layout = {'a_vertical_connected': ('vertical', None),
            'b_external_horizontal_connected': ('horizontal', 'external'),
            'c_internal_horizontal_connected': ('horizontal', 'internal')}.get(arrangement)
        if expected_layout is not None and not any((detail.orientation, detail.horizontal_location) == expected_layout
                for detail in ground.edge_insulation):
            raise ValueError('Doložený typ okrajové izolace neodpovídá fyzickému detailu ve výpočtu U_g.')
        if isinstance(ground, epb_ground.ISOSlab):
            steady_u = epb_ground.steady_geometry(ground)['u_ground_w_m2k']
        else:
            if ground.operation != 'heated':
                raise ValueError('Rovnice (9) vyžaduje přímou podlahu vytápěného prostoru, ne strop nad suterénem.')
            steady_u = penb_ground_basement.calculate(ground)['basement_floor_u_w_m2k']
        return steady_u, ground.exposed_perimeter_m, ground.ground_conductivity_w_mk, ground.method, [
            ground.source_basis, *(edge.source_basis for edge in ground.edge_insulation)]
    if isinstance(ground, penb_ground_numerical_domain.Domain):
        if (set(ground.participating_zone_ids) != {zone.id for zone in zones}
                or not math.isclose(area, ground.whole_domain_floor_area_m2, rel_tol=1e-9, abs_tol=1e-7)):
            raise ValueError('Numerické U_g pro (9) vyžaduje všechny podlahové plochy fyzické domény.')
        audited = compiled.get('source_ground_property_package_audit', {}).get('actual', {})
        if any(zone.id not in audited for zone in zones):
            raise ValueError('Chybí kontrola skutečných numerických zemních vstupů pro (9).')
        packages = [package for zone in zones for package in zone.ground_source_packages
                    if package.ground_role == 'floor']
        covered = [face for package in packages for face in package.member_face_ids]
        if len(covered) != len(face_ids) or set(covered) != face_ids:
            raise ValueError('Skutečné numerické U_g musí pokrývat každou přímou podlahovou plochu právě jednou.')
        u = math.fsum(package.area_m2 * package.u_ground_w_m2k for package in packages) / area
        sources = [ground.source_basis, ground.geometry_and_materials_basis, ground.allocation_basis]
        for package in packages:
            sources.extend((package.source_basis, package.allocation_basis))
        return u, ground.whole_domain_exposed_perimeter_m, ground.ground_conductivity_w_mk, ground.method, sources
    raise ValueError(f'{group[1]}: okrajová větev vyžaduje ustálený fyzický model podlahy podle ISO 13370.')


def bind_project(configuration, compiled, document):
    from .penb_measures_proposals import _original_sources
    from .penb_ground_numerical_domain import digest

    design = configuration.envelope_design
    if design is None or not design.ground_floor_checks:
        return {}
    zones = {zone.id: zone for zone in compiled['actual'].zones}
    eligible = {row['id']: row for row in compiled['envelope'] if row['boundary'] == 'Ground'
                and row['construction_kind'] == 'floor'
                and row.get('physical_boundary_category', 'direct_ground') == 'direct_ground'
                and row['zone_id'] not in (design.refrigerated_zones or {})
                and not zones[row['zone_id']].unconditioned and zones[row['zone_id']].heating_capacity_w > 0}
    groups = {}
    for face_id, row in eligible.items():
        groups.setdefault(_physical_scope(zones[row['zone_id']]), set()).add(face_id)
    source_tilts = {row['id']: row['exact_source_tilts_deg'] for row in compiled['reference_elements']}
    results = {}
    consumed = set()
    checked_source_hashes = set()
    for check_id, check in design.ground_floor_checks.items():
        face_ids = set(check.element_ids)
        if not face_ids <= eligible.keys() or face_ids & consumed:
            raise ValueError(f'{check_id}: kontrola vyžaduje přímé podlahy na zemině ve vytápěných zónách, každou nejvýše jednou.')
        if any(not source_tilts[key] or any(abs(tilt - 180) > 1e-8 for tilt in source_tilts[key]) for key in face_ids):
            raise ValueError(f'{check_id}: normová větev vyžaduje původní vodorovné podlahové plochy.')
        rows = [eligible[face_id] for face_id in check.element_ids]
        owners = list(dict.fromkeys(row['zone_id'] for row in rows))
        group = _physical_scope(zones[owners[0]])
        if groups[group] != face_ids:
            raise ValueError(f'{check_id}: kontrola vyžaduje všechny prvky jedné fyzické podlahy na zemině.')
        consumed.update(face_ids)
        temperatures = {design.zone_temperatures_c.get(zid) for zid in owners}
        if None in temperatures or len(temperatures) != 1:
            raise ValueError(f'{check_id}: chybí jedna společná doložená návrhová teplota posuzované podlahy.')
        (indoor_c,) = temperatures
        sources = [design.source_basis, check.source_basis]
        area = math.fsum(row['area_m2'] for row in rows)
        steady_u = perimeter = conductivity = method = None
        if check.edge_zone is not None:
            steady_u, perimeter, conductivity, method, ground_sources = _steady_operands(
                group, [zones[zid] for zid in owners], face_ids, area, check.edge_zone, compiled)
            sources.extend([check.edge_zone.source_basis, *ground_sources])
        condensation_context = None
        if check.humidity_design is not None:
            humidity = check.humidity_design
            sources.append(humidity.source_basis)
            condensation_context = digest(dict(geometry_sha256=compiled['geometry_audit']['xml_sha256'],
                indoor_c=indoor_c, outdoor_c=design.outdoor_temperature_c,
                elements=sorted(rows, key=lambda row: row['id']),
                constructions={row['construction']: configuration.constructions[row['construction']].model_dump(mode='json')
                    for row in rows}, check=check.model_dump(mode='json', exclude={'humidity_design': {'condensation_alternative'}})))
            exception = humidity.condensation_alternative
            if exception is not None:
                sources.extend((exception.equation_10_unattainable.source_basis,
                    exception.function_under_surface_condensation.source_basis, exception.protection.source_basis))
        hashes = {basis.sha256 for basis in sources if basis is not None}
        for sha in sorted(hashes - checked_source_hashes):
            try:
                _original_sources(document, sha)
            except ValueError as error:
                raise ValueError(f'{check_id}: chybí původní podklad kontroly podlahy {sha}.') from error
        checked_source_hashes.update(hashes)
        result = evaluate(check, full_u=max(row['u_w_m2k'] for row in rows), indoor_c=indoor_c,
            outdoor_c=design.outdoor_temperature_c, steady_u=steady_u, exposed_perimeter_m=perimeter,
            condensation_context_sha256=condensation_context)
        results[check_id] = dict(result, element_ids=check.element_ids, area_m2=area,
            exposed_perimeter_m=perimeter, actual_soil_conductivity_w_mk=conductivity,
            steady_ground_method=method, source_hashes=sorted(hashes))
    return results
