"""Document-only projection of the consumed actual AHU/CHP source books.

No solver, national allocation or method acceptance is performed here.  A
nameplate is a documentary operand, never an annual peak or product test
point. Reference designs are deliberately excluded from installed equipment.
"""
from copy import deepcopy
import math

from .penb_active_systems import ActiveSystems, digest
from . import penb_detailed_ahu_models as detailed

VERSION = 'source-owned-active-systems-protocol-G-3'
SERVICES = ('heating', 'cooling', 'ventilation', 'humidity', 'dhw', 'lighting')


def _number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('Neplatný vykazovaný operand aktivní soustavy: ' + label)
    return float(value)


def _role(book, label):
    if not isinstance(book, dict) or book.get('role') != 'actual':
        raise ValueError('Protokol G vyžaduje skutečnou, nikoli referenční soustavu: ' + label)


def _basis(value):
    return value.model_dump(mode='json')


def _humidity_installed(zone):
    """Installed RH treatment is independent of its use in a particular year."""
    return (zone.humidifier is not None or
        (zone.cooling_coil is not None and
         any(limit < 100. for limit in zone.maximum_zone_rh_percent)))


def _installed_services(result, table, active, summaries):
    """Project actual installation facts, never a source's routing capability.

    The closed G mapper owns the actual lighting inventory.  A CHP dispatch
    priority merely says which heat ports the generator can serve; it cannot
    create a humidifier, a lighting installation, or another end use.
    """
    ahu = active.ahu.get('actual')
    humidity_zones = ([z.zone_id for z in ahu.zones if detailed.humidity_installed(ahu,z.zone_id)] if detailed.selected(ahu) else
        [z.zone_id for z in ahu.zones if _humidity_installed(z)] if ahu else [])
    lighting = table.get('lighting', [])
    lighting_zones = [r['zone_id'] for r in lighting if r.get('present') is True]
    for use, zones, origin in [
            ('lighting', lighting_zones, 'actual_zone_lighting_inventory'),
            ('humidity', humidity_zones, 'actual_AHU_humidity_installation')]:
        summaries[use].update(present=bool(zones), installed_zone_ids=zones,
            presence_origin=origin)
        if zones:
            summaries[use].pop('not_applicable_reason', None)
        else:
            summaries[use]['not_applicable_reason'] = 'No installed actual ' + use + ' equipment in its source inventory.'
    summaries['lighting'].update(kind='lighting', carrier='electricity',
        generation_factor=None, generation_factor_origin='not_applicable_to_lighting')
    # Source configuration is authoritative when the legacy generator kind
    # was merely the aggregate-schema placeholder replaced by the CHP.
    cfg = result.get('configuration', {})
    if isinstance(cfg.get('zones'), dict):
        summaries['heating']['present'] = any(z['heating_enabled'] for z in cfg['zones'].values())
        summaries['heating']['presence_origin'] = 'actual_zone_heating_configuration'
    if isinstance(cfg.get('hot_water'), dict):
        summaries['dhw']['present'] = cfg['hot_water']['enabled']
        summaries['dhw']['presence_origin'] = 'actual_DHW_configuration'
    if ahu and any(z.heating_coil is not None for z in (ahu.devices if detailed.selected(ahu) else ahu.zones)):
        summaries['heating'].update(present=True,
            presence_origin='actual_room_or_AHU_heating_installation')
    return {use: summaries[use]['present'] for use in ('heating', 'dhw', 'humidity')}


