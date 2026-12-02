"""Bind a numerical detail and its existing conductive paths to a project."""
import math
from numbers import Real
from typing import Literal

from pydantic import Field, model_validator

from . import epb_building, penb_bridge_coupling, penb_operative_bridge, penb_project_adapter
from .models import Model
from .penb_assessment_models import Assessment
from .penb_measures_proposals import _original_sources
from .penb_opening_transmittance import digest


Identifier = penb_bridge_coupling.Identifier


class ContextRequest(Model):
    revision: int = Field(ge=0, strict=True)
    configuration: Assessment
    dimension_system: Literal['internal', 'external']
    exterior_boundary: Identifier
    zone_by_boundary: dict[Identifier, Identifier] = Field(min_length=2, max_length=11)
    area_paths: list[penb_bridge_coupling.AreaPath] = Field(min_length=2, max_length=500)

    @model_validator(mode='after')
    def unique_ownership(self):
        if self.exterior_boundary in self.zone_by_boundary:
            raise ValueError('Venkovní okraj detailu nesmí být současně vnitřní zónou.')
        if len(set(self.zone_by_boundary.values())) != len(self.zone_by_boundary):
            raise ValueError('Každé vnitřní prostředí detailu vyžaduje vlastní skutečnou zónu.')
        if len({item.id for item in self.area_paths}) != len(self.area_paths):
            raise ValueError('Cesty základního prostupu detailu potřebují jedinečná ID.')
        return self


class PrepareRequest(ContextRequest):
    context_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    numerical: penb_bridge_coupling.Request


class SimulateRequest(PrepareRequest):
    include_hourly: bool = False


