"""Whole installed skylight on its projected thermal-model aperture."""
import math
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from .models import Model
from .penb_facet_shadows import ShadowGeometry, sunlit_fractions
from .penb_normative import Basis


DETAILED_OBSTACLES = 'ISO52016-C5b-AnnexF-documented-facet-shading'


class FacetShading(Model):
    source_basis: Basis
    sun_geometry_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    sunlit_fraction: list[Annotated[float, Field(strict=True, ge=0, le=1)]] = Field(
        min_length=8760, max_length=8760,
        description='Podíl čisté plochy osluněné přímým zářením v každé hodině. Zahrnuje sjednocený stín všech pevných překážek včetně vzájemného stínění.')


class OpticalFacet(Model):
    azimuth_deg: float = Field(ge=0, lt=360)
    tilt_deg: float = Field(ge=0, le=90)
    net_glazing_area_m2: float = Field(gt=0, le=1e5)
    glass_g_at_normal_incidence: float = Field(ge=0, le=1)
    incidence_correction_factor: float = Field(gt=0, le=1)
    fixed_obstacles: FacetShading | None = Field(default=None, exclude_if=lambda value: value is None)

    def plane(self):
        return f'projected_skylight_a{self.azimuth_deg:.17g}t{self.tilt_deg:.17g}'


class ProjectedSkylightOptics(Model):
    method: Literal['ISO52016-Eq69-C5-unobstructed-glazing-facets',
                    'ISO52016-C5b-AnnexF-documented-facet-shading']
    source_basis: Basis
    facets: list[OpticalFacet] = Field(min_length=1, max_length=24)
    shadow_geometry: ShadowGeometry | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def obstacle_scope(self):
        detailed = self.method == DETAILED_OBSTACLES
        if self.shadow_geometry is not None:
            if not detailed or any(facet.fixed_obstacles is not None for facet in self.facets):
                raise ValueError('Geometrii stínění světlíku lze použít jen v C.5(b) bez předpočítaných řad.')
            if len(self.shadow_geometry.facet_vertices_m) != len(self.facets):
                raise ValueError('Geometrie stínění musí pokrýt každou optickou rovinu právě jednou.')
        elif any((facet.fixed_obstacles is not None) != detailed for facet in self.facets):
            raise ValueError('Podrobná volba C.5(b) vyžaduje geometrii nebo doloženou řadu oslunění pro každou rovinu světlíku.')
        return self


class ProjectedSkylight(Model):
    projected_area_m2: float = Field(gt=0, le=1e5)
    heat_transfer_area_m2: float = Field(gt=0, le=1e5)
    declared_u_w_m2k: float = Field(gt=0, le=20)
    declared_area_basis: Literal['projection_in_envelope_plane', 'heat_transfer_surface']
    complete_installed_assembly_including_any_curb: Literal[True]
    declared_for_actual_installed_inclination: Literal[True]
    installed_envelope_plane_tilt_deg: float = Field(ge=0, le=90)
    vertical_translucent_area_m2: float = Field(ge=0, le=1e5)
    vertical_opaque_area_m2: float = Field(ge=0, le=1e5)
    source_basis: Basis
    uniform_projection_allocation_basis: Basis | None = None
    optics: ProjectedSkylightOptics | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doložené nezastíněné plochy jednotlivých rovin skla bez vzájemného stínění; orientace od severu. Při dělení musí podklad doložit i poměrné rozdělení optiky.')

    @model_validator(mode='after')
    def area_conservation(self):
        if self.heat_transfer_area_m2 < self.projected_area_m2:
            raise ValueError('Teplosměnná plocha celé sestavy světlíku musí pokrýt její průmět.')
        if self.vertical_translucent_area_m2 + self.vertical_opaque_area_m2 > self.heat_transfer_area_m2:
            raise ValueError('Svislé plochy světlíku překračují celou teplosměnnou plochu.')
        if self.optics is not None:
            total = math.fsum(facet.net_glazing_area_m2 for facet in self.optics.facets)
            vertical = math.fsum(facet.net_glazing_area_m2 for facet in self.optics.facets if facet.tilt_deg >= 60.)
            if total > self.heat_transfer_area_m2 + 1e-8 or vertical > self.vertical_translucent_area_m2 + 1e-8:
                raise ValueError('Čisté optické plochy světlíku překračují doložené teplosměnné nebo svislé průsvitné plochy.')
        return self


