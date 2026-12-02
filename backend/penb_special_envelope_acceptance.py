"""Independent operand checks for the bounded module 3 envelope release."""
import math
from numbers import Real

from .penb_curtain_wall import CurtainWallAssemblyUCalculation, JointAreas
from .penb_projected_skylight import DETAILED_OBSTACLES
from .penb_thermal_bridge_inventory import DeclaredLinear, DeclaredPoint


def selected(configuration, compiled):
    """Source-bound exterior assemblies and C.5(b) openings in the reviewed balance."""
    c = configuration
    case = compiled.get('actual')
    if (case is None or case.thermal_links or case.operative_bridge_links or case.internal_masses or case.air_links
            or case.directed_airflow or case.external_unconditioned or case.surface_boundary_iteration
            or c.reference_selection_policy != 'source_checked_geometry'
            or c.envelope_design is None or c.envelope_design.refrigerated_zones
            or c.solar_evidence is None):
        return set()
    if any(zone.unconditioned or (zone.heating_capacity_w <= 0 and zone.cooling_capacity_w <= 0)
            or zone.ground or zone.active_ahu_supply or zone.signed_room_system_heat
            or zone.ground_hourly_interface or zone.pressure_infiltration or zone.temperature_control
            or zone.ventilation_supply_profile or zone.passive_balanced_heat_recovery
            or zone.ventilation_heat_recovery or zone.active_ground_airflow_seed
            or any(surface.boundary != 'outdoors' or surface.thermal_shutter for surface in zone.surfaces)
            for zone in case.zones):
        return set()
    inventory = c.detailed_thermal_bridges
    if inventory is not None and (inventory.omitted_detail_ids or any(
            not isinstance(detail.source, (DeclaredLinear, DeclaredPoint)) for detail in inventory.details)):
        return set()
    method = c.solar_evidence.method
    if method == 'cz264_annex5_c5_simplified':
        if (c.element_shading or c.element_near_shading or
                any(wall.net_glass_shadow_geometry or wall.net_glass_rectangles
                    for wall in (c.curtain_walls or {}).values())):
            return set()
    elif method != 'iso52016_detailed':
        return set()
    kinds = set()
    if c.curtain_walls and all(wall.net_glass_areas_m2 or wall.translucent_module_area_m2 == 0.
                               for wall in c.curtain_walls.values()):
        kinds.add('curtain_wall')
    if c.projected_skylights and all(declaration.optics is not None and
            (declaration.optics.method == DETAILED_OBSTACLES) == (method == 'iso52016_detailed')
            for declaration in c.projected_skylights.values()):
        kinds.add('projected_skylight')
    if (method == 'iso52016_detailed' and not c.curtain_walls and not c.projected_skylights
            and inventory is None and not compiled.get('pipeline_active_systems')
            and all(zone.heating_capacity_w > 0 and not zone.cooling_capacity_w for zone in case.zones)
            and any(row['construction_kind'] == 'window' for row in compiled['envelope'])):
        kinds.add('ordinary_openings')
    return kinds


def _close(value, target):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isclose(
        value, target, rel_tol=1e-9, abs_tol=1e-7)