def _build_context(document, request, compiled=None):
    if document.revision != request.revision:
        raise ValueError('Konflikt revizí detailu tepelné vazby.')
    if compiled is None:
        if request.configuration.coupled_thermal_bridges is not None:
            raise ValueError('Pro samostatný kontext detailu použijte základní geometrii bez již zapojeného numerického soupisu.')
        compiled = penb_project_adapter.compile_project(document, request.configuration)
    audit = compiled['geometry_audit']
    boundary_by_zone = {zone: key for key, zone in request.zone_by_boundary.items()}
    case = compiled['actual']
    if not boundary_by_zone.keys() <= {zone.id for zone in case.zones}:
        raise ValueError('Numerický detail odkazuje na neexistující tepelnou zónu.')

    source_areas = {face['source_surface']: face['opaque_area_m2'] for face in audit['surfaces']}
    source_areas.update({face['source_opening']: face['area_m2'] for face in audit['openings']})
    # Only canonical compiled faces are eligible. The reciprocal gbXML face
    # of a partition is not a second physical area.
    faces = {source: row for row in compiled['envelope'] for source in row['source_ids']}
    partitions = {source: row for row in compiled['reference_elements']
        if row['boundary'] == 'Internal' for source in row['source_ids']}
    surfaces_by_id = {surface.id: surface for zone in case.zones for surface in zone.surfaces}
    partitions_by_id = {partition.id: partition for partition in case.partitions}
    projected_sources = {source for source, row in faces.items() if 'projected_skylight' in row}
    paths = {}
    dynamic_paths = []
    occupied = {}
    exterior_zones = set()
    for path in sorted(request.area_paths, key=lambda item: item.id):
        source = path.source_surface_id
        if source in projected_sources:
            raise ValueError(f'{source}: světlík s projekční plochou vyžaduje samostatné vymezení teplosměnné plochy detailu.')
        if source in faces and faces[source]['boundary'] == 'Outdoors':
            element = faces[source]
            zones = [element['zone_id']]
            exterior_zones.update(zones)
            exterior = [request.exterior_boundary]
            u = element['u_w_m2k']
            physical = surfaces_by_id[element['id']]
        elif source in partitions:
            element = partitions[source]
            zones = [element['zone_a'], element['zone_b']]
            exterior = []
            material = compiled['partition_constructions'][element['id']]
            u = request.configuration.constructions[material].u_w_m2k
            physical = partitions_by_id[element['id']]
        else:
            raise ValueError(f'{source}: chybí kanonická venkovní plocha nebo skutečná vnitřní příčka detailu.')
        if getattr(physical, 'thermal_shutter', None) is not None:
            dynamic_paths.append(path.id)
        if not set(zones) <= boundary_by_zone.keys():
            raise ValueError(f'{source}: vlastník plochy nesouhlasí s přiřazenými prostředími detailu.')
        occupied[source] = math.fsum((occupied.get(source, 0.), path.area_m2))
        if occupied[source] > source_areas[source] + 1e-7:
            raise ValueError(f'{source}: rozdělená plocha detailu přesahuje čistou plochu ve výpočtu.')
        boundaries = sorted([boundary_by_zone[zone] for zone in zones] + exterior)
        paths[path.id] = dict(source_surface_id=source, element_id=element['id'], boundaries=boundaries,
            net_source_area_m2=source_areas[source], area_m2=path.area_m2, u_w_m2k=u,
            conductance_w_k=path.area_m2*u,
            physical_element_sha256=digest(physical.model_dump(mode='json')))
    if exterior_zones != boundary_by_zone.keys():
        raise ValueError('Každá vnitřní zóna detailu musí mít doloženou cestu k jeho venkovnímu okraji.')

    blockers = []
    if dynamic_paths:
        blockers.append(dict(code='time_varying_base_path', path_ids=dynamic_paths,
            message='Jedna stacionární hodnota nepopisuje základní cestu s hodinovou změnou odporu.'))
    if request.configuration.thermal_bridge_delta_u:
        blockers.append(dict(code='unallocated_area_surcharge',
            message='Plošnou přirážku tepelných vazeb je třeba rozdělit nebo nahradit jednoznačným soupisem.'))
    inventory = request.configuration.detailed_thermal_bridges
    if inventory is not None:
        if inventory.dimension_system != request.dimension_system:
            blockers.append(dict(code='different_bridge_dimension_system',
                message='Numerický detail a stávající soupis vazeb používají různou rozměrovou konvenci.'))
        contact_sources = set(occupied)
        for opening in audit['openings']:
            host, opening_id = opening['parent_surface'], opening['source_opening']
            if host in occupied or opening_id in occupied:
                contact_sources.update((host, opening_id))
        overlap = sorted(detail.id for detail in inventory.details if set(detail.source_surface_ids) & contact_sources)
        if overlap:
            blockers.append(dict(code='overlapping_exterior_bridges', detail_ids=overlap,
                message='Vybrané plochy už mají evidované tepelné vazby. Podklad musí rozlišit jejich fyzický rozsah.'))

    boundary_kinds = {key: 'indoor_operative' for key in sorted(request.zone_by_boundary)}
    boundary_kinds[request.exterior_boundary] = 'outdoor_air'
    return case, dict(project_id=document.id, role='actual', dimension_system=request.dimension_system,
        geometry_sha256=audit['xml_sha256'],
        configuration_sha256=compiled['configuration_sha256'], boundary_kinds=boundary_kinds,
        zone_by_boundary=request.zone_by_boundary, area_paths=paths, accounting_blockers=blockers)


def _context(document, request):
    case, current = _build_context(document, request)
    return case, dict(context=current, context_sha256=digest(current), document_revision=document.revision,
        source_document_modified=False, main_assessment_integrated=False, can_issue=False)


def context(document, request):
    return _context(document, request)[1]


def _prepare(document, request):
    case, staged = _context(document, request)
    if staged['context_sha256'] != request.context_sha256:
        raise ValueError('Změnila se geometrie, konfigurace nebo rozsah detailu. Obnovte kontext vazby.')
    validated = _validated_detail(document, staged['context'], request.numerical)
    return case, dict(**staged, **validated)


