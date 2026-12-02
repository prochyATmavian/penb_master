"""Independent zonal H/TV service books for the legal reference substitution."""
import math

import numpy as np

from . import penb_auxiliary, penb_local_generation15316, penb_shared_supply
from .penb_future_fitout import (BIVALENT_CURVE_METHOD, BIVALENT_DHW_CURVE_METHOD, BIVALENT_TABLE_METHOD,
    LAW, ResidentialSharedDHWCoverage, reference_service)


def has_ordinary_room_heating(configuration, future_heat):
    return any(use.heating_enabled and zid not in future_heat for zid, use in configuration.zones.items())


def residential_source_book(coverage, zone_ids, useful_by_zone, hourly_sources, service_fraction,
                            *, useful_from_store=None):
    """A.1 central sources, allocated after physical dispatch at a fully mixed header."""
    total_output = sum(row['output'] for row in hourly_sources.values())
    if np.any((total_output <= 0.) & (useful_by_zone.sum(axis=0) > 1e-8)):
        raise ArithmeticError('Část užitečné potřeby nemá fyzický zdroj v bilanci společného vytápění.')
    source_rows, zone_rows = {}, {}
    for source_id, row in hourly_sources.items():
        output, hours, capacity = (row[key] for key in ('output', 'operating_hours', 'available_power_kw'))
        joint_hours = row.get('joint_operating_hours',0.)
        maximum_output = hours * capacity + joint_hours * row.get('joint_available_power_kw',0.)
        if np.any(output > maximum_output + 1e-8):
            raise ValueError(f'{source_id}: výkon a provozní doba nepokrývají dodávku společného zdroje.')
        if isinstance(coverage,ResidentialSharedDHWCoverage) and not np.allclose(output,maximum_output,rtol=1e-10,atol=1e-8):
            raise ValueError(f'{source_id}: dodávka pro TV neodpovídá doložené provozní době a výkonu podle tabulky A.1.')
        fraction = np.divide(output, total_output, out=np.zeros_like(output), where=total_output > 0.)
        delivered = (useful_by_zone * fraction).sum(axis=1)
        service_output = output * service_fraction
        service_hours = (hours + joint_hours) * service_fraction
        source_rows[source_id] = dict(useful_heat_kwh=float(delivered.sum()),
            generator_output_kwh=float(service_output.sum()),
            generator_input_kwh=float(np.sum(row['carrier_input'] * service_fraction)),
            equivalent_active_hours=float(service_hours.sum()),
            mean_output_kw=float(service_output.sum()/service_hours.sum()) if np.any(service_hours) else 0.)
        for index, zone_id in enumerate(zone_ids):
            zone_rows.setdefault(zone_id, {})[source_id] = float(delivered[index])
    zones = {}
    for index, (zone_id, hourly_useful) in enumerate(zip(zone_ids, useful_by_zone, strict=True)):
        by_source = zone_rows[zone_id]
        need = float(hourly_useful.sum())
        if not math.isclose(math.fsum(by_source.values()), need, rel_tol=1e-10, abs_tol=1e-8):
            raise ArithmeticError(f'{zone_id}: podíly zdrojů neuzavírají užitečnou potřebu vytápění.')
        stored = float(useful_from_store[index].sum()) if useful_from_store is not None else 0.
        total = need + stored
        zones[zone_id] = dict(useful_heat_kwh=need, useful_heat_by_source_kwh=by_source,
            coverage_percent_by_source={sid: 100 * value / total if total else 0. for sid, value in by_source.items()})
        if useful_from_store is not None:
            zones[zone_id].update(total_service_useful_heat_kwh=total,useful_heat_from_store_kwh=stored)
    standard = ('ČSN EN 15316-4-2:2020 čl. 5.9 a 6.6.3, vyhláška 264/2020 Sb., příloha 5 D.1 bod 2'
        if coverage.method == BIVALENT_DHW_CURVE_METHOD else
        'ČSN 73 0331-1:2020 A.1.1, tabulka A.1 a vyhláška 264/2020 Sb., příloha 5 D.1 bod 2')
    return dict(coverage.model_dump(mode='json'), by_zone=zones, sources=source_rows,
        **(dict(tabular_bivalent_witness=tabular_bivalent_witness(coverage,zones))
           if getattr(coverage,'tabular_bivalent',None) is not None else {}),
        standard=standard)


def _shared_ahu_plant_sources(configuration):
    if configuration.heating_supply is not None:
        return configuration.heating_supply.sources
    if configuration.shared_heating_dhw_supply is not None:
        return [source for source in configuration.shared_heating_dhw_supply.sources
                if any(power > 0. for power in np.atleast_1d(source.heating_available_kw))]
    return None


def bivalent_profiles(coverage, configuration):
    """Bind the D.1(2) curve exception to the same source and limits as dispatch."""
    if configuration.shared_heating_dhw_supply is not None:
        shared = configuration.shared_heating_dhw_supply
        primary = shared.sources[0]
        pump = primary.curve_heat_pump
        if primary.id != coverage.primary_source_id or pump is None or shared.service_priority != 'dhw_first':
            raise ValueError('Společná výkonová bivalence vyžaduje prioritní TČ s podklady pro vytápění i TV.')
        return {'heating': pump.heating, 'dhw': pump.dhw}
    supply = configuration.heating_supply
    if (supply is None or supply.dispatch != 'priority' or
            supply.sources[0].id != coverage.primary_source_id):
        raise ValueError('Hodinová bivalence vyžaduje prioritní TČ a skutečné dohřevy téže soustavy vytápění.')
    primary = supply.sources[0]
    profile = primary.heat_pump_profile
    if (primary.kind != 'heat_pump' or profile is None or profile.performance_map is None or
            not isinstance(profile.operating_conditions, list) or
            any(source.kind == 'heat_pump' for source in supply.sources[1:])):
        raise ValueError('Hodinová bivalence vyžaduje jedno hlavní TČ s doloženou mapou výkonu a podmínkami po 8 760 hodinách.')
    available = np.asarray(primary.available_power_kw)
    expected = np.array([point.full_load_output_kw if point.powered else 0. for point in profile.points])
    if not np.allclose(available, expected, rtol=1e-11, atol=1e-9):
        raise ValueError('Dostupné výkony hlavního TČ musejí odpovídat hodinové výkonové křivce a povolení regulace.')
    return {'heating': profile}