def systems_table(result, closed_table):
    """Deep-copy G, replacing inherited plants only by consumed actual sources.

    Missing documentary values are actionable missing_fields, not invented
    constants. Contradictory source/role bindings fail rather than silently
    reporting a different installation. Completeness is documentary only.
    """
    table = deepcopy(closed_table)
    systems = result['cases']['actual']['systems']
    raw = systems.get('active_systems_design')
    if raw is None:
        return table
    active = ActiveSystems.model_validate(raw)
    if 'actual' not in active.ahu and 'actual' not in active.chp:
        return table
    ports = systems.get('active_systems_source_ports')
    _role(ports, 'active_systems_source_ports')
    if ports.get('design_sha256') != digest(active.model_dump(mode='json')):
        raise ValueError('Vykazované aktivní soustavy mají jiný otisk použitého zadání.')
    missing = []

    def require(row, path, fields):
        row['missing_fields'] = list(fields)
        for field in fields:
            missing.append(dict(path=path + '.' + field,
                reason='Doplňte doložený údaj skutečně použité aktivní soustavy.'))

    summaries = {r['service']: r for r in table.get('services', [])}
    if len(summaries) != len(table.get('services', [])):
        raise ValueError('Protokol G obsahuje opakovanou službu.')
    for use in SERVICES:
        if use not in summaries:
            summaries[use] = dict(service=use, present=False, missing_fields=[])
        value = systems.get('end_uses', {}).get(use)
        if value is not None:
            summaries[use]['end_use_delivered_mwh'] = _number(value, 'end_uses.' + use) / 1000
    table['services'] = [summaries[u] for u in SERVICES]
    table.update(cogeneration=[], active_AHU=[])
    table.setdefault('humidity',[])
    installed = _installed_services(result, table, active, summaries)
    if table['humidity']:
        summaries['humidity']['present']=True
        summaries['humidity'].pop('not_applicable_reason',None)

    if 'actual' in active.chp:
        design = active.chp['actual']
        physical = systems.get('CHP_annual_physical')
        national = systems.get('CHP_national_accounting')
        composition = systems.get('CHP_PV_composition')
        _role(physical, 'CHP_annual_physical')
        _role(national, 'CHP_national_accounting')
        if physical.get('system_id') != design.system_id:
            raise ValueError('Kogenerace v protokolu neodpovídá použité fyzikální soustavě.')
        effective = design.model_dump(mode='json')
        effective['physical_input_sha256'] = ports['physical_input_sha256']
        if (physical.get('source_profile_sha256') != digest(effective)
                or physical.get('services_sha256') != design.services_sha256
                or physical.get('physical_input_sha256') != ports['physical_input_sha256']):
            raise ValueError('Kogenerace v protokolu nemá vazbu na použité zdrojové porty.')
        if (national.get('policy_sha256') != digest(active.chp_national['actual'].model_dump(mode='json'))
                or national.get('physical_result_sha256') != digest(physical)):
            raise ValueError('Národní účet kogenerace patří k jinému zdroji nebo metodě.')
        if (not isinstance(composition, dict)
                or composition.get('source_order') != 'CHP_NET_before_PV_then_PV_only_battery'):
            raise ValueError('Chybí oddělení kogenerace od navazujícího účtu FVE.')
        heat = {u: _number(physical.get('annual_heat_by_service_kwh', {}).get(u, 0.), 'CHP.heat.' + u)
                for u in ('heating', 'dhw', 'humidity')}
        backup = {u: _number(physical.get('annual_backup_by_service_kwh', {}).get(u, 0.), 'CHP.backup.' + u)
                  for u in heat}
        if any((heat[u] or backup[u]) and not installed[u] for u in heat):
            raise ValueError('Kogenerační tepelný port nemá odpovídající skutečně instalovanou službu.')
        served_services = [u for u in design.heat_service_priority if installed[u]]
        declared = active.chp_backup.get('actual')
        allowed = {u: bool(declared and getattr(declared, u) != 'absent') for u in heat}
        for use in heat:
            if backup[use] and not allowed[use]:
                missing.append(dict(path='cogeneration.backup.' + use,
                    reason='Zbytková potřeba nemá doložený instalovaný záložní zdroj.'))
        nameplate = active.chp_nameplates.get('actual')
        p = design.profile
        row = dict(system_id=design.system_id, role='actual', kind='cogeneration', carrier=design.fuel_carrier,
            services=served_services, heat_service_capabilities=list(design.heat_service_priority),
            source_basis=_basis(design.source_basis),
            nominal_thermal_output_kw=nameplate.nominal_thermal_output_kw if nameplate else None,
            nominal_gross_electric_output_kw=nameplate.nominal_gross_electric_output_kw if nameplate else None,
            nameplate_source_basis=_basis(nameplate.source_basis) if nameplate else None,
            nominal_output_origin='explicit_documentary_nameplate' if nameplate else 'missing',
            generation_method=design.method, component_method=physical.get('component_method'),
            generation_factor=None, generation_factor_origin='source_bound_load_diagram_not_constant_efficiency',
            product_test_points={k: getattr(p, k).model_dump(mode='json') for k in ('chp100_sup0', 'chp100_sup100')},
            minimum_continuous_thermal_output_kw=p.minimum_continuous_thermal_output_kw,
            controller=design.controller, electrical_output_boundary=design.profile.electrical_output_boundary,
            source_profile_sha256=physical['source_profile_sha256'],
            annual_physical=deepcopy(physical['annual']), annual_heat_by_service_kwh=heat,
            annual_backup_by_service_kwh=backup,
            source_coverage_percent={u: 100 * heat[u] / (heat[u] + backup[u]) if heat[u] + backup[u] else None for u in heat},
            backup_declaration=declared.model_dump(mode='json') if declared else None,
            national_method=national.get('method'), national_annual=deepcopy(national.get('annual')),
            source_order=composition['source_order'], fuel_is_not_onsite_solar=True,
            physical_import_is_not_national_delivered_index=True)
        require(row, 'cogeneration.' + design.system_id,
            [] if nameplate else ['nominal_thermal_output_kw', 'nominal_gross_electric_output_kw', 'nameplate_source_basis'])
        table['cogeneration'].append(row)
        # The older schema's obligatory boiler is not proof of a plant. Keep
        # only a currently used backup with a source-owned installation record.
        retained = []
        for equipment in table.get('equipment_sources', []):
            if equipment.get('branch') in {'stratified_dhw_store','combined_stratified_store'}:
                retained.append(equipment)
                continue
            uses = []
            for use in equipment.get('services', []):
                if use not in heat or (allowed[use] and backup[use] > 0):
                    uses.append(use)
            if uses:
                equipment['services'] = uses
                if set(uses) & set(heat):
                    equipment['backup_source_basis'] = _basis(declared.source_basis)
                    equipment['annual_backup_by_service_kwh'] = {u: backup[u] for u in uses if u in heat}
                retained.append(equipment)
        inventory = dict(row, branch='active_systems.chp.actual', source_id=design.system_id,
            binding_id='active_systems.chp.actual:' + design.system_id,
            nominal_output_kw=row['nominal_thermal_output_kw'],
            generation_factors={u: None for u in served_services},
            generation_factor_origins={u: 'source_bound_load_diagram_not_constant_efficiency' for u in served_services})
        retained.append(inventory)
        table['equipment_sources'] = retained
        for use in heat:
            if not installed[use]:
                continue
            if use not in design.heat_service_priority and not heat[use] and not backup[use]:
                continue
            service = summaries[use]
            backup_unit_input = service.get('unit_input_allocated_to_zones_mwh')
            service.update(present=True, kind='cogeneration_with_source_proven_backup' if backup[use] and allowed[use] else 'cogeneration',
                carrier=design.fuel_carrier, nominal_output_kw=row['nominal_thermal_output_kw'],
                nominal_output_origin=row['nominal_output_origin'], generation_factor=None,
                generation_factor_origin='source_bound_load_diagram_not_constant_efficiency',
                generation_method=design.method, CHP_useful_output_kwh=heat[use],
                backup_generator_need_kwh=backup[use], CHP_coverage_percent=row['source_coverage_percent'][use],
                equipment_binding_ids=[r['binding_id'] for r in retained if use in r.get('services', [])],
                unit_input_allocated_to_zones_mwh=None,
                unit_input_allocation_scope='not_applicable_to_CHP_common_fuel_source',
                backup_unit_input_allocated_to_zones_mwh=backup_unit_input,
                CHP_common_fuel_book_path='cogeneration.' + design.system_id + '.annual_physical.fuel_input_lhv_kwh',
                source_dispatch=None, missing_fields=list(row['missing_fields']))
            service.pop('not_applicable_reason', None)
            if backup[use] and not allowed[use]:
                service['missing_fields'].append('source_proven_backup')
        table['cogeneration_declared_method_available'] = True

    if 'actual' in active.ahu and detailed.selected(active.ahu['actual']):
        from .penb_detailed_ahu_services import project_reporting
        project_reporting(active.ahu['actual'],ports,table,summaries,require)

    if 'actual' in active.ahu and not detailed.selected(active.ahu['actual']):
        design = active.ahu['actual']
        book = ports.get('active_AHU')
        if (not isinstance(book, dict) or book.get('system_id') != design.system_id
                or book.get('source_profile_sha256') != digest(design.model_dump(mode='json'))
                or set(book.get('zones', {})) != {z.zone_id for z in design.zones}):
            raise ValueError('Aktivní VZT v protokolu nemá vazbu na skutečné použité zóny a zdroj.')
        nameplate = active.ahu_nameplates.get('actual')
        row = dict(system_id=design.system_id, role='actual', kind='active_AHU',
            source_basis=_basis(design.source_basis), generation_method=design.method,
            nominal_flow_m3_h=nameplate.nominal_supply_flow_m3_h if nameplate else None,
            nominal_output_origin='explicit_documentary_nameplate' if nameplate else 'missing',
            nameplate_source_basis=_basis(nameplate.source_basis) if nameplate else None,
            source_profile_sha256=book['source_profile_sha256'],
            source_book_sha256=book.get('source_book_sha256'),
            fan_electricity_owner='existing_ventilation_ledger_once', zones=[],
            seasonal_recovery_efficiency=None,
            recovery_method='source_bound_hourly_temperature_and_moisture_recovery_not_invented_seasonal_scalar')
        fields = [] if nameplate else ['nominal_flow_m3_h', 'nameplate_source_basis']
        duct_source=active.supply_ducts.get('actual')
        duct_book=book.get('post_AHU_distribution')
        if (duct_source is None)!=(duct_book is None):
            raise ValueError('Použité potrubí v protokolu neodpovídá zdrojovému zadání aktivní VZT.')
        if duct_source is not None:
            from .penb_ahu_duct_main import reporting_summary
            row['post_AHU_distribution']=reporting_summary(duct_book,duct_source,
                physical_input_sha256=ports['physical_input_sha256'],services_sha256=ports['services_sha256'])
        rcgroups=[g for g in design.central_groups or []if g.recirculation is not None]
        rcbook=book.get('recirculation')
        if bool(rcgroups)!=(rcbook is not None):
            raise ValueError('Recirkulační protokol neodpovídá skutečně použitému zdrojovému inventáři VZT.')
        if rcbook is not None:
            if (rcbook.get('role')!='actual' or rcbook.get('source_profile_sha256')!=book['source_profile_sha256']
                    or [(x.get('physical_device_id'),x.get('source_group_sha256'))for x in rcbook.get('devices',[])]!=
                    [(g.physical_device_id,digest(g.model_dump(mode='json')))for g in rcgroups]):
                raise ValueError('Recirkulační protokol nemá vlastní skutečnou roli, zařízení a zdrojový profil.')
            for group, device in zip(rcgroups,rcbook['devices']):
                upstream_source=group.recirculation.upstream_frost_return
                upstream=device.get('upstream_frost_return')
                if (upstream_source is None)!=(upstream is None):
                    raise ValueError('Protokol musí odpovídat skutečné odbočce před výměníkem.')
                if upstream is not None:
                    total,extract,heat=(upstream.get(k) for k in ('annual_supply_through_core_m3',
                        'annual_extract_through_core_m3','annual_actual_core_sensible_heat_kwh'))
                    unmet=upstream.get('hours_with_unmet_frost_limit')
                    fresh=device['annual_actual_fresh_air_m3']
                    curve=upstream_source.dry_core_curve
                    if (upstream.get('topology')!=upstream_source.topology
                        or upstream.get('effectiveness_source')!=(curve.method if curve is not None else None)
                        or any(type(v) not in (int,float) or not math.isfinite(v) for v in (total,extract,heat))
                        or not 0<=extract<=total
                        or not math.isclose(extract,fresh,rel_tol=1e-12,abs_tol=1e-9)
                        or not math.isclose(total,fresh+device['annual_actual_recirculated_air_m3'],rel_tol=1e-12,abs_tol=1e-9)
                        or type(unmet) is not int or not 0<=unmet<=8760):
                        raise ValueError('V protokolu nesouhlasí roční bilance skutečné odbočky před výměníkem.')
                    loop_source=upstream_source.liquid_loop_88b_actual_core_basis is not None
                    speed=upstream.get('rotor_speed')
                    if (upstream_source.rotary_upstream_D2_basis is None)!=(speed is None):
                        raise ValueError('Protokol neodpovídá zdroji regulace otáček před výměníkem.')
                    if speed is not None:
                        hours=speed.get('evaluated_hours');maximum_hours=speed.get('hours_at_maximum')
                        rpm=speed.get('maximum_attained_rpm')
                        if (speed.get('method')!='D2_prefrost_air_and_actual_mixed_core'
                            or type(hours) is not int or type(maximum_hours) is not int
                            or not 0<=maximum_hours<=hours<=8760 or type(rpm) not in (int,float)
                            or not 0<=rpm<=upstream_source.core_product.maximum_rotor_speed_rpm):
                            raise ValueError('Protokol nemá platný roční rozsah skutečných otáček.')
                    loop=upstream.get('liquid_loop')
                    if loop_source!=(loop is not None):
                        raise ValueError('Kapalinový okruh v protokolu neodpovídá použitému výměníku.')
                    if loop is not None:
                        pump=loop.get('pump_auxiliary_electricity_kwh')
                        if (loop.get('method')!=upstream_source.core_product.method
                            or type(pump) not in (int,float) or not math.isfinite(pump) or pump<0.):
                            raise ValueError('Kapalinový okruh nemá platný účet elektřiny čerpadla.')
                    wet_source=None if loop_source else upstream_source.moisture_recovery or upstream_source.core_product
                    wet=upstream.get('moisture_recovery')
                    if (wet_source is None)!=(wet is None):
                        raise ValueError('Přenos vlhkosti před výměníkem nemá odpovídající zdroj.')
                    if wet is not None:
                        transfer=wet.get('signed_water_transfer_kg')
                        auxiliary=wet.get('auxiliary_electricity_kwh')
                        if (wet.get('method')!=wet_source.method
                            or type(transfer) not in (int,float) or not math.isfinite(transfer)
                            or type(auxiliary) not in (int,float) or not math.isfinite(auxiliary) or auxiliary<0.
                            or (upstream_source.moisture_recovery is not None and
                                auxiliary!=math.fsum(upstream_source.moisture_recovery.auxiliary_electricity_kwh))
                            or (upstream_source.core_product is not None and
                                auxiliary>8760.*getattr(upstream_source.core_product,'maximum_rotor_motor_input_kw',0.))):
                            raise ValueError('Roční účet vlhkostního ZZT neodpovídá doloženému zařízení.')
                source=group.recirculation.frost_protection
                frost=device.get('frost_protection')
                if (source is None)!=(frost is None):
                    raise ValueError('Protimrazová ochrana v protokolu neodpovídá zařízení recirkulace.')
                if frost is not None:
                    values=[frost.get(k) for k in ('annual_core_air_m3','recovered_sensible77_kwh',
                        'recirculated_sensible79_kwh','actual_electricity90_kwh')]
                    if (frost.get('method')!=source.method or
                        any(type(v) not in (int,float) or not math.isfinite(v) for v in values) or
                        min(values[0],values[-1])<0 or
                        not math.isclose(values[0],device['annual_actual_fresh_air_m3'],rel_tol=1e-12,abs_tol=1e-9) or
                        (source.preheater is None and values[-1]!=0.)):
                        raise ValueError('Protimrazový účet recirkulace nemá vlastní čerstvý průtok a energii.')
            row['recirculation']=deepcopy(rcbook)
        for key, installed in [('nominal_heating_output_kw', any(z.heating_coil for z in design.zones)),
                               ('nominal_cooling_output_kw', any(z.cooling_coil for z in design.zones)),
                               ('nominal_humidifier_input_kw', any(z.humidifier for z in design.zones))]:
            row[key] = getattr(nameplate, key) if nameplate else None
            if installed and row[key] is None:
                fields.append(key)
        for zone in design.zones:
            annual = deepcopy(book['zones'][zone.zone_id]['annual'])
            row['zones'].append(dict(zone_id=zone.zone_id, annual=annual,
                source_basis=_basis(zone.source_basis), sensible_operating_effectiveness=zone.sensible_recovery_efficiency,
                moisture_operating_effectiveness=zone.moisture_recovery_efficiency,
                recovery_source_basis=_basis(zone.recovery_basis),
                heating_coil=zone.heating_coil is not None, cooling_coil=zone.cooling_coil is not None,
                heating_coil_position=zone.heating_coil_position,
                coil_useful_heat_by_service_kwh=deepcopy(annual.get('coil_useful_heat_by_service_kwh')),
                coil_cooling_by_service_kwh=deepcopy(annual.get('coil_cooling_by_service_kwh'))))
            # Condensation on a cooling coil also occurs without a humidity
            # setpoint. Only source-declared RH control makes this a separate
            # installed dehumidification service in protocol G.
            controlled_dehumidification = (zone.cooling_coil is not None and
                any(limit < 100. for limit in zone.maximum_zone_rh_percent))
            if zone.humidifier is not None or controlled_dehumidification:
                humidity = dict(system_id=design.system_id, zone_id=zone.zone_id, role='actual',
                    humidification_installed=zone.humidifier is not None,
                    dehumidification_installed=controlled_dehumidification,
                    humidifier=zone.humidifier.model_dump(mode='json') if zone.humidifier else None,
                    steam_generation=zone.steam_generation.model_dump(mode='json') if zone.steam_generation else None,
                    annual=annual, generation_factor=None,
                    generation_method='source_bound_hourly_humidity_coil_and_steam_ports',
                    nominal_input_kw=row['nominal_humidifier_input_kw'],
                    source_profile_sha256=book['source_profile_sha256'])
                require(humidity, 'humidity.' + zone.zone_id,
                    ['nominal_input_kw'] if zone.humidifier and humidity['nominal_input_kw'] is None else [])
                table['humidity'].append(humidity)
        require(row, 'active_AHU.' + design.system_id, fields)
        table['active_AHU'].append(row)
        # Retain the closed fan/flow rows; mark their source and exclude an
        # inherited passive/legacy recovery scalar from active presentation.
        for vent in table.get('ventilation', []):
            if vent.get('zone_id') in {z.zone_id for z in design.zones}:
                vent.update(active_system_id=design.system_id,
                    heat_recovery_active_choice='source_bound_active_AHU',
                    declared_heat_recovery_efficiency=None,
                    active_AHU_source_profile_sha256=book['source_profile_sha256'])
        summaries['ventilation'].update(present=True, kind='active_AHU',
            generation_method=design.method, active_system_id=design.system_id)
        for use in ('heating', 'cooling', 'humidity'):
            summaries[use]['active_AHU_useful_ports_by_zone'] = {
                z['zone_id']: dict(
                    coil_useful_heat_kwh=_number(z['annual'].get('coil_useful_heat_by_service_kwh', {}).get(use, 0.), 'AHU.' + use + '.heat'),
                    coil_useful_cooling_kwh=_number(z['annual'].get('coil_cooling_by_service_kwh', {}).get(use, 0.), 'AHU.' + use + '.cooling'),
                    steam_electricity_kwh=_number(z['annual'].get('steam_electricity_kwh', 0.), 'AHU.steam') if use == 'humidity' else 0.,
                    humidifier_pump_electricity_kwh=_number(z['annual'].get('humidifier_pump_electricity_kwh', 0.), 'AHU.humidifier_pump') if use == 'humidity' else 0.)
                for z in row['zones']}
        if any(z.cooling_coil for z in design.zones):
            summaries['cooling'].update(present=True, active_AHU_cooling_installed=True)
        if table['humidity']:
            summaries['humidity'].update(present=True, kind='source_bound_active_humidity',
                generation_method='source_bound_hourly_humidity_coil_and_steam_ports')
            table['humidity_declared_method_available'] = True

    rows = [r for group in ('services', 'equipment_sources', 'ventilation', 'lighting',
                            'cogeneration', 'active_AHU', 'humidity') for r in table.get(group, [])]
    table['complete_row_data'] = not missing and not any(r.get('missing_fields') for r in rows)
    table['complete_metadata_scope'] = table['complete_row_data']
    table['active_reporting'] = dict(version=VERSION, role='actual', missing_fields=missing,
        source_design_sha256=ports['design_sha256'], actual_reference_equipment_isolated=True,
        nameplate_is_not_peak_or_test_point=True, reporting_only=True,
        calculation_methods_accepted=False, can_issue=False)
    # Presentation completeness never upgrades solver/method/issuance status.
    table['calculation_methods_accepted'] = False
    table['can_issue'] = False
    return table
