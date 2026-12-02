"""Source-owned EN ISO 12631 whole assemblies and their Czech U limits."""
import hashlib
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_facet_shadows import ApertureShadowGeometry
from .penb_normative import Basis
from .penb_reference_values import (GEOMETRY_ANGLE_EPS_DEG, changed_element_recommendation,
    construction_temperature_factor, round_changed_element_u)


class AreaTerm(Model):
    kind: Literal['glazing', 'panel', 'frame', 'mullion', 'transom', 'thermal_joint']
    area_m2: float = Field(gt=0, le=1e6)
    u_w_m2k: float = Field(gt=0, le=100)


class LinearTerm(Model):
    kind: Literal['frame_glazing', 'mullion_glazing', 'transom_glazing', 'mullion_panel', 'transom_panel',
                  'mullion_frame', 'transom_frame', 'thermal_joint']
    length_m: float = Field(gt=0, le=1e6)
    psi_w_mk: float = Field(ge=-100, le=100)


class JointFilling(Model):
    area_term_id: str = Field(min_length=1,
        description='ID zasklení nebo neprůsvitné výplně v plošných členech téhož dílce.')
    model_area_m2: float = Field(gt=0, le=1e6,
        description='Plocha výplně v modelovaném detailu. U plošné metody bez spoje, u délkové až k dělicí linii spoje.')


class JointAreas(Model):
    model_joint_area_m2: float = Field(gt=0, le=1e6)
    installed_joint_area_m2: float = Field(gt=0, le=1e6)


class JointLengths(Model):
    model_length_m: float = Field(gt=0, le=1e6)
    installed_length_m: float = Field(gt=0, le=1e6)


class ThermalJointFlow(Model):
    source_basis: Basis
    source_method: Literal['iso10211_iso10077_2_2d', 'iso10211_iso10077_2_3d', 'iso12567_1_test']
    adiabatic_cutoffs: Literal[True]
    screws_2d: Literal['none', 'annex_e'] | None = Field(default=None, exclude_if=lambda value: value is None,
        description='U 2D výpočtu potvrďte nepřítomnost šroubů nebo jejich zahrnutí podle přílohy E.')
    total_heat_flow_w: float = Field(gt=0, le=1e9,
        description='Celkový ustálený tepelný tok v W přes celý doložený detail mezi adiabatickými řezy.')
    temperature_difference_k: float = Field(gt=0, le=200,
        description='Kladná velikost rozdílu vnitřní a venkovní teploty ve zdrojovém výpočtu nebo měření.')
    fillings: tuple[JointFilling, JointFilling]
    dimensions: JointAreas | JointLengths

    @model_validator(mode='after')
    def check_screws(self):
        if (self.source_method == 'iso10211_iso10077_2_2d') != (self.screws_2d is not None):
            raise ValueError('Způsob zohlednění šroubů podle přílohy E se dokládá právě pro 2D výpočet spoje LOP.')
        return self

    def result(self, area_terms, method):
        dimensions = self.dimensions
        if (method == 'single_area') != isinstance(dimensions, JointAreas):
            raise ValueError('Rozměry tepelného spoje LOP musejí odpovídat zvolené plošné nebo délkové metodě.')
        filling_conductances = []
        for filling in self.fillings:
            area = area_terms.get(filling.area_term_id)
            if area is None or area.kind not in {'glazing', 'panel'}:
                raise ValueError('Obě výplně spoje LOP musejí odkazovat na zadané zasklení nebo neprůsvitný panel.')
            filling_conductances.append(filling.model_area_m2 * area.u_w_m2k)
        detail_h = self.total_heat_flow_w / self.temperature_difference_k
        if not math.isfinite(detail_h):
            raise ValueError('Měrný prostup zdrojového detailu LOP musí být konečný.')
        first_h, second_h = filling_conductances
        joint_h = math.fsum((detail_h, -first_h, -second_h))
        if isinstance(dimensions, JointAreas):
            coefficient = joint_h / dimensions.model_joint_area_m2
            if not math.isfinite(coefficient) or coefficient < 0:
                raise ValueError('Plošný součinitel U tepelného spoje LOP musí být konečný a nezáporný.')
            installed_h = coefficient * dimensions.installed_joint_area_m2
            result = dict(source_locator='ČSN EN ISO 12631:2019 čl. 7.3.2.2.2 (1), (2)',
                u_w_m2k=coefficient, installed_area_m2=dimensions.installed_joint_area_m2)
        else:
            coefficient = joint_h / dimensions.model_length_m
            installed_h = coefficient * dimensions.installed_length_m
            result = dict(source_locator='ČSN EN ISO 12631:2019 čl. 7.3.2.2.3 (3), (4)',
                psi_w_mk=coefficient, installed_length_m=dimensions.installed_length_m)
        if not math.isfinite(installed_h):
            raise ValueError('Odvozený měrný prostup tepelného spoje LOP musí být konečný.')
        return dict(result, inputs=self.model_dump(mode='json'),
            model_total_conductance_w_k=detail_h, model_filling_conductances_w_k=filling_conductances,
            model_joint_conductance_w_k=joint_h, installed_joint_conductance_w_k=installed_h)