def bind(document, declarations, geometry_audit):
    """Match each whole declaration to the original, possibly split, aperture."""
    from . import roof_openings
    from .penb_measures_proposals import _original_sources

    if not declarations:
        return {}
    report = roof_openings.compile(document)
    lights = {row['source_opening_id']: row for row in report['lights']}
    projected = {row['id'] for row in report['openings'] if row['representation'] in (
        'horizontal_projected_rooflight_equivalent', 'coplanar_gable_rooflight')}
    opening_areas = {row['source_opening']: row['area_m2'] for row in geometry_audit['openings']}
    by_piece = {}
    for skylight_id, declaration in declarations.items():
        light = lights.get(skylight_id)
        if light is None or not set(light['opening_ids']) <= projected.intersection(opening_areas):
            raise ValueError(f'{skylight_id}: deklarace průmětu vyžaduje původní světlík a všechny jeho průmětné otvory.')
        pieces = light['opening_ids']
        if len(pieces)>1 and declaration.uniform_projection_allocation_basis is None:
            raise ValueError(f'{skylight_id}: rozdělený světlík vyžaduje doložené rozdělení prostupu podle ploch průmětu.')
        area = math.fsum(opening_areas[key] for key in pieces)
        if not math.isclose(area, declaration.projected_area_m2, rel_tol=1e-6, abs_tol=1e-6):
            raise ValueError(f'{skylight_id}: doložený průmět neodpovídá ploše otvoru odečtené ze střechy.')
        try:
            _original_sources(document, declaration.source_basis.sha256)
            allocation = declaration.uniform_projection_allocation_basis
            if allocation is not None and allocation.sha256 != declaration.source_basis.sha256:
                _original_sources(document, allocation.sha256)
            if declaration.optics is not None:
                _original_sources(document, declaration.optics.source_basis.sha256)
                for sha in {facet.fixed_obstacles.source_basis.sha256 for facet in declaration.optics.facets
                            if facet.fixed_obstacles is not None}:
                    _original_sources(document, sha)
                if declaration.optics.shadow_geometry is not None:
                    _original_sources(document, declaration.optics.shadow_geometry.source_basis.sha256)
        except ValueError as error:
            raise ValueError(f'{skylight_id}: chybí původní podklad sestavy, její optiky nebo stínění.') from error
        for key in pieces:
            by_piece[key] = (skylight_id, declaration, area)
    return by_piece


def prepare_detailed_obstacles(declarations, solar):
    """Bind each facet's geometric coefficient to Annex F component irradiation."""
    from . import penb_solar_shading as shading
    from .penb_project_adapter import digest

    detailed = {key: decl.optics for key, decl, _ in declarations.values()
                if decl.optics is not None and decl.optics.method == DETAILED_OBSTACLES}
    if not detailed:
        return {}
    if 'plane_components' not in solar:
        raise ValueError('Podrobné stínění světlíku vyžaduje složkovou transpozici ozáření.')
    geometry = solar['geometry']
    clock_sha = digest({key: geometry[key] for key in ('altitude_deg', 'azimuth_north_clockwise_deg')})
    audit = {}
    for skylight_id, optics in detailed.items():
        shadow_geometry = optics.shadow_geometry
        computed = (sunlit_fractions(shadow_geometry, optics.facets,
                    geometry['altitude_deg'], geometry['azimuth_north_clockwise_deg'])
                    if shadow_geometry is not None else None)
        geometry_sha = digest(shadow_geometry.model_dump(mode='json')) if shadow_geometry is not None else None
        for number, facet in enumerate(optics.facets):
            choice = facet.fixed_obstacles
            if computed is None:
                if choice.sun_geometry_sha256 != clock_sha:
                    raise ValueError(f'{skylight_id}: stínění roviny {number+1} neodpovídá hodinové geometrii Slunce ({clock_sha}).')
                series = choice.sunlit_fraction
                basis = choice.source_basis
                coefficient_origin = 'source_documented_facet_shadow_union'
            else:
                series = next(computed)
                basis = shadow_geometry.source_basis
                coefficient_origin = 'source_bound_opaque_polygon_projection'
            base = facet.plane()
            factor = shading.ObstacleCoefficient(tuple(series), 'direct_component',
                coefficient_origin, 'beam_and_circumsolar')
            component = solar['plane_components'][base]
            irradiance = shading.annex_f_weighted_factor(component['direct_and_circumsolar_w_m2'],
                component['diffuse_w_m2'], factor)['incident'].total_w_m2
            values = list(irradiance)
            plane = base + '__annex_f_' + digest((skylight_id, number, clock_sha, series))[:18]
            solar['planes'][plane] = values
            audit[skylight_id, number] = dict(incident_plane=plane, unshaded_plane=base,
                method=DETAILED_OBSTACLES, sun_geometry_sha256=clock_sha,
                source_basis=basis.model_dump(mode='json'),
                sunlit_fraction_sha256=digest(series), shaded_irradiance_sha256=digest(values))
            if geometry_sha is not None:
                audit[skylight_id, number].update(geometry_sha256=geometry_sha,
                    coefficient_origin=coefficient_origin)
    return audit