def tabular_bivalent_witness(coverage, zones):
    design = coverage.tabular_bivalent
    primary = coverage.primary_source_id
    maximum = design.maximum_annual_fraction
    achieved = {}
    for zid in coverage.residential_zone_ids:
        zone = zones[zid]
        need = zone.get('total_service_useful_heat_kwh',zone['useful_heat_kwh'])
        covered = zone['useful_heat_by_source_kwh'][primary]
        if not math.isfinite(need) or not math.isfinite(covered) or min(need,covered) < 0. or covered > maximum*need + 1e-8:
            raise ValueError(f'{zid}: roční pokrytí bivalentním TČ překročilo mez tabulky A.1 nebo má neplatnou bilanci.')
        achieved[zid] = covered/need if need else 0.
    return dict(primary_source_id=primary,maximum_annual_fraction=maximum,annual_fraction_by_zone=achieved,
        source_basis=design.source_basis.model_dump(mode='json'))


def tabular_heating_cap(coverage, heating_need, *, useful_by_zone=None, useful_from_store=None):
    if coverage is None or coverage.tabular_bivalent is None:
        return None
    design = coverage.tabular_bivalent
    fraction = design.requested_fraction if design.requested_fraction is not None else design.maximum_annual_fraction
    if useful_from_store is not None and design.requested_fraction is None:
        # A mixed header has one dispatch fraction for all connected rooms.
        # Translate the whole-service share into a cap at the residual header.
        with_store = useful_by_zone + useful_from_store
        limits = np.divide(fraction * with_store, useful_by_zone,
            out=np.ones_like(useful_by_zone), where=useful_by_zone > 0.)
        fraction = np.minimum(1.,limits.min(axis=0))
    return {coverage.primary_source_id: heating_need * np.asarray(fraction)}


def verify_bivalent_dispatch(coverage, configuration, operating_series, dhw_operating_series=None):
    profiles = bivalent_profiles(coverage, configuration)
    supply = configuration.heating_supply
    profile = profiles['heating']
    sid = coverage.primary_source_id
    heating = operating_series[sid]
    total = sum(row['output'] for row in operating_series.values())
    duration = 1.
    below_minimum = supply.below_minimum_heat_pump_control if supply is not None else None
    water_witness = {}
    joint_witness = {}
    heating_joint_output = 0.
    if 'dhw' in profiles:
        primary = configuration.shared_heating_dhw_supply.sources[0]
        water = dhw_operating_series[sid]
        water_total = sum(row['output'] for row in dhw_operating_series.values())
        budget = primary.array('available_hours')
        joint_hours = 0.
        water_joint_output = 0.
        if (pump := primary.simultaneous_heat_pump) is not None:
            joint = penb_shared_supply.joint_heat_pump_dispatch(pump, {'heating':total, 'dhw':water_total}, budget)
            joint_hours = joint['hours']
            heating_joint_output = joint['outputs']['heating']
            water_joint_output = joint['outputs']['dhw']
            for use, record in (('heating',heating),('dhw',water)):
                if (not np.allclose(record['joint_operating_hours'],joint_hours,rtol=1e-10,atol=1e-9)
                        or not np.allclose(record['joint_output'],joint['outputs'][use],rtol=1e-10,atol=1e-9)
                        or not np.allclose(record['joint_electricity_kwh'],joint['electricity_by_service'][use],
                            rtol=1e-10,atol=1e-9)):
                    raise ArithmeticError('Souběžná dodávka neodpovídá doloženému společnému režimu TČ.')
            joint_witness = dict(**pump.joint_evidence(),
                joint_electricity_kwh=float(joint['electricity'].sum()),
                joint_operating_hours=float(joint_hours.sum()),
                hours_with_joint_output=int(np.count_nonzero(joint_hours>1e-9)))
        water_power = water['available_power_kw']
        expected_water = np.minimum(np.maximum(0.,water_total-water_joint_output),water_power*(budget-joint_hours))
        water_time = np.divide(expected_water, water_power, out=np.zeros_like(budget), where=water_power > 0.)
        if not np.allclose(expected_water + water_joint_output, water['output'], rtol=1e-10, atol=1e-9) or not np.allclose(
                water_time, water['operating_hours'], rtol=1e-10, atol=1e-9):
            raise ArithmeticError('Společné TČ nedodrželo čas potřebný pro prioritní TV.')
        duration = np.maximum(0., budget - joint_hours - water_time)
        below_minimum = primary.curve_heat_pump.minimum_heating_load
        water_witness = dict(dhw_performance_map_basis=profiles['dhw'].performance_map.source_basis.model_dump(mode='json'),
            dhw_operating_conditions_basis=profiles['dhw'].performance_at_actual_conditions_basis.model_dump(mode='json'),
            dhw_priority=True, dhw_active_hours=float(water_time.sum()),
            heating_active_hours=float(heating['operating_hours'].sum()),
            maximum_combined_hourly_runtime=float(np.max(joint_hours + water_time + heating['operating_hours'])),
            hours_serving_both_in_sequence=int(np.count_nonzero((water_time > 1e-9) & (heating['operating_hours'] > 1e-9))))
    expected = np.minimum(np.maximum(0.,total-heating_joint_output), heating['available_power_kw'] * duration)
    if below_minimum == 'use_following_sources':
        if water_witness:
            ratios = np.array([p.minimum_continuous_load_ratio for p in profile.points])
            minimum = heating['available_power_kw'] * duration * (ratios - 1e-12)
        else:
            minimum = np.array([p.full_load_output_kw * p.minimum_continuous_load_ratio for p in profile.points]) - 1e-12
        expected[expected < minimum] = 0.
    if not np.allclose(expected + heating_joint_output, heating['output'], rtol=1e-10, atol=1e-9):
        raise ArithmeticError('Rozdělení tepla neodpovídá hodinovému výkonu hlavního TČ a prioritě dohřevu.')
    if water_witness and not np.allclose(heating['operating_hours'], np.where(expected > 0., duration, 0.),
            rtol=1e-10, atol=1e-9):
        raise ArithmeticError('Doba vytápění neodpovídá času zbývajícímu po prioritní TV.')
    expected += heating_joint_output
    backup = total - expected
    return dict(standard='Vyhláška 264/2020 Sb., příloha 5 D.1 bod 2',
        primary_source_id=sid, hours_checked=len(total),
        performance_map_basis=profile.performance_map.source_basis.model_dump(mode='json'),
        operating_conditions_basis=profile.performance_at_actual_conditions_basis.model_dump(mode='json'),
        control_basis=coverage.bivalent_control_basis.model_dump(mode='json'),
        heat_pump_active_hours=int(np.count_nonzero(expected > 1e-9)),
        backup_active_hours=int(np.count_nonzero(backup > 1e-9)),
        simultaneous_operation_hours=int(np.count_nonzero((backup > 1e-9) & (expected > 1e-9))), **water_witness, **joint_witness)