def _validated_detail(document, current, numerical):
    if numerical.boundaries != current['boundary_kinds']:
        raise ValueError('Prostředí numerického detailu neodpovídají přiřazeným zónám a venkovnímu okraji.')
    if numerical.dimension_system != current['dimension_system']:
        raise ValueError('Rozměrová konvence numerického detailu neodpovídá kontextu použitých ploch.')
    declared = {row.id: row for row in numerical.accounted_paths}
    if declared.keys() != current['area_paths'].keys():
        raise ValueError('Odečtené cesty musí přesně pokrýt vymezené aktuální plochy.')
    for ident, path in current['area_paths'].items():
        row = declared[ident]
        if (sorted(row.boundaries) != path['boundaries']
                or not math.isclose(row.conductance_w_k, path['conductance_w_k'], rel_tol=1e-8, abs_tol=1e-9)):
            raise ValueError(f'{ident}: odečtený součinitel nebo dvojice prostředí neodpovídá aktuálnímu U × A.')
    bases = [numerical.source_basis, numerical.numerical_model_validation_basis,
        numerical.geometry_and_boundary_basis, numerical.tolerance_source_basis, numerical.accounted_paths_basis]
    bases.extend(row.source_basis for row in numerical.runs + numerical.check_runs + numerical.accounted_paths)
    originals = {sha: _original_sources(document, sha) for sha in sorted({basis.sha256 for basis in bases})}
    result = penb_bridge_coupling.calculate(numerical)
    return dict(numerical_result=result, original_assets_by_sha256=originals,
        geometric_paths_bound=True, existing_area_paths_verified=True,
        base_accounting_unambiguous=not current['accounting_blockers'])


def prepare(document, request):
    return _prepare(document, request)[1]


def _has_distinct_check_state(numerical, exterior):
    def direction(run):
        temperatures = run.boundary_temperature_c
        differences = [temperatures[key]-temperatures[exterior] for key in sorted(temperatures) if key != exterior]
        scale = max(map(abs,differences))
        return [value/scale for value in differences] if scale > 1e-9 else None

    def same_direction(first, second):
        pairs = list(zip(first,second,strict=True))
        return (all(abs(a-b)<=1e-8 for a,b in pairs) or all(abs(a+b)<=1e-8 for a,b in pairs))

    identification = [signature for row in numerical.runs if (signature := direction(row)) is not None]
    for row in numerical.check_runs:
        candidate = direction(row)
        if candidate is not None and not any(same_direction(candidate,signature) for signature in identification):
            return True
    return False


def simulate(document, request):
    case, staged = _prepare(document, request)
    _require_unambiguous(staged['context'], request.numerical, request.exterior_boundary)
    links = _links(staged['numerical_result'], request.numerical, request.zone_by_boundary,
        request.exterior_boundary)
    actual = case.model_copy(update={'operative_bridge_links': links})
    thermal = epb_building.calculate(actual, include_hourly=request.include_hourly)
    return dict(**staged, thermal=thermal, scope='actual_hourly_operative_detail',
        actual_hourly_solver_integrated=True, reference_building_calculated=False)


def _require_unambiguous(context, numerical, exterior):
    blockers = context['accounting_blockers']
    if blockers:
        raise ValueError('Detail nelze použít v hodinovém výpočtu: '+', '.join(row['code'] for row in blockers))
    if not _has_distinct_check_state(numerical, exterior):
        raise ValueError('Hodinový výpočet vyžaduje nezávislý kontrolní stav s jiným poměrem teplotních rozdílů než při určení součinitelů.')


def _links(result, numerical, zones, exterior, detail_id=None):
    links = []
    for row in result['pair_conductances']:
        first, second = row['boundaries']
        if first == exterior:
            first, second = second, first
        identity = [first, second] if detail_id is None else [detail_id, first, second]
        links.append(penb_operative_bridge.Link(id='bridge_'+digest(identity)[:24],
            zone_a=zones[first], zone_b=zones.get(second),
            incremental_conductance_w_k=row['incremental_conductance_w_k'],
            source_basis=numerical.source_basis))
    return links