class CurtainWallUCalculation(Model):
    method: Literal['component', 'single_area', 'single_linear']
    system: Literal['unitised', 'stick', 'patent_glazing', 'structural_sealant_glazing',
                    'rainscreen', 'structural_glazing']
    area_terms: dict[str, AreaTerm] = Field(min_length=1, max_length=1000,
        description='Doložené projekční plochy a U podle zvolené metody, včetně případné korekce spojovacích šroubů; '
                    'u single_linear včetně projekce spojů do výplní.')
    linear_terms: dict[str, LinearTerm] = Field(default_factory=dict, max_length=1000,
        description='Vnitřní styky LOP. Napojení LOP na stavbu se vykazuje v tepelných mostech budovy.')
    thermal_joint_flows: dict[str, ThermalJointFlow] = Field(default_factory=dict, max_length=1000,
        exclude_if=lambda value: not value, description='Vnitřní spoje odvozené z doložených celkových toků podle čl. 7.3.2.2.')

    def result(self, total_area_m2):
        area_kinds = {term.kind for term in self.area_terms.values()}
        linear_kinds = {term.kind for term in self.linear_terms.values()}
        if self.method == 'component':
            if self.system not in {'unitised', 'stick', 'patent_glazing'}:
                raise ValueError('ČSN EN ISO 12631 pro tento typ LOP vyžaduje metodu posouzení celku.')
            if 'thermal_joint' in area_kinds or 'thermal_joint' in linear_kinds or self.thermal_joint_flows:
                raise ValueError('Metoda dílčích prvků LOP používá jednotlivé profily a jejich okrajové vazby.')
            clause = '8.4.2.1 (12), (13)'
        elif self.method == 'single_area':
            if area_kinds - {'glazing', 'panel', 'thermal_joint'} or linear_kinds:
                raise ValueError('Plošná metoda posouzení celku LOP zahrnuje okraje v U tepelných spojů.')
            clause = '7.4.2.1 (5)'
        else:
            if area_kinds - {'glazing', 'panel'} or linear_kinds - {'thermal_joint'}:
                raise ValueError('Délková metoda posouzení celku LOP vyžaduje plochy výplní a délkové tepelné spoje.')
            clause = '7.4.2.1 (6)'
        if self.area_terms.keys() & self.linear_terms.keys():
            raise ValueError('Identifikátory plošných a délkových příspěvků LOP se musejí lišit.')
        if self.thermal_joint_flows.keys() & (self.area_terms.keys() | self.linear_terms.keys()):
            raise ValueError('Tentýž tepelný spoj LOP nelze zadat jako hotový součinitel i jako tok z detailu.')
        joints = {identifier: flow.result(self.area_terms, self.method)
                  for identifier, flow in self.thermal_joint_flows.items()}
        area = math.fsum(term.area_m2 for term in self.area_terms.values())
        area += math.fsum(row.get('installed_area_m2', 0.) for row in joints.values())
        if not _same(area, total_area_m2):
            raise ValueError('Součet ploch podle ČSN EN ISO 12631 neodpovídá celkové ploše LOP.')
        area_h = math.fsum(term.area_m2 * term.u_w_m2k for term in self.area_terms.values())
        linear_h = math.fsum(term.length_m * term.psi_w_mk for term in self.linear_terms.values())
        joint_h = math.fsum(row['installed_joint_conductance_w_k'] for row in joints.values())
        if self.method == 'single_area':
            area_h = math.fsum((area_h, joint_h))
        elif self.method == 'single_linear':
            linear_h = math.fsum((linear_h, joint_h))
        h = math.fsum((area_h, linear_h))
        if not 0 < h / area <= 10:
            raise ValueError('Výpočtové Ucw LOP musí být kladné a nejvýše 10 W/(m²·K).')
        result = dict(method=self.method, system=self.system, source_locator=f'ČSN EN ISO 12631:2019 čl. {clause}',
            area_m2=area, area_conductance_w_k=area_h, linear_conductance_w_k=linear_h,
            whole_conductance_w_k=h, whole_u_w_m2k=h / area)
        if joints:
            result['thermal_joint_flows'] = joints
        return result