def bind(configuration):
    heat = {zid: row for zid,use in configuration.zones.items()
            if (row:=reference_service(use,'heating')) is not None}
    water = {zid: row for zid,use in configuration.zones.items()
             if (row:=reference_service(use,'dhw')) is not None}
    coverage = configuration.shared_ahu_residential_heating
    residential_owners = set()
    if heat:
        local_ids = [source.id for row in heat.values() for source in row.local_supplemental_heating]
        central_ids = {'heating', 'dhw'}
        for plant in (configuration.heating_supply, configuration.shared_heating_dhw_supply, configuration.dedicated_dhw_supply):
            if plant is not None:
                central_ids.update(source.id for source in plant.sources)
        if len(set(local_ids)) != len(local_ids) or central_ids.intersection(local_ids):
            raise ValueError('Lokální doplňkové vytápění vyžaduje vlastní jedinečné identifikátory zdrojů.')
        if any(row.local_supplemental_heating and not configuration.zones[zid].residential for zid, row in heat.items()):
            raise ValueError('Mez tabulky A.1 pro lokální zdroj v této větvi platí pro obytnou zónu.')
        priorities = set()
        buffers = set()
        for zid, row in heat.items():
            for source in row.local_supplemental_heating:
                exchanger = source.water_exchanger
                if exchanger is None:
                    continue
                if exchanger.dispatch_priority in priorities:
                    raise ValueError('Kamna s výměníkem vyžadují jedinečné doložené pořadí odběru společného vytápění.')
                priorities.add(exchanger.dispatch_priority)
                if exchanger.buffer is not None:
                    buffer = exchanger.buffer
                    store_id = buffer.layout.store.physical_store_id
                    if store_id in buffers or store_id in local_ids or store_id in central_ids:
                        raise ValueError('Jeden fyzický zásobník kamen musí mít vlastní ID a jediný účet zásoby.')
                    if buffer.ambient_zone_id is not None and buffer.ambient_zone_id not in configuration.zones:
                        raise ValueError('Využitelná ztráta zásobníku kamen musí odkazovat na skutečnou tepelnou zónu.')
                    buffers.add(store_id)
                for receiver in exchanger.water_fraction_by_zone:
                    if (receiver not in heat or heat[receiver].shared_ahu_heating_basis is None
                            or not configuration.zones[receiver].residential):
                        raise ValueError(f'{zid}/{source.id}: voda z výměníku vyžaduje doloženou obytnou větev společného koncového vytápění.')
        if (configuration.heating_emission is not None or configuration.heating_emissions_by_zone is not None
                or any(set(circuit.served_zone_ids)&heat.keys() for circuit in configuration.heating_circuits)):
            raise ValueError('Budoucí vytápění musí být oddělené od již modelovaného sdílení a rozvodů.')
        ordinary = has_ordinary_room_heating(configuration, heat)
        has_source = configuration.heating.kind != 'none'
        separate_ahu = any(row.separate_ahu_terminal_basis is not None for row in heat.values())
        shared_ahu = [row for row in heat.values() if row.shared_ahu_heating_basis is not None]
        explicit_sources = _shared_ahu_plant_sources(configuration) if shared_ahu else None
        if shared_ahu:
            if not has_source:
                raise ValueError('Společné vytápění registru VZT a koncových zařízení vyžaduje skutečnou výrobu tepla.')
            plant_ids = {source.id for source in explicit_sources or []}
            if len(plant_ids) > 1:
                residential_owners = {zid for zid, use in configuration.zones.items()
                    if use.residential and use.heating_enabled and
                    (zid not in heat or heat[zid].shared_ahu_heating_basis is not None)}
            if residential_owners:
                if coverage is None or set(coverage.residential_zone_ids) != residential_owners:
                    raise ValueError('Společná výroba s více zdroji a obytným vytápěním vyžaduje normové pokrytí doplňkových zdrojů po zónách.')
                if set(coverage.supplemental_source_ids) | {coverage.primary_source_id} != plant_ids:
                    raise ValueError('Tabulka A.1 vyžaduje rozlišit hlavní a doplňkové zdroje všech zařízení společného vytápění.')
                if coverage.method == BIVALENT_CURVE_METHOD:
                    bivalent_profiles(coverage, configuration)
                elif coverage.method == BIVALENT_TABLE_METHOD:
                    primary, *backups = explicit_sources
                    if (primary.id != coverage.primary_source_id or primary.kind != 'heat_pump'
                            or getattr(primary,'heat_pump_profile',None) is not None
                            or getattr(primary,'curve_heat_pump',None) is not None
                            or any(source.kind == 'heat_pump' for source in backups)):
                        raise ValueError('Tabulková bivalence vyžaduje jedno hlavní TČ bez výkonové křivky a doložené dohřevy.')
                elif any(source.kind == 'heat_pump' for source in explicit_sources):
                    raise ValueError('Bivalentní TČ vyžaduje vlastní řádek tabulky A.1 nebo doloženou hodinovou výkonovou křivku.')
                shared_water = configuration.shared_heating_dhw_supply
                water_sources = [source for source in shared_water.sources
                    if np.any(np.asarray(source.dhw_available_kw) > 0.)] if shared_water is not None else []
                if len(water_sources) > 1:
                    if (coverage.shared_dhw is None or
                            coverage.shared_dhw.primary_source_id not in {source.id for source in water_sources}):
                        raise ValueError('Společná obytná výroba vytápění a TV vyžaduje samostatné doložení řádku tabulky A.1 i pro teplou vodu.')
                    curve_water = coverage.shared_dhw.method == BIVALENT_DHW_CURVE_METHOD
                    if (curve_water != (coverage.method == BIVALENT_CURVE_METHOD)
                            or curve_water and coverage.shared_dhw.primary_source_id != coverage.primary_source_id):
                        raise ValueError('Hodinová výkonová bivalence společného TČ vyžaduje stejné zařízení a vlastní hodinovou volbu TV.')
                elif coverage.shared_dhw is not None:
                    raise ValueError('Doklad podílu TV patří pouze ke společné výrobě s více zdroji připojenými k přípravě TV.')
            plant_carriers = ({source.carrier for source in explicit_sources} if explicit_sources is not None
                              else {configuration.heating.carrier})
            for row in shared_ahu:
                if set(row.shared_ahu_heating_source_ids or []) != plant_ids:
                    raise ValueError('Budoucí vytápění musí doložit všechny zdroje připojené ke společné otopné soustavě VZT.')
                if row.heating_design.carrier not in plant_carriers:
                    raise ValueError('Pro společné vytápění registru VZT a koncových zařízení doložte zdroj se shodným energonositelem.')
        if ordinary and not has_source or not ordinary and has_source and not (separate_ahu or shared_ahu):
            raise ValueError('Skutečný zdroj vytápění musí odpovídat zónám mimo budoucí referenční soustavu.')
        if not ordinary and not shared_ahu and (configuration.heating_supply is not None
                or configuration.shared_heating_dhw_supply is not None):
            raise ValueError('Při výhradně budoucím vytápění nesmí být zadán samostatný skutečný zdroj vytápění.')
    if coverage is not None and not residential_owners:
        raise ValueError('Doložení obytného pokrytí patří pouze vytápěným obytným zónám se společným registrem a více zdroji.')
    if water and configuration.pv.thermal_preheater is not None:
        raise ValueError('Budoucí příprava TV se samostatným předehřevem vyžaduje doložit vlastnictví vody a ztrát.')
    if water and configuration.hot_water.enabled and set(water)==set(configuration.zones):
        raise ValueError('Všechny zóny s budoucí TV mají vlastní bilanci; skutečný společný zásobník by ztráty započetl dvakrát.')
    if (heat or water) and configuration.combined_stratified_store is not None:
        raise ValueError('Společný vrstvený zásobník vyžaduje samostatné doložení pokrytí skutečných a budoucích soustav.')
    detailed_water = configuration.stratified_dhw_store is not None or configuration.dhw_distribution is not None
    independent_water = configuration.hot_water.independent_scope
    shared_water = configuration.hot_water.shared_detailed_scope
    if water and detailed_water and independent_water is None and shared_water is None:
        raise ValueError('Podrobná společná soustava TV vyžaduje doložení rozdělení odběru mezi skutečné a budoucí zóny.')
    if independent_water is not None and (not water or not detailed_water or not configuration.hot_water.enabled
            or set(independent_water.zone_ids) != configuration.zones.keys()-water.keys()):
        raise ValueError('Samostatná podrobná soustava TV musí doložit právě skutečné zóny a žádnou budoucí zónu.')
    if shared_water is not None:
        specified = {zid for zid,use in configuration.zones.items() if use.future_fitout is not None
            and (service := use.future_fitout.services.get('dhw')) is not None and service.status == 'specified'}
        network = configuration.dhw_distribution
        if (not (detailed_water or shared_water.solar_store is not None) or not configuration.hot_water.enabled
                or configuration.combined_stratified_store is not None
                or configuration.hot_water.generator.kind == 'none' and configuration.stratified_dhw_store is None
                or configuration.pv.thermal_preheater is not None):
            raise ValueError('Sdílená TV vyžaduje jednu doloženou podrobnou soustavu přípravy teplé vody.')
        if (set(shared_water.future_zone_ids) != specified
                or set(shared_water.existing_zone_ids) | specified != configuration.zones.keys()-water.keys()):
            raise ValueError('Společná příprava TV vyžaduje úplné odběry a v budoucích zónách technicky určenou službu.')
        if bool(network and network.pump) != (shared_water.reference_circulation_auxiliary is not None):
            raise ValueError('Společná cirkulace TV vyžaduje jedno samostatné doložení příkonu a provozu pro obě reference.')
        if (recovery := shared_water.aggregate_recovery) is not None:
            if recovery.pipe_recoverable_fractions_by_zone.keys()-configuration.zones.keys():
                raise ValueError('Příjemce vratné ztráty souhrnného rozvodu musí být modelovaná zóna.')
            if recovery.storage_zone_id is not None and (recovery.storage_zone_id not in configuration.zones
                    or not (configuration.hot_water.storage_l or shared_water.solar_store is not None)):
                raise ValueError('Vratná stálá ztráta TV musí patřit známému zásobníku v modelované zóně.')
            if recovery.pipe_recoverable_fractions_by_zone and not configuration.hot_water.pipe_length_m:
                raise ValueError('Vratná ztráta souhrnného rozvodu vyžaduje doloženou délku uvnitř budovy.')
    stores = {}
    for row in water.values():
        design = row.dhw_design
        if design.shared_storage is not None:
            stores.setdefault(design.shared_storage.id, []).append(design)
    for store_id, designs in stores.items():
        first = designs[0]
        store = first.shared_storage
        if (len(designs) < 2 or store.ambient_zone_id not in configuration.zones
                or not math.isclose(math.fsum(d.shared_storage.standing_loss_share for d in designs),
                                    1., rel_tol=0., abs_tol=1e-9)):
            raise ValueError(f'{store_id}: společný zásobník potřebuje známou zónu umístění a součet podílů ztrát 1 alespoň pro dva odběry.')
        for design in designs:
            member = design.shared_storage
            if ((design.storage_l, design.storage_recovery_fraction, design.hot_c, design.carrier)
                    != (first.storage_l, first.storage_recovery_fraction, first.hot_c, first.carrier)
                    or member.ambient_zone_id != store.ambient_zone_id or member.source_basis != store.source_basis):
                raise ValueError(f'{store_id}: společný zásobník musí mít shodný objem, teplotu, energonositel a hranici vratných ztrát.')
    return heat,water