def _curtain_operands(calculation, audit):
    """Reconstruct ISO 12631 conductance and area from source quantities."""
    if isinstance(calculation, CurtainWallAssemblyUCalculation):
        if set(audit['elements']) != set(calculation.elements):
            raise ValueError('V součtu LOP nesouhlasí typy dílců.')
        areas, area_flows, line_flows = [], [], []
        for name, element in calculation.elements.items():
            element_audit = audit['elements'][name]
            area, area_h, line_h = _curtain_operands(element.calculation, element_audit)
            if element_audit['count'] != element.count or not _close(area, element.area_m2):
                raise ValueError('V součtu LOP nesouhlasí plocha nebo počet dílců.')
            areas.append(area * element.count)
            area_flows.append(area_h * element.count)
            line_flows.append(line_h * element.count)
        area, area_h, line_h = map(math.fsum, (areas, area_flows, line_flows))
    else:
        area = math.fsum(term.area_m2 for term in calculation.area_terms.values())
        area_h = math.fsum(term.area_m2 * term.u_w_m2k for term in calculation.area_terms.values())
        line_h = math.fsum(term.length_m * term.psi_w_mk for term in calculation.linear_terms.values())
        joints = audit.get('thermal_joint_flows', {})
        if set(joints) != set(calculation.thermal_joint_flows):
            raise ValueError('Ve výpočtu LOP nesouhlasí seznam vnitřních spojů.')
        for name, flow in calculation.thermal_joint_flows.items():
            dimensions = flow.dimensions
            detail_h = flow.total_heat_flow_w / flow.temperature_difference_k
            filling_h = [term.model_area_m2 * calculation.area_terms[term.area_term_id].u_w_m2k
                         for term in flow.fillings]
            joint_h = detail_h - math.fsum(filling_h)
            if isinstance(dimensions, JointAreas):
                installed_h = joint_h * dimensions.installed_joint_area_m2 / dimensions.model_joint_area_m2
                area += dimensions.installed_joint_area_m2
                area_h += installed_h
            else:
                installed_h = joint_h * dimensions.installed_length_m / dimensions.model_length_m
                line_h += installed_h
            if not _close(joints[name]['installed_joint_conductance_w_k'], installed_h):
                raise ValueError('Prostup vnitřního spoje LOP nesouhlasí s doloženým tepelným tokem.')
    total = math.fsum((area_h, line_h))
    if not all(_close(audit[field], expected) for field, expected in (
            ('area_m2', area), ('area_conductance_w_k', area_h), ('linear_conductance_w_k', line_h),
            ('whole_conductance_w_k', total), ('whole_u_w_m2k', total / area))):
        raise ValueError('Vykázané Ucw neodpovídá doloženým dílcům a spojům.')
    return area, area_h, line_h


def _assembly_operands(kind, configuration, parts):
    """Return report row, thermal area, H and independent reference area operands."""
    operands = {}
    if kind == 'curtain_wall':
        import hashlib

        for host, declaration in configuration.curtain_walls.items():
            assembly_id = 'cw_' + hashlib.sha256(host.encode()).hexdigest()[:18]
            members = [row for row in parts if row[kind].get('section', {}).get(
                'assembly_id', row[kind]['id']) == assembly_id]
            source_ids = [source for row in members for source in row['source_ids']]
            if set(source_ids) != declaration.part_conductances_w_k.keys() or len(source_ids) != len(set(source_ids)):
                raise ValueError('Výpočtové díly LOP nepokrývají zdrojové plochy právě jednou.')
            area = math.fsum(row['area_m2'] for row in members)
            total_h = declaration.total_module_area_m2 * declaration.whole_u_w_m2k if declaration.u_calculation is None else None
            if declaration.u_calculation is not None:
                for row in members:
                    calculated_area, area_h, line_h = _curtain_operands(
                        declaration.u_calculation, row[kind]['u_calculation'])
                    if not _close(calculated_area, area):
                        raise ValueError('Plocha výpočtu Ucw nesouhlasí s plochou sestavy.')
                    total_h = math.fsum((area_h, line_h))
            if (not _close(area, declaration.total_module_area_m2) or
                    not _close(math.fsum(declaration.part_conductances_w_k.values()), total_h)):
                raise ValueError('Plochy nebo součet dílů LOP neodpovídají celé sestavě.')
            for row in members:
                info = row[kind]
                h = math.fsum(declaration.part_conductances_w_k[source] for source in row['source_ids'])
                area = row['area_m2']
                part_kind = info['part_kind']
                if part_kind == 'mixed':
                    if len(row['source_ids']) != 1:
                        raise ValueError('Smíšené dveře musí být v LOP samostatný výpočtový díl.')
                    glazed = declaration.mixed_door_translucent_areas_m2[row['source_ids'][0]]
                    opaque = area - glazed
                    if not (0. < glazed < area and _close(info['mixed_door_areas_m2']['translucent'], glazed)
                            and _close(info['mixed_door_areas_m2']['opaque'], opaque)):
                        raise ValueError('Plošný rozklad smíšených dveří LOP nesouhlasí s podkladem.')
                    reference_terms = ((opaque, .30), (glazed, 1.50))
                else:
                    reference_terms = ((area, {'opaque': .30, 'translucent': 1.50}[part_kind]),)
                operands[row['id']] = (info['id'], area, h, reference_terms)
    else:
        for skylight_id, declaration in configuration.projected_skylights.items():
            members = [row for row in parts if row[kind]['skylight_id'] == skylight_id]
            projection = math.fsum(row['area_m2'] for row in members)
            if not _close(projection, declaration.projected_area_m2):
                raise ValueError('Plocha systémové hranice světlíku musí odpovídat průmětu.')
            exposed = declaration.heat_transfer_area_m2
            basis = exposed if declaration.declared_area_basis == 'heat_transfer_surface' else projection
            for row in members:
                share = row['area_m2'] / projection
                area = exposed * share
                operands[row['id']] = (row['id'], area, declaration.declared_u_w_m2k * basis * share, ((area, 1.50),))
    if set(operands) != {row['id'] for row in parts}:
        raise ValueError('Sestava nemá úplné přiřazení výpočtových ploch.')
    return operands