def _same(first, second):
    return math.isclose(first, second, rel_tol=1e-7, abs_tol=1e-7)


class CurtainWallElementType(Model):
    count: int = Field(strict=True, ge=1, le=100000)
    area_m2: float = Field(gt=0, le=1e6)
    calculation: CurtainWallUCalculation


class CurtainWallAssemblyUCalculation(Model):
    method: Literal['assembly']
    elements: dict[str, CurtainWallElementType] = Field(min_length=1, max_length=1000)

    def result(self, total_area_m2):
        component = {element.calculation.method == 'component' for element in self.elements.values()}
        if len(component) != 1:
            raise ValueError('Pro výpočet jednoho celku LOP použijte společnou metodu posouzení.')
        formula = 14 if component.pop() else 7
        area = math.fsum(element.count * element.area_m2 for element in self.elements.values())
        if not _same(area, total_area_m2):
            raise ValueError('Součet ploch typů prvků LOP po započtení počtu neodpovídá celkové ploše LOP.')
        rows = {identifier: dict(count=element.count, **element.calculation.result(element.area_m2))
                for identifier, element in self.elements.items()}
        area_h = math.fsum(row['count'] * row['area_conductance_w_k'] for row in rows.values())
        linear_h = math.fsum(row['count'] * row['linear_conductance_w_k'] for row in rows.values())
        h = math.fsum((area_h, linear_h))
        return dict(method=self.method, source_locator=f'ČSN EN ISO 12631:2019 vztah ({formula})',
            area_m2=area, area_conductance_w_k=area_h, linear_conductance_w_k=linear_h,
            whole_conductance_w_k=h, whole_u_w_m2k=h / area, elements=rows)


class CurtainWallSection(Model):
    host_surface_ids: list[str] = Field(min_length=1, max_length=100)
    installed_tilt_deg: float = Field(ge=0, le=180)
    cut_plane_basis: Basis = Field(description='Doložení vhodných tepelných řezů a zachování toku dle ČSN EN ISO 12631 čl. 5.3.4.')


class NetGlassRectangle(Model):
    source_basis: Basis
    left_inset_m: float = Field(ge=0, le=100)
    right_inset_m: float = Field(ge=0, le=100)
    bottom_inset_m: float = Field(ge=0, le=100)
    top_inset_m: float = Field(ge=0, le=100)

    def aperture(self, width, height, bottom, declared_area):
        glass_width = width - self.left_inset_m - self.right_inset_m
        glass_height = height - self.bottom_inset_m - self.top_inset_m
        if min(glass_width, glass_height) <= 1e-8 or not _same(glass_width * glass_height, declared_area):
            raise ValueError('Rozměry čistého skla LOP nesouhlasí s doloženou plochou a vnějším obdélníkem výplně.')
        return dict(width_m=glass_width, height_m=glass_height, bottom_m=bottom + self.bottom_inset_m,
            top_m=bottom + height - self.top_inset_m, area_m2=declared_area, declaration=self.model_dump(mode='json'))