def bind_assessment(document, configuration, compiled):
    inventory = configuration.coupled_thermal_bridges
    if inventory.geometry_sha256 != compiled['geometry_audit']['xml_sha256']:
        raise ValueError('Geometrie se od vymezení numerických tepelných vazeb změnila. Ověřte jejich podklad.')
    from .penb_reference_calculation import _conditioned

    case = compiled['actual']
    design = configuration.envelope_design
    valid_zones = {zone.id for zone in case.zones if _conditioned(zone)
        and zone.id not in (design.refrigerated_zones or {})
        and design.zone_temperatures_c.get(zone.id, design.outdoor_temperature_c) > design.outdoor_temperature_c}
    survey = _original_sources(document, inventory.complete_exterior_detail_survey_basis.sha256)
    occupied = set()
    links, details = [], {}
    for identifier, detail in sorted(inventory.details.items()):
        if set(detail.zone_by_boundary.values()) - valid_zones:
            raise ValueError(f'{identifier}: numerická vazba v PENB vyžaduje upravované zóny s doloženou návrhovou teplotou nad venkem.')
        if detail.numerical.dimension_system != 'external':
            raise ValueError(f'{identifier}: pro Uem použijte numerické okrajové cesty vymezené ve vnějších rozměrech.')
        request = ContextRequest(revision=document.revision, configuration=configuration,
            dimension_system='external', exterior_boundary=detail.exterior_boundary,
            zone_by_boundary=detail.zone_by_boundary, area_paths=detail.area_paths)
        _, context = _build_context(document, request, compiled)
        sources = {row['source_surface_id'] for row in context['area_paths'].values()}
        if sources & occupied:
            raise ValueError(f'{identifier}: dva numerické detaily používají stejnou zdrojovou plochu. Doložte je společným numerickým modelem.')
        occupied.update(sources)
        _require_unambiguous(context, detail.numerical, detail.exterior_boundary)
        validated = _validated_detail(document, context, detail.numerical)
        detail_links = _links(validated['numerical_result'], detail.numerical, detail.zone_by_boundary,
            detail.exterior_boundary, identifier)
        links.extend(detail_links)
        details[identifier] = dict(**validated, context=context, link_ids=[row.id for row in detail_links])
    compiled['actual'] = epb_building.Building.model_validate(case.model_dump(mode='python') |
        dict(operative_bridge_links=links))
    compiled['coupled_thermal_bridge_inventory'] = dict(details=details, complete_survey_assets=survey)