def thermal_review(kind, configuration, compiled, calculated, protocol, references, document):
    """Reconstruct assembly H and reconcile it with every role and protocol F."""
    from .penb_czech import zone_temperature_factor
    from .penb_measures_proposals import _original_sources
    from .penb_reference_calculation import source_facade_area_ratio

    c = configuration
    entries = compiled['envelope']
    parts = [row for row in entries if kind in row]
    operands = _assembly_operands(kind, c, parts)
    area = math.fsum(row['area_m2'] for row in entries if row['boundary'] == 'Outdoors')
    ratio = source_facade_area_ratio(compiled)['glazing_to_facade_ratio']
    cap = 1.90 - ratio
    bridges = c.detailed_thermal_bridges
    detailed_terms = {}
    if bridges is not None:
        sources = [bridges.source_basis, bridges.model_dimension_convention_basis,
                   bridges.complete_exterior_detail_survey_basis, bridges.no_duplicate_ground_or_element_corrections_basis]
        for detail in bridges.details:
            sources.extend((detail.source.source_basis, detail.actual_geometry_applicability_basis))
            if detail.projected_skylight_external_junction_basis is not None:
                sources.append(detail.projected_skylight_external_junction_basis)
            h = (detail.length_m * detail.source.psi_w_mk if isinstance(detail.source, DeclaredLinear)
                 else detail.count * detail.source.chi_w_k)
            detailed_terms.setdefault(detail.zone_id, []).append(h)
        for digest in {source.sha256 for source in sources}:
            _original_sources(document, digest)
    expected_reports = {}
    for ident, (report_id, report_area, actual_h, _) in operands.items():
        report = expected_reports.setdefault(report_id, dict(area=0., actual=0., reference=0.))
        report['area'] += report_area
        report['actual'] += actual_h
    for role, purpose in (('actual', None), ('reference', 'classification'),
                          ('reference_requirement', 'requirement')):
        if purpose is not None and references.get(purpose) is None:
            continue
        ref = references[purpose] if purpose is not None else None
        if ref is not None and not _close(ref['audit']['facade_area_ratio']['glazing_to_facade_ratio'], ratio):
            raise ValueError('Referenční podíl prosklení neodpovídá geometrii.')
        factor = .7 if purpose == 'classification' or (ref and ref['audit']['parameters']['requirement_regime']=='nzeb_2022') else 1.
        delta_u = c.thermal_bridge_delta_u if purpose is None else factor * .02
        envelope = (calculated['envelope_actual'] if purpose is None
                    else calculated['envelope_references_by_purpose'][purpose])
        rows = {row['id']: row for row in envelope['elements']}
        zones = calculated['cases'][role]['physical_input'].zones
        surfaces = {(zone.id, surface.id): surface for zone in zones for surface in zone.surfaces}
        expected = {}
        for part in parts:
            ident, zid = part['id'], part['zone_id']
            report_id, report_area, actual_h, reference_terms = operands[ident]
            expected[ident] = (actual_h if purpose is None else factor *
                zone_temperature_factor(c.envelope_design.zone_temperatures_c[zid]) *
                math.fsum(part_area * min(un20, cap) for part_area, un20 in reference_terms))
            if purpose == 'classification':
                expected_reports[report_id]['reference'] += expected[ident]
            surface = surfaces[zid, ident]
            films = .17 if surface.kind == 'window' else 1. / (surface.hci_w_m2k + surface.hri_w_m2k) + 1. / 24.14
            physical_h = surface.area_m2 / (surface.resistance_m2k_w + films)
            if (not _close(physical_h, expected[ident]) or not _close(rows[ident]['htr_w_k'], expected[ident])
                    or not _close(rows[ident]['area_m2'], report_area)
                    or not _close(rows[ident].get('system_boundary_area_m2', rows[ident]['area_m2']), part['area_m2'])):
                raise ValueError(f'{role}/{ident}: prostup nesouhlasí v hodinovém modelu a v obálce PENB.')
        if purpose is None and bridges is not None:
            bridge_by_zone = {zone.id: math.fsum(detailed_terms.get(zone.id, ())) for zone in zones}
        else:
            bridge_by_zone = {zone.id: delta_u * math.fsum(
                row['area_m2'] for row in entries if row['zone_id'] == zone.id and row['boundary'] == 'Outdoors')
                for zone in zones}
        bridge_h = math.fsum(bridge_by_zone.values())
        if bridges is not None:
            _verify_annual_bridges(calculated['cases'][role]['thermal'], zones, bridge_by_zone)
        expected_h = math.fsum(expected.values()) + math.fsum(
            row['htr_w_k'] for ident, row in rows.items() if ident not in expected) + bridge_h
        if not all(_close(got, wanted) for got, wanted in (
            *((zone.thermal_bridges_w_k, bridge_by_zone[zone.id]) for zone in zones),
            (envelope['thermal_bridges_w_k'], bridge_h), (envelope['area_m2'], area),
            (envelope['htr_w_k'], expected_h), (envelope['mean_u_w_m2k'], expected_h / area))):
            raise ValueError(f'{role}: součet H nebo Uem nesouhlasí s jedním započtením vnějších vazeb.')
    report_rows = protocol['envelope_table']['rows']
    if not _close(protocol['envelope_table']['thermal_bridges_w_k'],
                  calculated['envelope_actual']['thermal_bridges_w_k']):
        raise ValueError('Část F nepřevzala oddělený prostup tepelných vazeb hodnocené budovy.')
    for ident, expected in expected_reports.items():
        report, = [row for row in report_rows if row['id'] == ident]
        if (not _close(report['area_m2'], expected['area'])
                or not _close(report['construction_u_w_m2k'] * report['area_m2'], expected['actual'])
                or not _close(report['reference_construction_u_w_m2k'] * report['area_m2'], expected['reference'])):
            raise ValueError('Část F neobsahuje správnou plochu a prostup skutečné a referenční sestavy.')
    if kind == 'curtain_wall' and {row['id'] for row in report_rows}.intersection(operands):
        raise ValueError('Část F započítává díly LOP vedle celé sestavy.')