def optical_gain(physical, planes, *, reference_optics=None, manual_reference_blind=False):
    """Reduce sum(A_glass*g*F_w*I) to an equivalent projected hourly plane."""
    from . import penb_shading

    gain = np.zeros(8760)
    audit = []
    for facet in physical['optical_facets']:
        incidence = np.asarray(planes[facet['incident_plane']], dtype=float)
        g = facet['glass_g_at_normal_incidence'] if reference_optics is None else .5
        fw = (facet['incidence_correction_factor'] if reference_optics is None
              else reference_optics.incidence_correction_factor)
        orientation = penb_shading.reference_orientation(facet['azimuth_deg'], facet['tilt_deg'])
        shade = 1.
        if manual_reference_blind and orientation['eligible']:
            factors = penb_shading.manual_factors(np.concatenate((incidence[-744:], incidence)))['factors']
            shade = np.asarray(factors[744:])
        watts = facet['net_glazing_area_m2'] * g * fw * incidence * shade
        gain += watts
        audit.append(dict(facet, reference_orientation=orientation, effective_g=g*fw,
            annual_incident_kwh_m2=float(incidence.sum()/1000), annual_transmitted_kwh=float(watts.sum()/1000),
            active_blind_hours=int(np.count_nonzero(shade < 1.))))
    return (gain/physical['projected_area_m2']).tolist(), audit


def physical_values(declaration, compiled_area, whole_compiled_area):
    share = compiled_area / whole_compiled_area
    source_area = (declaration.projected_area_m2 if declaration.declared_area_basis == 'projection_in_envelope_plane'
                   else declaration.heat_transfer_area_m2)
    heat_transfer_area = declaration.heat_transfer_area_m2 * share
    conductance = declaration.declared_u_w_m2k * source_area * share
    return dict(projected_area_m2=compiled_area, heat_transfer_area_m2=heat_transfer_area,
        system_boundary_area_m2=compiled_area,
        u_on_projection_w_m2k=conductance/compiled_area, u_on_heat_transfer_area_w_m2k=conductance/heat_transfer_area,
        conductance_w_k=conductance, area_ratio=heat_transfer_area/compiled_area,
        vertical_translucent_area_m2=declaration.vertical_translucent_area_m2*share,
        vertical_opaque_area_m2=declaration.vertical_opaque_area_m2*share,
        source_basis=declaration.source_basis.model_dump(mode='json'), declared_area_basis=declaration.declared_area_basis,
        installed_envelope_plane_tilt_deg=declaration.installed_envelope_plane_tilt_deg,
        uniform_projection_allocation_basis=(declaration.uniform_projection_allocation_basis.model_dump(mode='json')
                                             if declaration.uniform_projection_allocation_basis is not None else None),
        source_locator='ČSN 73 0540-2:2025 čl. 5.2.8',
        system_boundary_source='ČSN 73 0331-1:2020 D.2 a ČSN 73 0540-4:2005 H.1.1, H.2.1')


def technical_requirement(physical, design_indoor_c):
    from decimal import Decimal
    from .penb_reference_values import construction_temperature_factor, round_changed_element_u

    required = 1.50
    if not 18 <= design_indoor_c <= 22:
        required = round_changed_element_u(Decimal('1.50') * construction_temperature_factor(design_indoor_c))
    compared = round_changed_element_u(physical['u_on_heat_transfer_area_w_m2k'])
    return dict(design_indoor_c=design_indoor_c, requirement_on_heat_transfer_area_w_m2k=required,
        requirement_on_projection_w_m2k=required*physical['area_ratio'],
        assessed_on_heat_transfer_area_w_m2k=compared, satisfies_basic_thermal_limit=compared<=required,
        source_locator='ČSN 73 0540-2:2025 čl. 5.2.1, 5.2.6 a 5.2.8; tab. 1a')