def _local_heat(sources, useful, zone_id, carriers, auxiliary):
    """A.1 seasonal generation serving only residual room heat after AHU."""
    remaining = useful.copy()
    annual_need = float(useful.sum())
    audit = {}
    for source in sources:
        maximum = source.maximum_annual_fraction
        fraction = source.requested_fraction if source.requested_fraction is not None else maximum
        capacity = source.nominal_room_output_kw * np.asarray(source.available_fraction)
        delivered = np.minimum(np.minimum(remaining, useful * np.asarray(fraction)), capacity)
        annual_output = float(delivered.sum())
        if annual_output > maximum * annual_need + 1e-8:
            raise ValueError(f'{zone_id}/{source.id}: roční podíl lokálního zdroje přesahuje mez tabulky A.1.')
        if maximum == 0.:
            aux = np.zeros_like(useful)
            aux_audit = None
        else:
            aux, aux_audit = penb_auxiliary.evaluate(source.auxiliary, delivered)
        remaining -= delivered
        fuel = delivered / source.seasonal_efficiency_lhv
        if annual_output > 0.:
            carriers.setdefault(source.carrier, np.zeros_like(useful))
            carriers[source.carrier] += fuel
        auxiliary += aux
        audit[source.id] = dict(source_basis=source.source_basis.model_dump(mode='json'),
            category=source.category, carrier=source.carrier, nominal_output_kw=source.nominal_room_output_kw,
            generation_efficiency=source.seasonal_efficiency_lhv, useful_need_kwh=annual_output,
            generator_input_kwh=float(fuel.sum()), auxiliary_electricity_kwh=float(aux.sum()),
            zone_terminal_need_kwh=annual_need, maximum_annual_fraction=maximum,
            auxiliary_audit=aux_audit, standard='ČSN 73 0331-1:2020 čl. A.1.1 a tabulka A.1')
    return remaining, audit