def review_variant(configuration, compiled, cases, references, document, assemblies):
    """Recheck H's own three physical states without starting another solver."""
    from .penb_assessment_calc import envelope_indicator
    from .penb_protocol_acceptance import envelope_table

    if not assemblies <= selected(configuration, compiled):
        raise ValueError('Tato varianta má zvláštní sestavu mimo přijatý rozsah obálky.')
    actual = envelope_indicator(compiled, cases['actual']['physical_input'], configuration=configuration)
    reference_envelopes = {}
    for purpose, role in (('classification', 'reference'), ('requirement', 'reference_requirement')):
        ref = references.get(purpose)
        if ref is None:
            continue
        reference_envelopes[purpose] = envelope_indicator(
            compiled, cases[role]['physical_input'], reference_u=ref['limits'], configuration=configuration,
            reference_bridge_delta_u=ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k'],
            reference_purpose=purpose)
    result = dict(configuration=configuration.model_dump(mode='json'), cases=cases, envelope_actual=actual,
        envelope_reference=reference_envelopes['classification'], envelope_references_by_purpose=reference_envelopes,
        reference_value_audit=compiled['reference_value_audit'])
    protocol = dict(envelope_table=envelope_table(result))
    for kind in sorted(assemblies):
        thermal_review(kind, configuration, compiled, result, protocol, references, document)
    annual = solar_review(configuration, compiled, result, references, document)
    return dict(assemblies=sorted(assemblies), thermal_and_part_f_verified=True, annual_solar_by_role=annual)