class CurtainWall(Model):
    whole_u_w_m2k: float | None = Field(default=None, gt=0, le=10, exclude_if=lambda value: value is None)
    u_calculation: CurtainWallUCalculation | CurtainWallAssemblyUCalculation | None = Field(default=None,
        exclude_if=lambda value: value is None)
    total_module_area_m2: float = Field(gt=0, le=1e6)
    translucent_module_area_m2: float = Field(ge=0, le=1e6,
        description='Průsvitné moduly včetně příslušných částí rámů, sloupků a příčníků.')
    installed_tilt_deg: float | None = Field(default=None, ge=0, le=180, exclude_if=lambda value: value is None)
    sections: dict[str, CurtainWallSection] | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='Tepelně oddělené charakteristické výseky téže sestavy. Každý patří do jedné zóny a jedné roviny.')
    module_source_basis: Basis
    assembly_interfaces_included: Literal[True]
    building_junctions_excluded: Literal[True]
    part_conductances_w_k: dict[str, Annotated[float, Field(gt=0, le=1e7)]] = Field(min_length=1, max_length=1000,
        description='Rozdělení H celé sestavy mezi hostitele a jednotlivé výplně podle jejich zdrojových ID.')
    door_part_kinds: dict[str, Literal['opaque', 'translucent', 'mixed']] = Field(default_factory=dict,
        max_length=1000, exclude_if=lambda value: not value,
        description='Zdrojově doložené zařazení vložených dveřních výplní včetně rámu.')
    mixed_door_translucent_areas_m2: dict[str, Annotated[float, Field(gt=0, le=1e6)]] = Field(default_factory=dict,
        max_length=1000, exclude_if=lambda value: not value,
        description='Doložené průsvitné plochy smíšených dveří včetně příslušných částí rámu, podle ID výplně.')
    net_glass_areas_m2: dict[str, Annotated[float, Field(gt=0, le=1e6)]] | None = Field(default=None,
        max_length=1000, exclude_if=lambda value: value is None,
        description='Doložené čisté plochy skla v rovině pláště podle ID všech průsvitných dílů. Doplňují optiku přiřazených výplní.')
    net_glass_rectangles: dict[str, NetGlassRectangle] = Field(default_factory=dict,
        max_length=1000, exclude_if=lambda value: not value,
        description='Odsazení čistého skla v rovině jednoho svislého obdélníkového dílu podle ID výplně. '
                    'Levý a pravý okraj se určí při pohledu zvenku; polohy clon se zadávají vůči čistému sklu.')
    net_glass_shadow_geometry: dict[str, ApertureShadowGeometry] = Field(default_factory=dict,
        max_length=1000, exclude_if=lambda value: not value,
        description='Polygony čistého skla a neprůsvitných překážek v metrech v osách východ, sever, nahoru; počátek se shoduje s modelem.')

    @model_validator(mode='after')
    def check_transmittance(self):
        if (self.installed_tilt_deg is None) == (self.sections is None):
            raise ValueError('LOP vyžaduje sklon celé jednoplošné sestavy nebo sklony doložených tepelných výseků.')
        self.transmittance()
        return self

    def transmittance(self):
        if (self.whole_u_w_m2k is None) == (self.u_calculation is None):
            raise ValueError('Pro LOP zadejte buď doložené Ucw, nebo podklady pro jeho výpočet.')
        if self.u_calculation is not None:
            result = self.u_calculation.result(self.total_module_area_m2)
            return result['whole_u_w_m2k'], result['whole_conductance_w_k'], result
        return self.whole_u_w_m2k, self.whole_u_w_m2k * self.total_module_area_m2, None