def _local_heating_books(zone_ids, heat, heating_zones, assignments, carriers, auxiliary, *, thermal=None, recovery=None):
    """Allocate documented air and water ports before common generation."""
    original = dict(zip(zone_ids, heat, strict=True))
    remaining = {zid: values.copy() for zid, values in original.items()}
    water_ports = {}
    audit = {}
    hydronic_sources = []
    for zid, row in heating_zones.items():
        if not row.local_supplemental_heating:
            continue
        expected = [source.model_dump(mode='json') for source in row.local_supplemental_heating]
        assigned = assignments.get(zid, {}).get('heating', {})
        if assigned.get('local_supplemental_heating') != expected:
            raise ValueError(f'{zid}: předané lokální zdroje tepla neodpovídají doloženému zadání.')
        direct = [source for source in row.local_supplemental_heating if source.water_exchanger is None]
        remaining[zid], audit[zid] = _local_heat(direct, original[zid], zid, carriers, auxiliary)
        hydronic_sources.extend((zid, source) for source in row.local_supplemental_heating if source.water_exchanger is not None)

    emission_efficiency = .88
    for host, source in sorted(hydronic_sources, key=lambda item: item[1].water_exchanger.dispatch_priority):
        exchanger = source.water_exchanger
        nominal_air, nominal_water = source.nominal_room_output_kw, exchanger.nominal_water_output_kw
        efficiency = exchanger.combustion_efficiency_lhv
        fuel_power, _, water_ratio = penb_local_generation15316.stove_output_parameters(
            nominal_air, nominal_water, efficiency)
        available = np.asarray(source.available_fraction)
        maximum = source.maximum_annual_fraction
        fraction = np.asarray(source.requested_fraction if source.requested_fraction is not None else maximum)
        water_fractions = {zid: np.asarray(value) for zid, value in exchanger.water_fraction_by_zone.items()}
        distribution = {zid: _heating_distribution_efficiency(heating_zones[zid].heating_design) for zid in water_fractions}
        air_output = np.full_like(original[host], nominal_air) * available
        recipients = list(dict.fromkeys([host, *water_fractions]))
        if source.category == 'automatic_water_exchanger':
            # Equation 81: bound the combined rating by the receiving room's
            # available heat demand. The time in beta_max cancels here.
            air_output = np.minimum(air_output, remaining[host] * nominal_air / (efficiency * (nominal_air + nominal_water)))
        allowed = {zid:np.minimum(remaining[zid], original[zid]*fraction) for zid in recipients}
        buffer = exchanger.buffer
        buffer_audit = None
        if buffer is None:
            for zid in recipients:
                water_share = water_fractions.get(zid, 0.)
                useful_per_air = (1. if zid == host else 0.) + water_ratio * water_share * distribution.get(zid, 1.) * emission_efficiency
                limit = np.divide(allowed[zid], useful_per_air, out=np.full_like(allowed[zid], np.inf), where=useful_per_air > 0.)
                air_output = np.minimum(air_output, limit)
            water_output = water_produced = air_output * water_ratio
            buffer_auxiliary = 0.
        else:
            from .penb_fitout_stove_buffer import dispatch

            useful_per_water = {zid:share*distribution[zid]*emission_efficiency for zid,share in water_fractions.items()}
            water_need = np.minimum.reduce([np.divide(allowed[zid], factor, out=np.full_like(allowed[zid], np.inf), where=factor>0.)
                for zid,factor in useful_per_water.items()])
            ambient_zone = buffer.ambient_zone_id
            ambient = (buffer.declared_ambient_c if buffer.declared_ambient_c is not None else
                [hour['zones'][ambient_zone]['air_temperature_c'] for hour in thermal['hourly']])
            air_output, water_output, water_produced, buffer_auxiliary, storage_recovery, buffer_audit = dispatch(
                buffer,source,air_limit=np.minimum(air_output,allowed[host]),water_need=water_need,
                host_allowance=allowed[host],host_share=np.broadcast_to(useful_per_water.get(host,0.),air_output.shape),
                ambient=np.broadcast_to(ambient,air_output.shape))
            if ambient_zone is not None:
                recovery[zone_ids.index(ambient_zone)] += storage_recovery
        useful_heat = emission_input = 0.
        by_zone = {}
        for zid in recipients:
            direct_heat = air_output if zid == host else np.zeros_like(air_output)
            water_heat = water_output * water_fractions.get(zid, 0.)
            water_after_distribution = water_heat * distribution.get(zid, 1.)
            useful = direct_heat + water_after_distribution * emission_efficiency
            remaining[zid] = np.maximum(0., remaining[zid] - useful)
            if zid in water_fractions:
                water_ports.setdefault(zid, np.zeros_like(air_output))
                water_ports[zid] += water_heat
            output, need = float(useful.sum()), float(original[zid].sum())
            if output > maximum * need + 1e-8:
                raise ValueError(f'{zid}/{source.id}: součet přímého a vodního tepla překročil roční mez tabulky A.1.')
            useful_heat += output
            emission_input += float((direct_heat + water_after_distribution).sum())
            by_zone[zid] = dict(useful_need_kwh=output, zone_terminal_need_kwh=need,
                room_heat_kwh=float(direct_heat.sum()), water_generator_output_kwh=float(water_heat.sum()))
        on = air_output / nominal_air
        load = np.divide(on, available, out=np.zeros_like(on), where=available > 0.)
        fuel = on * fuel_power
        aux = (on * exchanger.burner_auxiliary_kw + available * exchanger.blower_auxiliary_kw
            + np.maximum(0., available - on) * exchanger.standby_auxiliary_kw + buffer_auxiliary)
        if np.any(fuel):
            carriers.setdefault(source.carrier, np.zeros_like(fuel))
            carriers[source.carrier] += fuel
        auxiliary += aux
        generated = float((air_output + water_produced).sum())
        audit[host][source.id] = dict(source_basis=source.source_basis.model_dump(mode='json'),
            water_exchanger_basis=exchanger.source_basis.model_dump(mode='json'), method=exchanger.method,
            category=source.category, carrier=source.carrier, nominal_output_kw=nominal_air + nominal_water,
            generation_efficiency=efficiency, useful_need_kwh=useful_heat,
            generator_input_kwh=float(fuel.sum()), generator_output_kwh=generated,
            room_heat_kwh=float(air_output.sum()), water_generator_output_kwh=float(water_produced.sum()),
            distribution_efficiency=emission_input / generated if generated else None,
            emission_efficiency=useful_heat / emission_input if emission_input else None,
            auxiliary_electricity_kwh=float(aux.sum()), burner_on_hours=float(on.sum()),
            maximum_hourly_load_fraction=float(np.max(load)),
            combustion_loss_kwh=float(fuel.sum()) - generated, maximum_annual_fraction=maximum,
            by_zone=by_zone, automatic_load_limit_eq81=source.category == 'automatic_water_exchanger',
            **(dict(water_buffer=buffer_audit) if buffer_audit is not None else {}),
            standard='ČSN EN 15316-4-8:2019 čl. 8.3, rovnice 77 až 81 a ČSN 73 0331-1 tabulka A.1')
    return remaining, water_ports, audit