def _verify_annual_bridges(thermal, zones, conductance):
    from .penb_hourly import MONTH_HOURS

    hourly = thermal['hourly']
    if len(hourly) != sum(MONTH_HOURS):
        raise ValueError('Přejímka tepelných vazeb vyžaduje všech 8 760 hodin výsledku.')
    monthly_total = [0.] * len(MONTH_HOURS)
    for zone in zones:
        monthly = thermal['monthly_zone_balance']['zones'][zone.id]
        start = 0
        for index, (count, recorded) in enumerate(zip(MONTH_HOURS, monthly, strict=True)):
            end = start + count
            expected = conductance[zone.id] * math.fsum(
                row['zones'][zone.id]['air_temperature_c'] - hour.temperature_c
                for row, hour in zip(hourly[start:end], zone.hours[744+start:744+end], strict=True)) / 1000.
            if not _close(recorded['thermal_bridges_loss_kwh'], expected):
                raise ValueError('Hodinové toky tepelných vazeb neodpovídají bilanci zóny.')
            monthly_total[index] += expected
            start = end
    audit = thermal['boundary_flow_audit']
    if (any(not _close(row['thermal_bridges_net_kwh'], -expected)
            for row, expected in zip(audit['monthly'], monthly_total, strict=True))
            or not _close(audit['annual']['thermal_bridges_net_kwh'], -math.fsum(monthly_total))):
        raise ValueError('Měsíční nebo roční tepelný tok vazeb nesouhlasí s bilancí obálky.')


