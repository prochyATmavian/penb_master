"""Bind declared §6(2)(c) and (d) comparisons to Annex 1 and project data."""
import math

from .penb_measures_proposals import _original_sources
from . import penb_changed_equipment_rating, penb_reference_values, penb_refrigerated_envelope


# Annex 1, table 3. Efficiency thresholds are stored as ratios.
SYSTEM_LIMITS = {
    'replacement_seasonal_heat_generation_efficiency': (.80, 'efficiency'),
    'added_seasonal_heat_generation_efficiency': (penb_changed_equipment_rating.ADDED_GAS_BOILER_LIMIT, 'efficiency'),
    'compressor_cooling_eer': (2.7, 'factor'),
    'other_cooling_eer': (.5, 'factor'),
    'heat_pump_cop': (3., 'factor'),
    'balanced_heat_recovery_dry_efficiency_at_half_flow': (.60, 'efficiency'),
}


def _same(value, expected):
    return expected is not None and math.isfinite(value) and math.isclose(
        value, expected, rel_tol=1e-10, abs_tol=1e-8)


def reasons(configuration, compiled, reference, document, *, calculated_systems=None):
    route = configuration.requirement_route
    changed = route.changed_requirements if route is not None else None
    if changed is None or reference.get('audit', {}).get('parameters', {}).get('requirement_regime') == 'nzeb_2022':
        return []

    problems = []
    selections = reference.get('audit', {}).get('reference_value_audit', {})
    envelope = {row['id']:row for row in compiled['envelope']}
    building = compiled['actual']
    zones = {zone.id for zone in building.zones if not zone.unconditioned and
             (zone.heating_capacity_w > 0 or zone.cooling_capacity_w > 0)}
    interface_zones = {row.id: {row.zone_a, row.zone_b} & zones for row in building.partitions
                       if len({row.zone_a, row.zone_b} & zones) == 1}
    design = configuration.envelope_design
    temperatures = design.zone_temperatures_c if design else {}
    cold_zones = penb_refrigerated_envelope.zones(configuration)
    cold_elements = compiled.get('refrigerated_envelope_audit', {})
    curtain_walls = {row['curtain_wall']['id']: (row['zone_id'], row['curtain_wall'])
                     for row in envelope.values() if 'curtain_wall' in row}
    curtain_assemblies = {info['section']['assembly_id'] for _,info in curtain_walls.values() if 'section' in info}
    design_source_needed = False
    for row in changed.elements:
        if row.id in curtain_walls:
            owner,curtain = curtain_walls[row.id]
            if owner not in zones:
                problems.append(f'{row.id}: výsek LOP neleží na obálce upravované zóny.')
                continue
            section = curtain.get('section')
            actual_u = section['u_w_m2k'] if section else curtain['whole_u_w_m2k']
            recommended = curtain['technical_limits']['recommended_u_w_m2k']
            design_source_needed = True
            if row.wall_mass is not None or not _same(row.actual_u_w_m2k, actual_u):
                target = 'doloženého výseku LOP' if section else 'celé sestavy LOP'
                problems.append(f'{row.id}: vyžaduje se skutečné U {target}.')
            if not _same(row.reference_u_w_m2k, recommended):
                target = 'výsek LOP' if section else 'celý LOP'
                problems.append(f'{row.id}: deklarovaná mez nesouhlasí s doporučenou hodnotou pro {target}.')
            elif ((penb_reference_values.round_changed_element_u(row.actual_u_w_m2k) <= recommended)
                    != (penb_reference_values.round_changed_element_u(actual_u) <= recommended)):
                problems.append(f'{row.id}: deklarované a vypočtené U leží na opačných stranách meze.')
            continue
        if row.id in curtain_assemblies:
            problems.append(f'{row.id}: pro měněný LOP uveďte ID příslušných doložených výseků po zónách.')
            continue
        element = envelope.get(row.id)
        if element is not None and 'curtain_wall' in element:
            info=element['curtain_wall']
            target='doloženého výseku' if 'section' in info else 'celé sestavy'
            problems.append(f"{row.id}: pro měněný LOP uveďte ID {target} {info['id']}.")
            continue
        material = (element['construction'] if element is not None else
                    compiled.get('partition_constructions', {}).get(row.id) if row.id in interface_zones else None)
        owners = ({element['zone_id']} & zones) if element is not None else interface_zones.get(row.id, set())
        construction = configuration.constructions.get(material)
        if not owners or construction is None:
            problems.append(f'{row.id}: chybí odpovídající konstrukce na hranici obálky.')
            continue
        actual_u = (element['u_w_m2k'] if element is not None and 'projected_skylight' in element
                    else construction.u_w_m2k)
        if not _same(row.actual_u_w_m2k, actual_u):
            problems.append(f'{row.id}: skutečné U nesouhlasí s konstrukcí v hodnoceném modelu.')
        (owner,) = owners
        if owner in cold_zones:
            cold = cold_elements.get(row.id)
            recommended = cold['changed_limit_u_w_m2k'] if cold else None
            if row.wall_mass is not None or recommended is None:
                problems.append(f'{row.id}: chybí použitelná samostatná mez podle ČSN 14 8102 pro měněný prvek chladírny nebo mrazírny.')
            elif row.reference_u_w_m2k != recommended:
                problems.append(f'{row.id}: deklarovaná mez U nesouhlasí s hodnotou z tabulky 2 pro chladírnu nebo mrazírnu.')
            elif (row.actual_u_w_m2k <= recommended) != (actual_u <= recommended):
                problems.append(f'{row.id}: deklarované a vypočtené U leží na opačných stranách meze.')
            continue
        selection_audit = selections.get(row.id, {})
        recommended = selection_audit.get('recommended_u_w_m2k')
        if row.wall_mass is not None:
            try:
                recommended = penb_reference_values.changed_wall_recommendation(
                    selection_audit.get('selection', {}), row.wall_mass.resolved_mass_class)
            except ValueError as error:
                problems.append(f'{row.id}: {error}')
                continue
        design_temperature = temperatures.get(owner)
        try:
            recommended = penb_reference_values.changed_element_recommendation(recommended, design_temperature)
        except ValueError as error:
            problems.append(f'{row.id}: {error}')
            continue
        design_source_needed |= not 18 <= design_temperature <= 22
        if row.reference_u_w_m2k != recommended:
            problems.append(f'{row.id}: deklarovaná mez U nesouhlasí s doporučenou hodnotou z tabulky 2.')
        elif ((penb_reference_values.round_changed_element_u(row.actual_u_w_m2k) <= recommended)
                != (penb_reference_values.round_changed_element_u(actual_u) <= recommended)):
            problems.append(f'{row.id}: deklarované a vypočtené U leží na opačných stranách meze.')

    for system in changed.systems:
        for criterion in system.criteria:
            key = f'{system.id}/{criterion.id}'
            limit = SYSTEM_LIMITS.get(criterion.indicator)
            if limit is None:
                problems.append(f'{key}: ukazatel nemá ověřenou větev tabulky 3. Použijte jeden z ukazatelů {", ".join(SYSTEM_LIMITS)}.')
                continue
            expected, quantity = limit
            if quantity == 'efficiency':
                units = {'%': 100, '1': 1}
            else:
                units = {'W/W': 1}
            scale = units.get(criterion.unit)
            if scale is None or criterion.reference_minimum != expected * scale:
                problems.append(f'{key}: jednotka nebo referenční mez nesouhlasí s tabulkou 3.')
            if not math.isfinite(criterion.actual):
                problems.append(f'{key}: skutečná hodnota musí být konečná.')
            rating_issue = penb_changed_equipment_rating.issue(criterion)
            rating = criterion.equipment_rating
            if not rating_issue and isinstance(rating, penb_changed_equipment_rating.SeasonalHeatGenerationRating):
                rating_issue = penb_changed_equipment_rating.seasonal_generator_issue(
                    rating, configuration, calculated_systems=calculated_systems)
            if rating_issue:
                problems.append(f'{key}: {rating_issue}')

    sources = {changed.source_basis.sha256}
    sources.update(row.actual_basis.sha256 for row in changed.elements)
    sources.update(row.wall_mass.source_basis.sha256 for row in changed.elements if row.wall_mass is not None)
    if design_source_needed:
        design_source = getattr(design, 'source_basis', None)
        if design_source is None:
            problems.append('Návrhová teplota mimo 18 až 22 °C vyžaduje původní projektový podklad.')
        else:
            sources.add(design_source.sha256)
    sources.update(criterion.actual_basis.sha256 for system in changed.systems for criterion in system.criteria)
    sources.update(criterion.equipment_rating.application_basis.sha256
        for system in changed.systems for criterion in system.criteria
        if isinstance(criterion.equipment_rating, (penb_changed_equipment_rating.LiquidLoadApplication,
            penb_changed_equipment_rating.WaterToAirRating, penb_changed_equipment_rating.ChillerRating)))
    sources.update(criterion.equipment_rating.fuel_conversion_basis.sha256
        for system in changed.systems for criterion in system.criteria
        if isinstance(criterion.equipment_rating, penb_changed_equipment_rating.SeasonalHeatGenerationRating)
        and criterion.equipment_rating.fuel_conversion_basis is not None)
    for system in changed.systems:
        for criterion in system.criteria:
            rating = criterion.equipment_rating
            if isinstance(rating, penb_changed_equipment_rating.AddedGasBoilerRating):
                sources.update((rating.installation_basis.sha256, rating.boiler.source_basis.sha256))
    if document is None:
        problems.append('Chybí původní projektové podklady k inventáři a skutečným hodnotám.')
    else:
        for sha in sorted(sources):
            try:
                _original_sources(document, sha)
            except ValueError:
                problems.append(f'Chybí ověřitelný původní projektový podklad s otiskem {sha}.')
    return problems