def _heating_distribution_efficiency(design):
    return 1. if design.distribution_boundary == 'outside' else .9


def reference_storage_volume(configuration):
    standalone = [configuration.hot_water.storage_l] if configuration.hot_water.enabled else []
    shared = {}
    for zone in configuration.zones.values():
        if (service := reference_service(zone,'dhw')) is None:
            continue
        design = service.dhw_design
        if design.shared_storage is None:
            standalone.append(design.storage_l)
        else:
            shared[design.shared_storage.id] = design.storage_l
    return math.fsum((*standalone,*shared.values()))


def shared_dhw_handoff(configuration):
    water = configuration.hot_water
    scope = water.shared_detailed_scope
    if scope is None:
        return None
    tank = configuration.stratified_dhw_store
    network = configuration.dhw_distribution
    solar_store = scope.solar_store
    return dict(scope=scope.model_dump(mode='json'),
        storage_volume_l=solar_store.volume_l if solar_store is not None else water.storage_l,
        physical_store_id=(solar_store.physical_store_id if solar_store is not None else
            tank.layout.store.physical_store_id if tank is not None else None),
        detailed_distribution_basis=network.source_basis.model_dump(mode='json') if network is not None else None,
        hot_c=water.hot_c,cold_c=water.cold_c,reference_inside_pipe_length_m=water.pipe_length_m,
        reference_pipe_operation=water.pipe_loss_operation,legal_source=LAW)