def solar_review(configuration, compiled, calculated, references, document):
    """Verify the selected solar ports and the corresponding annual balances."""
    if configuration.solar_evidence.method == 'iso52016_detailed':
        return _detailed_solar_review(configuration, compiled, calculated, references, document)

    import numpy as np

    from . import penb_climate
    from . import penb_solar_acceptance as solar
    from .penb_measures_proposals import _original_sources
    from .penb_shading import reference_orientation

    c = configuration
    evidence = c.solar_evidence
    explicit = c.solar_perez
    glazing = c.reference_glazing_optics
    if (explicit is None or c.solar_transposition != 'perez_mpo_midpoint_research'
            or explicit.epsilon_coefficient != 1.014 or isinstance(explicit.ground_reflectivity, list)
            or (explicit.latitude_deg, explicit.longitude_deg, explicit.utc_offset_hours) != (49.74, 15.34, 1.)
            or glazing is None or glazing.solar_factor_basis != 'normal_incidence'
            or glazing.incidence_correction_factor != .9 or c.reference_blind_control != 'iso52016_manual'
            or evidence.fixed_shading_factor.value != c.fixed_shading_factor or c.fixed_shading_factor > .75):
        raise ValueError('Přejímka sestavy vyžaduje klima MPO, doložený C.5(a) a referenční ruční clonu.')
    for digest in {glazing.source_basis.sha256, evidence.fixed_shading_factor.source_basis.sha256}:
        _original_sources(document, digest)
    area_by_surface = {row['id']:row for row in compiled['envelope']}
    climate = penb_climate.hourly()
    planes = compiled['plane_definitions']
    if (compiled['solar']['climate_sha256'] != penb_climate.EXPECTED_SHA256
            or {name:value.model_dump(mode='json') for name,value in explicit.planes.items()} != planes):
        raise ValueError('Doložené zdrojové klima a roviny neodpovídají ročnímu modelu.')
    year, warmup = solar.YEAR, solar.WARMUP
    irradiation = {name:[] for name in planes}
    for n, row in enumerate(climate):
        day, hour = n//24 + 1, n%24 + 1
        geometry = solar._geometry(day, hour, 49.74, 15.34, 1.)
        direct = explicit.direct_normal_w_m2[n]
        diffuse = explicit.diffuse_horizontal_w_m2[n]
        horizontal = direct * math.sin(math.radians(geometry[3]))
        if (explicit.day_of_year[n] != day or explicit.hour_ending[n] != hour
                or diffuse != row['diffuse_horizontal_w_m2'] or not solar._close(horizontal, row['beam_horizontal_w_m2'])
                or not solar._close(diffuse + horizontal, row['global_horizontal_w_m2'])
                or (geometry[3] == 0. and direct != 0.)):
            raise ValueError(f'Ve hodině {n+1} nesouhlasí zdrojové složky ozáření MPO.')
        for name, plane in planes.items():
            value = solar._plane_irradiance(day, geometry, diffuse, direct, explicit.ground_reflectivity,
                plane['azimuth_deg'], plane['tilt_deg'])
            if not 0. <= value <= 3000.:
                raise ValueError(f'Rovina {name} má nepodporované ozáření v hodině {n+1}.')
            irradiation[name].append(value)
    full = {name:np.array(values[-warmup:] + values) for name, values in irradiation.items()}
    temperatures = [row['temperature_c'] for row in climate]
    expected_temperature = temperatures[-warmup:] + temperatures
    roles = _physical_roles(compiled, references)
    annual = {}
    combined_balance = (len(roles['actual'].zones) > 1 or bool(compiled.get('pipeline_active_systems'))
        or any(zone.cooling_capacity_w > 0 for zone in roles['actual'].zones))
    for role, physical in roles.items():
        if set(area_by_surface) != {surface.id for zone in physical.zones for surface in zone.surfaces}:
            raise ValueError(f'{role}: neodpovídá soupis venkovních ploch.')
        transmitted = np.zeros(year + warmup)
        absorbed = np.zeros(year + warmup)
        for zone in physical.zones:
            if (zone.solar_convective_fraction != .1
                    or [h.temperature_c for h in zone.hours] != expected_temperature):
                raise ValueError(f'{role}/{zone.id}: neodpovídá tepelný vstup do zóny.')
            for surface in zone.surfaces:
                entry = area_by_surface[surface.id]
                construction = c.constructions[entry['construction']]
                azimuth, tilt = entry['azimuth_deg'], entry['tilt_deg']
                plane = f'a{azimuth:g}t{tilt:g}'
                if (surface.boundary != 'outdoors' or not _close(surface.area_m2, entry['area_m2'])
                        or planes[plane] != dict(azimuth_deg=azimuth,tilt_deg=tilt)):
                    raise ValueError(f'{role}: rovina nebo plocha výpočtového prvku {surface.id} nesouhlasí.')
                raw = full[plane]
                if 'projected_skylight' in entry:
                    declaration = c.projected_skylights[entry['projected_skylight']['skylight_id']]
                    share = surface.area_m2 / declaration.projected_area_m2
                    expected_gain = np.zeros_like(raw)
                    for facet in declaration.optics.facets:
                        plane = f'projected_skylight_a{facet.azimuth_deg:.17g}t{facet.tilt_deg:.17g}'
                        if planes[plane] != dict(azimuth_deg=facet.azimuth_deg, tilt_deg=facet.tilt_deg):
                            raise ValueError('Plocha skla světlíku musí používat vlastní doloženou rovinu.')
                        incident = full[plane] * c.fixed_shading_factor
                        g = (facet.glass_g_at_normal_incidence * facet.incidence_correction_factor
                             if role == 'actual' else .5 * .9)
                        blind = (np.asarray(solar._manual(incident))
                                 if role != 'actual' and reference_orientation(facet.azimuth_deg, facet.tilt_deg)['eligible'] else 1.)
                        expected_gain += share * facet.net_glazing_area_m2 * g * incident * blind
                    expected_port = expected_gain / surface.area_m2
                    expected_g, alpha = 1., 0.
                elif (entry['construction_kind'] == 'window' or
                        entry['construction_kind'] == 'door' and construction.glazing_optics is not None):
                    optics = construction.glazing_optics
                    if optics is None:
                        raise ValueError(f'{surface.id}: chybí doložené vlastnosti skla.')
                    wall_optics = entry.get('curtain_wall', {}).get('optics')
                    area = wall_optics['net_glass_area_m2'] if wall_optics else surface.area_m2 * optics.glazing_fraction
                    g = (optics.glass_solar_transmittance * (optics.incidence_correction_factor or 1.)
                         if role == 'actual' else .5 * .9)
                    expected_g, alpha = g * area / surface.area_m2 * c.fixed_shading_factor, 0.
                    expected_port = raw * np.asarray(solar._manual(raw * c.fixed_shading_factor)) if (
                        role != 'actual' and reference_orientation(azimuth, tilt)['eligible']) else raw
                elif entry['construction_kind'] == 'door':
                    expected_g, alpha, expected_port = 0., 0., raw
                else:
                    alpha = evidence.opaque_absorptance_by_construction[entry['construction']].value
                    expected_g, expected_port = 0., raw
                    if construction.absorptance != alpha or construction.glazing_optics is not None:
                        raise ValueError(f'{surface.id}: neprůsvitná plocha nemá doloženou pohltivost pro tuto větev.')
                values = np.array([h.irradiation_w_m2[surface.solar_plane] for h in zone.hours])
                if (not _close(surface.window_solar_transmittance, expected_g) or surface.solar_absorptance != alpha
                        or values.shape != expected_port.shape or not np.allclose(values, expected_port, rtol=2e-12, atol=1e-8)):
                    raise ValueError(f'{role}/{surface.id}: hodinové ozáření, optika nebo clona neodpovídá C.5(a).')
                transmitted += surface.area_m2 * expected_g * expected_port
                absorbed += surface.area_m2 * alpha * expected_port
        if not combined_balance:
            annual[role] = solar._check_result(calculated['cases'][role], physical, role,
                transmitted[warmup:].tolist(), absorbed[warmup:].tolist())
    if combined_balance:
        from .penb_detailed_shading_binding import annual_observations
        return annual_observations(calculated['cases'], roles.items(), roles)
    return annual