def technical_limits(whole_u, fraction, tilt, design_indoor_c):
    raw_fraction = Decimal(str(fraction))
    inclined = abs(tilt-90) > 30+GEOMETRY_ANGLE_EPS_DEG
    f_w = raw_fraction + (Decimal('.2') if inclined else 0)
    required = (Decimal('.25')+Decimal('1.2')*f_w if f_w<=Decimal('.5')
                else Decimal('.7')+Decimal('.6')*f_w)
    recommended = Decimal('.2')+f_w
    target = Decimal('.2')+Decimal('.8')*f_w
    req_design = (float(required) if 18<=design_indoor_c<=22
                  else round_changed_element_u(required*construction_temperature_factor(design_indoor_c)))
    rec_design = changed_element_recommendation(float(recommended), design_indoor_c)
    target_design = changed_element_recommendation(float(target), design_indoor_c)
    return dict(source_locator='ČSN 73 0540-2:2025 tab. 1a, pozn. 3 a čl. 5.2.1–3',
        raw_translucent_fraction=float(raw_fraction), normative_f_w=float(f_w), design_indoor_c=design_indoor_c,
        required_un20_w_m2k=float(required), recommended_u20_w_m2k=float(recommended), target_u20_w_m2k=float(target),
        required_u_w_m2k=req_design, recommended_u_w_m2k=rec_design, target_u_w_m2k=target_design,
        satisfies_basic_thermal_limit=round_changed_element_u(whole_u)<=req_design)


@dataclass(frozen=True)
class PartBinding:
    group_id: str
    declaration: CurtainWall
    kind: str
    whole_u: float
    calculation: dict | None
    section: dict | None