def shared_dhw_account(configuration, services, zone_ids, draws, request, *, reference):
    handoff = shared_dhw_handoff(configuration)
    if services.get('shared_detailed_dhw_scope') != handoff:
        raise ValueError('Předané zapojení společné podrobné TV neodpovídá doložené soustavě.')
    if handoff is None:
        return None, 0.
    scope = configuration.hot_water.shared_detailed_scope
    by_zone = {}
    for zid in (*scope.existing_zone_ids,*scope.future_zone_ids):
        litres = float(draws[zone_ids.index(zid)].sum())
        by_zone[zid] = dict(draw_l=litres,
            useful_need_kwh=litres*4.18*(handoff['hot_c']-handoff['cold_c'])/3600)
    auxiliary = 0.
    audit = None
    if reference and scope.reference_circulation_auxiliary is not None:
        auxiliary,audit = penb_auxiliary.evaluate(scope.reference_circulation_auxiliary,request,reference=True)
    return dict(handoff=handoff,by_zone=by_zone,reference_circulation_auxiliary=audit),auxiliary


def dhw_room_recovery(recover, zone_ids, water, losses_zone, shared_dhw, tank_losses, pipe_losses, *, detailed):
    if shared_dhw is None:
        recover += losses_zone * water.recoverable_loss_fraction
        return
    recovery = water.shared_detailed_scope.aggregate_recovery
    if recovery is None:
        return
    storage_by_zone, pipe_by_zone = {}, {}
    if (zid := recovery.storage_zone_id) is not None:
        values = tank_losses * recovery.storage_recoverable_fraction
        recover[zone_ids.index(zid)] += values
        storage_by_zone[zid] = float(values.sum())
    if not detailed:
        for zid,fraction in recovery.pipe_recoverable_fractions_by_zone.items():
            values = pipe_losses * fraction
            recover[zone_ids.index(zid)] += values
            pipe_by_zone[zid] = float(values.sum())
    shared_dhw['aggregate_recovery_kwh_by_zone'] = dict(storage=storage_by_zone,pipe=pipe_by_zone)


def _water_header_need(spec, litres, storage_rate, *, solar_owns_storage=False):
    """Gross future-DHW service need, independent of its heat supplier."""
    useful = litres*4.18*(spec.hot_c-spec.cold_c)/3600
    storage = 0. if solar_owns_storage else spec.storage_l*storage_rate/24000
    if spec.shared_storage is not None:
        storage *= spec.shared_storage.standing_loss_share
    runtime = litres>0 if spec.pipe_operation=='draw_hours' else np.ones(8760,dtype=bool)
    pipe = runtime*spec.pipe_inside_m*150/24000
    requirement = useful+storage+pipe
    return dict(useful=useful,requirement=requirement,storage=storage,pipe=pipe,
        storage_recovery=storage*spec.storage_recovery_fraction,
        pipe_recovery=pipe*spec.indoor_pipe_recovery_fraction)


def future_dhw_header_needs(configuration, services):
    """Read-only pre-generation port; solar/stateful ownership stays separate."""
    _, water = bind(configuration)
    rate = 7. if reference_storage_volume(configuration)<=400. else 5.
    return {zid:_water_header_need(row.dhw_design,
        np.asarray(services['zones'][zid]['dhw_l'],dtype=float),rate)['requirement']
        for zid,row in water.items()}


def future_dhw_header_ports(configuration, services):
    """One physical shared vessel is one recipient, with owned zone shares."""
    _,water=bind(configuration)
    needs=future_dhw_header_needs(configuration,services)
    ports={}
    for zid,row in water.items():
        storage=row.dhw_design.shared_storage
        target='shared_future_DHW:'+storage.id if storage is not None else 'future_DHW:'+zid
        port=ports.setdefault(target,dict(need_kwh=np.zeros(8760),need_by_zone={}))
        port['need_kwh']+=needs[zid]
        port['need_by_zone'][zid]=needs[zid]
    return ports


