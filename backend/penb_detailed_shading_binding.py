"""Bind detailed shading audit rows to the hourly inputs of each thermal role."""
import hashlib
import math

from .penb_hourly import MONTH_HOURS
from .penb_project_adapter import digest
from .penb_shading import manual_factors, reference_orientation


def validate(configuration, compiled, cases):
    evidence = configuration.solar_evidence
    if evidence is None or evidence.method != 'iso52016_detailed':
        return
    audit = compiled.get('solar', {}).get('element_shading_audit') or {}
    rows = audit.get('planes', [])
    plane_sources = {}
    for row in rows:
        plane_sources.setdefault(row['plane'], set()).update(row['source_ids'])
    envelope = {(item['zone_id'], item['id']): item for item in compiled['envelope']}
    base_surfaces = {(zone.id, surface.id): surface for zone in compiled['actual'].zones for surface in zone.surfaces}
    detailed = {key: surface.solar_plane for key, surface in base_surfaces.items()
        if surface.solar_plane in plane_sources}
    transparent = {key for key, item in envelope.items()
        if item['boundary'] == 'Outdoors' and (item['construction_kind'] == 'window' or
            item['construction_kind'] == 'door' and configuration.constructions[item['construction']].glazing_optics is not None)}
    projected = {key: item['projected_skylight'] for key, item in envelope.items()
                 if any('fixed_obstacle_audit' in row
                        for row in item.get('projected_skylight', {}).get('optical_facets', []))}
    if not transparent <= (detailed.keys() | projected.keys()):
        raise ValueError('Podrobné stínění postrádá hodinový podklad některé venkovní výplně.')
    rows_by_plane = {}
    for row in rows:
        plane = row['plane']
        checksum = row['hourly_irradiance_sha256']['shaded']
        if plane in rows_by_plane and rows_by_plane[plane] != checksum:
            raise ValueError('Podrobné stínění obsahuje rozdílné hodinové podklady pro jednu rovinu.')
        if row['plane_geometry'] != compiled['plane_definitions'][plane]:
            raise ValueError('Podrobné stínění odkazuje na jinou geometrii roviny.')
        rows_by_plane[plane] = checksum
    for role, case in cases:
        zone_by_id = {zone.id: zone for zone in case.zones}
        if projected:
            _validate_projected_facets(configuration, compiled, role, zone_by_id, projected)
        for (zid, sid), plane in detailed.items():
            zone = zone_by_id[zid]
            surface = next((item for item in zone.surfaces if item.id == sid), None)
            entry = envelope[zid, sid]
            if surface is None or not set(entry['source_ids']) <= plane_sources[plane]:
                raise ValueError(f'Podrobné stínění je přiřazené nesprávné ploše: {role}/{sid}.')
            series = [hour.irradiation_w_m2.get(plane) for hour in zone.hours]
            year_hours = sum(MONTH_HOURS)
            warmup_hours = MONTH_HOURS[-1]
            if (len(series) != year_hours+warmup_hours or None in series
                    or series[:warmup_hours] != series[-warmup_hours:]
                    or digest(series[warmup_hours:]) != rows_by_plane[plane]):
                raise ValueError(f'Hodinové ozáření neodpovídá auditu podrobného stínění: {role}/{sid}.')
            geometry = compiled['plane_definitions'][plane]
            controlled = (role in ('reference', 'reference_requirement') and (zid, sid) in transparent
                and configuration.reference_blind_control == 'iso52016_manual'
                and reference_orientation(**geometry)['eligible'])
            expected_plane = plane + '__reference_manual_blind' if controlled else plane
            if surface.solar_plane != expected_plane:
                raise ValueError(f'Podrobné stínění nepoužívá správný vstup ozáření: {role}/{sid}.')
            if controlled:
                factors = manual_factors(series)['factors']
                if any(hour.irradiation_w_m2.get(expected_plane) != value*factor
                        for hour, value, factor in zip(zone.hours, series, factors, strict=True)):
                    raise ValueError(f'Hodinové ozáření po aktivním stínění nesouhlasí: {role}/{sid}.')


def _validate_projected_facets(configuration, compiled, role, zones, projected):
    from .penb_projected_skylight import optical_gain

    planes = compiled['projected_skylight_incident_planes']
    reference = role != 'actual'
    for (zid, sid), assembly in projected.items():
        for facet in assembly['optical_facets']:
            audit = facet.get('fixed_obstacle_audit')
            plane = facet['incident_plane']
            if audit is None or plane != audit['incident_plane'] or digest(planes[plane]) != audit['shaded_irradiance_sha256']:
                raise ValueError(f'Ozáření roviny světlíku neodpovídá auditovanému stínění: {role}/{sid}.')
        expected, _ = optical_gain(assembly, planes,
            reference_optics=configuration.reference_glazing_optics if reference else None,
            manual_reference_blind=reference and configuration.reference_blind_control == 'iso52016_manual')
        zone = zones[zid]
        surface = next((item for item in zone.surfaces if item.id == sid), None)
        if (surface is None or surface.window_solar_transmittance != 1.
                or [hour.irradiation_w_m2.get(surface.solar_plane) for hour in zone.hours] != expected[-744:] + expected):
            raise ValueError(f'Hodinové zisky světlíku neodpovídají předaným rovinám: {role}/{sid}.')