def bind(document, declarations, audit, design_basis, constructions):
    from .penb_measures_proposals import _original_sources

    surfaces = {row['source_surface']: row for row in audit['surfaces']}
    openings = {}
    for row in audit['openings']:
        openings.setdefault(row['parent_surface'], []).append(row)
    parts = {}
    optics_by_source = {}
    sections_by_id = {}
    used_hosts = set()
    verified_sources = set()

    def verify(host_id, basis, description):
        if basis.sha256 in verified_sources:
            return
        try:
            _original_sources(document, basis.sha256)
        except ValueError as error:
            raise ValueError(f'{host_id}: chybí původní podklad {description}.') from error
        verified_sources.add(basis.sha256)

    for host_id, declaration in declarations.items():
        section_specs = declaration.sections or {}
        host_ids = [source for section in section_specs.values() for source in section.host_surface_ids] if section_specs else [host_id]
        if host_id not in host_ids or len(host_ids)!=len(set(host_ids)) or used_hosts.intersection(host_ids):
            raise ValueError(f'{host_id}: výseky LOP musejí obsahovat hlavní plochu a každého hostitele právě jednou.')
        used_hosts.update(host_ids)
        hosts = {source: surfaces.get(source) for source in host_ids}
        if any(host is None or host['boundary']!='Outdoors' or host['construction'] not in ('wall','roof') for host in hosts.values()):
            raise ValueError(f'{host_id}: LOP vyžaduje původní venkovní stěnu nebo střechu.')
        fills = [row for source in host_ids for row in openings.get(source, ())]
        doors = {row['source_opening'] for row in fills if row['kind']!='Window'}
        if doors != set(declaration.door_part_kinds):
            raise ValueError(f'{host_id}: dveře v LOP vyžadují doložené zařazení každé celé výplně právě jednou.')
        kinds = {row['source_opening']: declaration.door_part_kinds.get(row['source_opening'], 'translucent')
            for row in fills}
        areas = {row['source_opening']: row['area_m2'] for row in fills}
        mixed = declaration.mixed_door_translucent_areas_m2
        if set(mixed) != {source for source in doors if kinds[source]=='mixed'}:
            raise ValueError(f'{host_id}: plošný rozklad musí pokrýt právě všechny smíšené dveře LOP.')
        if any(area >= areas[source] or _same(area, areas[source]) for source, area in mixed.items()):
            raise ValueError(f'{host_id}: smíšené dveře LOP musejí mít kladnou průsvitnou i neprůsvitnou část.')
        translucent_areas = {source: areas[source] for source in areas if kinds[source]=='translucent'}
        translucent_areas.update(mixed)
        panes = [row for row in fills if row['source_opening'] in translucent_areas]
        glazed_area = math.fsum(translucent_areas.values())
        for source, host in hosts.items():
            if host['opaque_area_m2']>1e-9:
                areas[source] = host['opaque_area_m2']
                kinds[source] = 'opaque'
        if (not _same(glazed_area,declaration.translucent_module_area_m2)
                or not _same(math.fsum(areas.values()),declaration.total_module_area_m2)):
            raise ValueError(f'{host_id}: doložené průsvitné a celkové plochy LOP neodpovídají geometrii.')
        assigned = declaration.part_conductances_w_k
        whole_u, whole_h, calculation = declaration.transmittance()
        if set(assigned)!=set(areas) or not _same(math.fsum(assigned.values()), whole_h):
            raise ValueError(f'{host_id}: díly musejí rozdělit celý prostup LOP a pokrýt všechny jeho plochy právě jednou.')
        verify(host_id, declaration.module_source_basis, 'prostupu sestavy LOP a její geometrie')
        verify(host_id, design_basis, 'návrhové teploty pro LOP')
        u_calculation = declaration.u_calculation
        element_calculations = ([element.calculation for element in u_calculation.elements.values()]
                                if isinstance(u_calculation, CurtainWallAssemblyUCalculation) else [u_calculation])
        for element_calculation in element_calculations:
            if element_calculation is not None:
                for joint in element_calculation.thermal_joint_flows.values():
                    verify(host_id, joint.source_basis, 'tepelného toku ve spoji LOP')
        glass_areas = declaration.net_glass_areas_m2
        if declaration.net_glass_rectangles.keys() - (glass_areas or {}).keys():
            raise ValueError(f'{host_id}: obdélník čistého skla vyžaduje samostatně doloženou plochu stejné výplně.')
        if (declaration.net_glass_shadow_geometry.keys() - (glass_areas or {}).keys()
                or declaration.net_glass_shadow_geometry.keys() & declaration.net_glass_rectangles.keys()):
            raise ValueError(f'{host_id}: geometrie stínění čistého skla vyžaduje jeho plochu a jediný způsob zadání.')
        for source, rectangle in declaration.net_glass_rectangles.items():
            verify(source, rectangle.source_basis, 'rozměrů a polohy čistého skla LOP')
        for source, geometry in declaration.net_glass_shadow_geometry.items():
            verify(source, geometry.source_basis, 'geometrie skla a překážek LOP')
        if glass_areas is None and doors.intersection(translucent_areas):
            raise ValueError(f'{host_id}: průsvitné dveře v LOP vyžadují doloženou čistou plochu skla.')
        for row in fills:
            source = row['source_opening']
            construction = constructions[row['assigned_construction']]
            if kinds[source]=='opaque' and (construction.glazing_optics is not None or construction.effective_solar_transmittance):
                raise ValueError(f'{source}: neprůsvitné dveře LOP nesmějí mít průsvitnou optiku; smíšenou výplň doložte samostatně.')
        if glass_areas is not None:
            if set(glass_areas) != set(translucent_areas):
                raise ValueError(f'{host_id}: čisté plochy skla musejí pokrýt všechny průsvitné díly LOP právě jednou.')
            for pane in panes:
                source = pane['source_opening']
                optics = constructions[pane['assigned_construction']].glazing_optics
                if optics is None or not _same(glass_areas[source], areas[source] * optics.glazing_fraction):
                    raise ValueError(f'{source}: čistá plocha skla LOP neodpovídá doloženému podílu v optice výplně.')
                if glass_areas[source] > translucent_areas[source] and not _same(glass_areas[source], translucent_areas[source]):
                    raise ValueError(f'{source}: čistá plocha skla přesahuje průsvitnou část dveří LOP.')
                verify(source, optics.source_basis, 'optiky skla LOP')
                if optics.incidence_correction_basis is not None:
                    verify(source, optics.incidence_correction_basis, 'úhlové korekce skla LOP')
                optics_by_source[source] = glass_areas[source]
        assembly_id = 'cw_'+hashlib.sha256(host_id.encode()).hexdigest()[:18]
        if not section_specs:
            for source in areas:
                parts[source] = PartBinding(assembly_id, declaration, kinds[source], whole_u, calculation, None)
            continue
        for name, section in section_specs.items():
            zones = {hosts[source]['space_ids'][0] for source in section.host_surface_ids}
            if len(zones)!=1:
                raise ValueError(f'{host_id}/{name}: každý tepelný výsek LOP musí náležet jedné zóně.')
            verify(f'{host_id}/{name}', section.cut_plane_basis, 'tepelných řezů LOP')
            section_sources = [part for source in section.host_surface_ids
                for part in (source, *(row['source_opening'] for row in openings.get(source, ()))) if part in areas]
            area = math.fsum(areas[source] for source in section_sources)
            h = math.fsum(assigned[source] for source in section_sources)
            glazed = math.fsum(translucent_areas.get(source, 0.) for source in section_sources)
            if area<=0 or not 0 < h/area <= 10:
                raise ValueError(f'{host_id}/{name}: výsek LOP musí mít kladnou plochu a přípustné U.')
            group_id = 'cws_'+hashlib.sha256(f'{assembly_id}/{name}'.encode()).hexdigest()[:18]
            section_audit = dict(assembly_id=assembly_id, id=group_id, name=name, zone_id=next(iter(zones)),
                host_surface_ids=sorted(section.host_surface_ids), installed_tilt_deg=section.installed_tilt_deg,
                area_m2=area, translucent_area_m2=glazed, conductance_w_k=h, u_w_m2k=h/area,
                assembly_area_m2=declaration.total_module_area_m2, assembly_conductance_w_k=whole_h,
                assembly_u_w_m2k=whole_u, cut_plane_basis=section.cut_plane_basis.model_dump(mode='json'))
            sections_by_id[group_id] = section_audit
            for source in section_sources:
                parts[source] = PartBinding(group_id, declaration, kinds[source], whole_u, calculation, section_audit)
    return parts, optics_by_source, sections_by_id