def calculate(configuration, zone_ids, heat, draws, services, *, reference, shared_ahu_heating=False,
        terminal_assignments=None, thermal=None, solar_system=None, dhw_header_credits=None):
    """Move the selected needs out of the physical plant's hourly inputs."""
    heating_zones,water_zones = bind(configuration)
    credits={}
    if dhw_header_credits:
        if reference or set(dhw_header_credits)-set(water_zones) or solar_system is not None:
            raise ValueError('Využití tepla vyžaduje vlastní skutečné hlavičky budoucí TV bez druhé solární priority.')
        for zid,values in dhw_header_credits.items():
            vector=np.asarray(values)
            if vector.shape!=(8760,) or vector.dtype.kind not in 'if' or not np.all(np.isfinite(vector)) or np.any(vector<0.):
                raise ValueError('Zápočet tepla hlavičky TV potřebuje úplnou nezápornou číselnou hodinovou řadu.')
            credits[zid]=vector.astype(float)
    if (scope := configuration.hot_water.independent_scope) is not None:
        if services.get('independent_dhw_scope') != scope.model_dump(mode='json'):
            raise ValueError('Předané vlastnictví podrobné přípravy TV neodpovídá doloženým zónám.')
    if not heating_zones and not water_zones:
        return None
    carriers = {'heating': {}, 'dhw': {}}
    auxiliary = {key: np.zeros(8760) for key in carriers}
    recovery = np.zeros_like(heat)
    audit = {}
    shared_heat = {}
    solar_ports = {}
    solar_connections=solar_system.project_connections if solar_system is not None else None
    storage_volume=reference_storage_volume(configuration)
    if (not reference and solar_system is not None and solar_system.method_a_store is not None
            and (solar_connections is None or not solar_connections.dhw_tank_is_fitout_storage)):
        # The ordinary aggregate's zero volume disables duplicate losses.
        # Its real Method A vessel still counts toward the building threshold.
        storage_volume+=solar_system.store.volume_l
    storage_rate = 7. if storage_volume<=400. else 5.
    local_room_needs, local_water, local_heating = {}, {}, {}
    if not reference and any(row.local_supplemental_heating for row in heating_zones.values()):
        local_room_needs, local_water, local_heating = _local_heating_books(
            zone_ids, heat, heating_zones, terminal_assignments or {}, carriers['heating'], auxiliary['heating'],
            thermal=thermal,recovery=recovery)
    water_owners = np.ones(len(zone_ids), dtype=bool)
    for index,zid in enumerate(zone_ids):
        for key,selection in (('heating',heating_zones),('dhw',water_zones)):
            row = selection.get(zid)
            if row is None:
                continue
            spec = getattr(row,key+'_design')
            carrier = 'gas' if reference else spec.carrier
            connected_solar = not reference and solar_connections is not None and zid in getattr(solar_connections,key)
            if key=='heating':
                useful = local_room_needs[zid] if zid in local_room_needs else heat[index].copy()
                generation_efficiency = .92
                distribution_efficiency = _heating_distribution_efficiency(spec)
                emission_efficiency = .88
                after_emission = useful/emission_efficiency
                requirement = after_emission/distribution_efficiency
                recovered = (requirement-after_emission)*spec.indoor_distribution_recovery_fraction
                terms = dict(distribution_efficiency=distribution_efficiency,emission_efficiency=emission_efficiency,
                    distribution_loss_kwh=float((requirement-after_emission).sum()))
                if zid in local_water:
                    injection = local_water[zid]
                    recovered += injection * (1. - distribution_efficiency) * spec.indoor_distribution_recovery_fraction
                    terms['local_water_generator_output_kwh'] = float(injection.sum())
                heat[index]=0.
            else:
                litres = np.asarray(services['zones'][zid]['dhw_l'], dtype=float)
                generation_efficiency = .88
                solar_owns_storage = connected_solar and solar_connections.dhw_tank_is_fitout_storage
                need=_water_header_need(spec,litres,storage_rate,solar_owns_storage=solar_owns_storage)
                useful,requirement,storage,pipe=(need[key] for key in ('useful','requirement','storage','pipe'))
                shared_storage = spec.shared_storage
                storage_recovery = need['storage_recovery']
                recovered = storage_recovery+need['pipe_recovery']
                terms = dict(draw_l=float(litres.sum()),tank_loss_kwh=float(storage*8760),
                    indoor_pipe_loss_kwh=float(pipe.sum()),outdoor_pipe_loss_kwh=0.,
                    wastewater_recovery_kwh=0.,
                    distribution_efficiency=float(useful.sum()/requirement.sum()) if np.any(requirement) else None,
                    emission_efficiency=None)
                if shared_storage is not None:
                    recovery[zone_ids.index(shared_storage.ambient_zone_id)]+=storage_recovery
                    recovered=pipe*spec.indoor_pipe_recovery_fraction
                    terms['shared_storage']=dict(shared_storage.model_dump(mode='json'),
                        total_storage_l=spec.storage_l, standing_loss_wh_l_day=0. if solar_owns_storage else storage_rate,
                        recoverable_tank_gain_kwh=float(storage_recovery*8760))
                if solar_owns_storage:
                    terms['storage_loss_origin'] = 'solar_generation'
                draws[index]=0.
                water_owners[index]=False
            aux,aux_audit = penb_auxiliary.evaluate(spec.auxiliary,
                requirement + local_water.get(zid, 0.) if key=='heating' else requirement, reference=True)
            auxiliary[key]+=aux
            recovery[index]+=recovered
            if key=='dhw' and zid in credits:
                credit=credits[zid]
                if np.any(credit>requirement+1e-9):
                    raise ValueError('Dodávka odpadního tepla překročila vlastní potřebu hlavičky TV.')
                gross=requirement
                requirement=np.maximum(0.,gross-credit)
                terms.update(generator_output_before_reuse_kwh=float(gross.sum()),
                    reused_cooling_heat_kwh=float(credit.sum()),
                    residual_generator_output_kwh=float(requirement.sum()),
                    reuse_auxiliary_boundary='existing_DHW_service_auxiliary_on_gross_header_need_reuse_pumps_separate')
            if key == 'heating' and row.shared_ahu_heating_basis is not None:
                if not shared_ahu_heating:
                    raise ValueError('Společný zdroj vytápění vyžaduje společnou bilanci s ohřívačem VZT.')
                source_ids = row.shared_ahu_heating_source_ids if not reference else None
                shared_heat[zid] = dict(generator_output_need=requirement, useful_need=useful,
                    audit=dict(source_basis=row.shared_ahu_heating_basis.model_dump(mode='json'),
                        **(dict(heating_source_ids=source_ids) if source_ids else {}),
                        service_status=row.status, useful_need_kwh=float(useful.sum()),
                        emission_input_kwh=float(after_emission.sum()), generator_output_need_kwh=float(requirement.sum()),
                        auxiliary_electricity_kwh=float(aux.sum()), recoverable_gain_kwh=float(recovered.sum()),
                        auxiliary_audit=aux_audit, legal_source=LAW, **terms))
                continue
            delivered = requirement/generation_efficiency
            carriers[key].setdefault(carrier,np.zeros(8760))
            if not connected_solar:
                carriers[key][carrier]+=delivered
            audit.setdefault(zid,{})[key]=dict(carrier=carrier,source_basis=row.source_basis.model_dump(mode='json'),
                service_status=row.status,generation_efficiency=generation_efficiency,
                useful_need_kwh=float(useful.sum()),generator_input_kwh=float(delivered.sum()),
                auxiliary_electricity_kwh=float(aux.sum()),recoverable_gain_kwh=float(np.sum(
                    np.broadcast_to(recovered,(8760,)))),auxiliary_audit=aux_audit,
                legal_source=LAW,**terms)
            if connected_solar:
                solar_ports.setdefault(zid,{})[key] = dict(need=requirement,useful=useful)
    return dict(carriers=carriers,auxiliary=auxiliary,recovery=recovery,audit=audit,water_owners=water_owners,
        **(dict(solar_ports=solar_ports) if solar_ports else {}),
        **(dict(local_supplemental_heating=local_heating) if local_heating else {}),
        **(dict(shared_heating=shared_heat) if shared_heat else {}))