def validate_results(configuration, compiled, cases, planned_cases):
    evidence = configuration.solar_evidence
    if evidence is None or evidence.method != 'iso52016_detailed':
        return
    compiled['solar'].pop('detailed_shading_result_binding', None)
    from .penb_assessment_calc import reference_plan
    roles = ('actual', 'reference')
    if reference_plan(compiled, configuration)['requirement_applicable']:
        roles += ('reference_requirement',)
    physical = [(role, cases[role]['physical_input']) for role in roles]
    validate(configuration, compiled, physical)
    observations = annual_observations(cases, planned_cases, roles)
    compiled['solar']['detailed_shading_result_binding'] = dict(
        observations_by_role=observations,monthly_zone_and_annual_gains_checked=True,
        exterior_absorption_by_surface_month_and_year_checked=True,normative_acceptance=False)


def annual_observations(cases, planned_cases, roles):
    """Bind planned solar ports to the solved inputs and the monthly and annual balances."""
    planned = dict(planned_cases)
    observations = {}
    for role in roles:
        case = cases[role]['physical_input']
        _validate_solar_operands(role,planned[role],case)
        thermal = cases[role]['thermal']
        identity = hashlib.sha256(case.model_dump_json().encode()).hexdigest()
        if thermal['input_sha256'] != identity or thermal['hours_calculated'] != sum(MONTH_HOURS):
            raise ValueError(f'Tepelný výstup neodpovídá hodinovému zadání stínění: {role}.')
        balances = thermal['monthly_zone_balance']['zones']
        annual = []
        for zone in case.zones:
            windows = [surface for surface in zone.surfaces if surface.window_solar_transmittance > 0]
            start = MONTH_HOURS[-1]
            for count, row in zip(MONTH_HOURS, balances[zone.id], strict=True):
                end = start + count
                expected = math.fsum(window.area_m2*window.window_solar_transmittance*
                    hour.irradiation_w_m2[window.solar_plane]
                    for hour in zone.hours[start:end] for window in windows)/1000.
                if not math.isclose(row['solar_gains_kwh'],expected,rel_tol=1e-10,abs_tol=1e-8):
                    raise ValueError(f'Měsíční solární zisky neodpovídají hodinovým vstupům: {role}/{zone.id}.')
                annual.append(expected)
                start = end
        expected = math.fsum(annual)
        if not math.isclose(thermal['annual_balance']['transmitted_solar_kwh'],expected,rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError(f'Roční solární zisky neodpovídají hodinovým vstupům: {role}.')
        absorbed = _validate_exterior_absorption(role,case,thermal['boundary_flow_audit'])
        observations[role] = dict(input_sha256=identity,transmitted_solar_kwh=expected,
            exterior_absorbed_solar_kwh=absorbed)
    return observations


def _validate_solar_operands(role, expected, actual):
    expected_zones = {zone.id:zone for zone in expected.zones}
    if set(expected_zones)!={zone.id for zone in actual.zones}:
        raise ValueError(f'Tepelný výpočet změnil zóny podrobného stínění: {role}.')
    for zone in actual.zones:
        original = expected_zones[zone.id]
        fields = ('boundary','area_m2','solar_absorptance','window_solar_transmittance','solar_plane')
        ports = {surface.id:tuple(getattr(surface,key) for key in fields) for surface in zone.surfaces}
        for surface in original.surfaces:
            if ports.get(surface.id)!=tuple(getattr(surface,key) for key in fields):
                raise ValueError(f'Tepelný výpočet změnil solární parametry plochy: {role}/{surface.id}.')
        if set(ports)!={surface.id for surface in original.surfaces}:
            raise ValueError(f'Tepelný výpočet změnil inventář ploch: {role}/{zone.id}.')
        planes = {surface.solar_plane for surface in original.surfaces if surface.boundary=='outdoors'}
        if len(zone.hours)!=len(original.hours) or any(
                hour.irradiation_w_m2.get(plane)!=base.irradiation_w_m2.get(plane)
                for hour,base in zip(zone.hours,original.hours) for plane in planes):
            raise ValueError(f'Tepelný výpočet změnil solární ozáření: {role}/{zone.id}.')


def _validate_exterior_absorption(role, case, audit):
    surfaces = {(zone.id,surface.id):(zone,surface) for zone in case.zones
        for surface in zone.surfaces if surface.boundary=='outdoors'}
    rows = {(row['zone_id'],row['surface_id']):row['absorbed_solar_kwh']
        for row in audit['surfaces'] if row['boundary']=='outdoors'}
    if set(rows)!=set(surfaces):
        raise ValueError(f'Výkaz vnější absorpce nepokrývá všechny venkovní plochy: {role}.')
    months = [0.]*len(MONTH_HOURS)
    for key,(zone,surface) in surfaces.items():
        factor = surface.area_m2*surface.solar_absorptance/1000.
        start = MONTH_HOURS[-1]
        values = []
        for i,count in enumerate(MONTH_HOURS):
            end = start+count
            value = factor*math.fsum(hour.irradiation_w_m2[surface.solar_plane]
                for hour in zone.hours[start:end]) if factor else 0.
            values.append(value)
            months[i]+=value
            start=end
        if not math.isclose(rows[key],math.fsum(values),rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError(f'Vnější absorpce plochy neodpovídá hodinovým vstupům: {role}/{key[1]}.')
    for value,row in zip(months,audit['monthly'],strict=True):
        if not math.isclose(row['absorbed_solar_kwh'],value,rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError(f'Měsíční vnější absorpce neodpovídá hodinovým vstupům: {role}.')
    total = math.fsum(months)
    if not math.isclose(audit['annual']['absorbed_solar_kwh'],total,rel_tol=1e-10,abs_tol=1e-8):
        raise ValueError(f'Roční vnější absorpce neodpovídá hodinovým vstupům: {role}.')
    return total