def compiled_part(binding, source_ids, area, exact_tilts, design_indoor_c):
    declaration, section = binding.declaration, binding.section
    installed_tilt = section['installed_tilt_deg'] if section else declaration.installed_tilt_deg
    if any(abs(tilt-installed_tilt)>1e-4 for tilt in exact_tilts):
        raise ValueError(f'{binding.group_id}: doložený sklon LOP nesouhlasí se skutečnou rovinou osazení.')
    conductance = math.fsum(declaration.part_conductances_w_k[key] for key in source_ids)
    ratio = (section['translucent_area_m2']/section['area_m2'] if section else
        declaration.translucent_module_area_m2/declaration.total_module_area_m2)
    assessed_u = section['u_w_m2k'] if section else binding.whole_u
    mixed_areas = {}
    if binding.kind == 'mixed':
        glazed = math.fsum(declaration.mixed_door_translucent_areas_m2[key] for key in source_ids)
        mixed_areas = dict(mixed_door_areas_m2=dict(translucent=glazed, opaque=area-glazed))
    return dict(id=binding.group_id, part_kind=binding.kind, whole_u_w_m2k=binding.whole_u,
        part_u_w_m2k=conductance/area, part_conductance_w_k=conductance,
        module_source_basis=declaration.module_source_basis.model_dump(mode='json'),
        technical_limits=technical_limits(assessed_u,ratio,installed_tilt,design_indoor_c),
        **mixed_areas,
        **({'section': section} if section else {}),
        **({'u_calculation': binding.calculation} if binding.calculation is not None else {}))