def _physical_roles(compiled, references):
    roles = {'actual': compiled['actual']}
    for purpose, role in (('classification', 'reference'), ('requirement', 'reference_requirement')):
        if references.get(purpose) is not None:
            roles[role] = references[purpose]['case']
    return roles


def _detailed_solar_review(configuration, compiled, calculated, references, document):
    """Reconstruct the fixed-obstacle flux once and verify the role heat ledgers."""
    from . import penb_climate, penb_detailed_shading_binding, penb_facet_shadows, penb_solar, penb_solar_iso, penb_solar_weather
    from .penb_measures_proposals import _original_sources
    from .penb_project_adapter import digest

    solar = compiled['solar']
    roles = _physical_roles(compiled, references)
    if (solar.get('climate_sha256') != penb_climate.EXPECTED_SHA256
            or configuration.reference_blind_control != 'iso52016_manual'
            or configuration.reference_glazing_optics is None
            or configuration.reference_glazing_optics.solar_factor_basis != 'normal_incidence'
            or configuration.reference_glazing_optics.incidence_correction_factor != .9):
        raise ValueError('Přejímka C.5(b) vyžaduje klima MPO a doloženou referenční optiku a clonu.')
    _original_sources(document, configuration.reference_glazing_optics.source_basis.sha256)
    for row in compiled['envelope']:
        if 'projected_skylight' in row or 'curtain_wall' in row:
            continue
        optics = configuration.constructions[row['construction']].glazing_optics
        if row['construction_kind'] not in ('window', 'door'):
            continue
        if optics is None:
            if row['construction_kind'] == 'window':
                raise ValueError('Přejímka C.5(b) vyžaduje doložený podíl skla a optiku každého okna.')
            continue
        _original_sources(document, optics.source_basis.sha256)
        if optics.incidence_correction_basis is not None:
            _original_sources(document, optics.incidence_correction_basis.sha256)
    planes = compiled['plane_definitions']
    explicit = configuration.solar_perez
    if explicit is None:
        radiation = penb_solar.mpo_perez(penb_climate.hourly(), planes)
        components = radiation['plane_components']
    else:
        if explicit.epsilon_coefficient != 1.014:
            raise ValueError('Přejímka C.5(b) vyžaduje ověřenou volbu složkové transpozice.')
        radiation = penb_solar_iso.calculate(explicit.model_copy(
            update={'planes': {name: penb_solar_iso.Plane(**values) for name, values in planes.items()}}))
        components = radiation['planes']
    altitude = radiation['geometry']['altitude_deg']
    azimuth = radiation['geometry']['azimuth_north_clockwise_deg']
    if (altitude != solar['geometry']['altitude_deg']
            or azimuth != solar['geometry']['azimuth_north_clockwise_deg']):
        raise ValueError('Hodinová geometrie stínění nesouhlasí s doloženým klimatem.')
    walls = (configuration.curtain_walls or {}).values()
    wall_geometries = {key: spec for wall in walls
                       for key, spec in wall.net_glass_shadow_geometry.items()}
    net_areas = {key: area for wall in walls
                 for key, area in (wall.net_glass_areas_m2 or {}).items()}
    zones_by_plane = {surface.solar_plane: zone for zone in roles['actual'].zones for surface in zone.surfaces}
    parent_by_opening = {row['source_opening']: row['parent_surface']
                         for row in compiled['geometry_audit']['openings']}
    audited_planes = solar.get('element_shading_audit', {}).get('planes', [])
    for row in audited_planes:
        name = row['plane']
        ids = row['source_ids']
        orientation = row['plane_geometry']
        source = ids[0]
        _original_sources(document, row['source_basis']['sha256'])
        distant = configuration.element_shading.get(source,
            configuration.element_shading.get(parent_by_opening.get(source)))
        if distant is not None:
            _original_sources(document, distant.source_basis.sha256)
        if source in wall_geometries:
            factors = penb_facet_shadows.aperture_sunlit_fraction(wall_geometries[source],
                **orientation, area_m2=net_areas[source], sun_altitude=altitude, sun_azimuth=azimuth)
        elif source in configuration.element_near_shading:
            near = configuration.element_near_shading[source]
            for obstacle in (*near.additional_distant_obstacles, near.sector_overhang):
                if obstacle is not None:
                    _original_sources(document, obstacle.source_basis.sha256)
            factors = list(penb_solar_weather.rectangular_window_sunlit_fraction(
                near, orientation['azimuth_deg'], altitude, azimuth, distant=distant))
        else:
            factors = penb_solar_weather.direct_shading(distant, altitude, azimuth)
        if digest([float(value) for value in factors]) != row['hourly_irradiance_sha256']['sunlit_fraction']:
            raise ValueError('Hodinový podíl oslunění pláště nesouhlasí s doloženými překážkami.')
        values = [hour.irradiation_w_m2[name] for hour in zones_by_plane[name].hours[-8760:]]
        _verify_incident(components[name], factors, values)
    checked_skylights = set()
    for row in compiled['envelope']:
        assembly = row.get('projected_skylight')
        if assembly is None or assembly['skylight_id'] in checked_skylights:
            continue
        skylight_id = assembly['skylight_id']
        checked_skylights.add(skylight_id)
        optics = configuration.projected_skylights[skylight_id].optics
        series = (penb_facet_shadows.sunlit_fractions(optics.shadow_geometry, optics.facets, altitude, azimuth)
                  if optics.shadow_geometry is not None else
                  (facet.fixed_obstacles.sunlit_fraction for facet in optics.facets))
        for facet, factors in zip(assembly['optical_facets'], series, strict=True):
            audit = facet['fixed_obstacle_audit']
            _original_sources(document, audit['source_basis']['sha256'])
            if digest([float(value) for value in factors]) != audit['sunlit_fraction_sha256']:
                raise ValueError('Hodinový podíl oslunění světlíku nesouhlasí s doloženou optickou rovinou.')
            incident = compiled['projected_skylight_incident_planes'][audit['incident_plane']]
            _verify_incident(components[audit['unshaded_plane']], factors, incident)
    physical = [(role, calculated['cases'][role]['physical_input']) for role in roles]
    penb_detailed_shading_binding.validate(configuration, compiled, physical)
    return penb_detailed_shading_binding.annual_observations(calculated['cases'], roles.items(), roles)


def _verify_incident(component, factors, observed):
    import numpy as np

    expected = (np.asarray(component['direct_and_circumsolar_w_m2']) * np.asarray(factors)
                + np.asarray(component['diffuse_w_m2']))
    if not np.allclose(observed, expected, rtol=1e-10, atol=1e-8):
        raise ValueError('Hodinové ozáření musí zahrnovat pevnou překážku právě jednou na přímé a cirkumsolární složce.')