def verify_assessment(configuration, compiled, calculated, protocol, references):
    from .penb_reference_calculation import _conditioned

    def check(actual, expected, label):
        if isinstance(actual,bool) or not isinstance(actual,Real) or not math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-8):
            raise ValueError(f'Tepelné vazby: nesouhlasí {label}.')

    def hourly(role):
        case = calculated['cases'][role]
        thermal = case['thermal']
        year = thermal['hourly']
        if len(year) != 8760 or thermal['hours_calculated'] != len(year):
            raise ValueError(f'{role}: přejímka vazby vyžaduje úplný hodinový rok.')
        zones = {zone.id:zone for zone in case['physical_input'].zones}
        outdoor = next(iter(zones.values())).hours[-len(year):]
        return case, thermal, year, zones, [hour.temperature_c for hour in outdoor]

    detail_by_link = {link_id:identifier for identifier, detail in
        compiled['coupled_thermal_bridge_inventory']['details'].items() for link_id in detail['link_ids']}
    links = compiled['actual'].operative_bridge_links
    case, thermal, year, zones, outside = hourly('actual')
    if case['physical_input'].operative_bridge_links != links:
        raise ValueError('Hodinový výpočet nepoužil připravené numerické vazby.')
    paths = calculated['envelope_actual']['coupled_thermal_bridge_paths']
    part_f = protocol['envelope_table']
    reported = {row['link_id']:row for row in paths}
    ledger = {row['id']:row for row in thermal['operative_bridge_audit']['links']}
    if (len(reported) != len(paths) or set(reported) != set(ledger) or set(ledger) != set(detail_by_link)
            or paths != part_f['coupled_thermal_bridge_paths']):
        raise ValueError('Inventář numerických cest nesouhlasí v části F a hodinovém výpočtu.')
    design = configuration.envelope_design
    exterior_annual, exterior_h = [], []
    for link in links:
        h = link.incremental_conductance_w_k
        row = reported[link.id]
        if (row['detail_id'], row['zone_a'], row['zone_b']) != (detail_by_link[link.id], link.zone_a, link.zone_b):
            raise ValueError('Část F změnila vlastnictví cesty tepelné vazby.')
        design_b = design.outdoor_temperature_c if link.zone_b is None else design.zone_temperatures_c[link.zone_b]
        check(row['design_heat_from_a_w'], h*(design.zone_temperatures_c[link.zone_a]-design_b), 'návrhový tok')
        check(row['incremental_conductance_w_k'], h, 'součinitel v části F')
        check(row['envelope_conductance_w_k'], h if link.zone_b is None else 0., 'příspěvek cesty do Uem')
        expected = []
        for hour, outdoor_c in zip(year,outside,strict=True):
            a = hour['zones'][link.zone_a]['operative_temperature_c']
            b = outdoor_c if link.zone_b is None else hour['zones'][link.zone_b]['operative_temperature_c']
            expected.append(h*(a-b))
            check(hour['operative_bridge_w'][link.id], expected[-1], 'hodinový tok')
        annual = math.fsum(expected)/1000.
        check(ledger[link.id]['annual_heat_from_zone_a_kwh'], annual, 'roční tok')
        if link.zone_b is None:
            exterior_annual.append(annual)
            exterior_h.append(h)
    actual_h = math.fsum([*exterior_h,*(zone.thermal_bridges_w_k for zone in zones.values() if _conditioned(zone))])
    check(calculated['envelope_actual']['thermal_bridges_w_k'],actual_h,'součet vnějších vazeb v Uem')
    check(part_f['thermal_bridges_w_k'],actual_h,'součet vnějších vazeb v části F')
    check(part_f['mean_u_w_m2k'],calculated['envelope_actual']['mean_u_w_m2k'],'Uem v části F')

    def check_exterior_annual(thermal, year, zones, outside, added):
        area_flows = math.fsum(zone.thermal_bridges_w_k * math.fsum(
            row['zones'][zone.id]['air_temperature_c'] - t
            for row,t in zip(year,outside,strict=True)) for zone in zones.values()) / 1000.
        check(thermal['boundary_flow_audit']['annual']['thermal_bridges_net_kwh'],
            -math.fsum([area_flows,*added]), 'roční vnější tok celé budovy')

    check_exterior_annual(thermal,year,zones,outside,exterior_annual)
    ref_h = {}
    for purpose, role in (('classification','reference'),('requirement','reference_requirement')):
        ref = references.get(purpose)
        if ref is None:
            continue
        case, thermal, year, zones, outside = hourly(role)
        if case['physical_input'].operative_bridge_links is not None or 'operative_bridge_audit' in thermal:
            raise ValueError(f'{purpose}: reference převzala numerické vazby hodnocené budovy.')
        delta = ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k']
        for zone in zones.values():
            if not _conditioned(zone):
                continue
            check(zone.thermal_bridges_w_k,delta*math.fsum(s.area_m2 for s in zone.surfaces
                if s.boundary!='adiabatic'),f'{purpose}, přirážka zóny {zone.id}')
        envelope = calculated['envelope_references_by_purpose'][purpose]
        ref_h[purpose] = envelope['area_m2']*delta
        check(envelope['thermal_bridges_w_k'],ref_h[purpose],f'{purpose}, přirážka Uem')
        check_exterior_annual(thermal,year,zones,outside,[])
    displayed = part_f['reference_thermal_bridges_w_k_by_purpose']
    if displayed.keys() != ref_h.keys():
        raise ValueError('Část F postrádá přirážku některé referenční role.')
    for purpose,value in ref_h.items():
        check(displayed[purpose],value,f'{purpose}, přirážka v části F')
    return dict(verified=True,actual_coupled_path_count=len(paths),hours_per_role=8760,
        design_and_annual_balance_verified=True,part_F_verified=True,
        reference_thermal_bridges_w_k_by_purpose=ref_h)
