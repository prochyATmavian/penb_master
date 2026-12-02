"""Common hydronic generation for the active AHU and future terminals."""

import math

import numpy as np

from . import penb_cooling_generation
from . import penb_fitout_cold_storage
from .penb_future_fitout import SharedCoolingGeneration, cooling_parameters, raw_reference
from .penb_hydronics import allocate

MIXED_STORAGE = 'constant_water_supply_shared_storage_cooling_and_dehumidification'
DIRECT_SHARED = 'constant_water_supply_branch_control_no_storage_or_separate_distribution_auxiliary'


class SharedCooling:
    def __init__(self, zones, assignments, useful, *, role, reference_humidity_units=()):
        self.groups = {}
        self.zone_ids = tuple(zones)
        self.electricity = np.zeros_like(useful)
        self.role = role
        self.reference_humidity_units = frozenset(reference_humidity_units)
        declared_generation = {}
        declared_storage = {}
        source_owners = {}
        storage_owners = {}
        for index, zone_id in enumerate(self.zone_ids):
            rule = assignments.get(zone_id, {}).get('cooling', {})
            if rule.get('source_boundary') != 'shared_hydronic_cooling_plant':
                continue
            future = raw_reference(zones[zone_id], 'cooling')
            _, distribution, emission = cooling_parameters(future['cooling_distribution_boundary'])
            source_id = rule['cooling_source_id']
            temperature = rule['generator_supply_c']
            mixed = rule.get('network_boundary')==MIXED_STORAGE
            group = self.groups.setdefault(source_id, dict(temperature=temperature, terminals={}, hours=[], mixed=mixed))
            if group['mixed']!=mixed:
                raise ValueError(f'{source_id}: společné větve musejí doložit stejné rozdělení chlazení a odvlhčování.')
            design = future['shared_ahu_cooling']
            generation = design.get('actual_generation') if role == 'actual' else None
            storage = design.get('actual_storage') if role == 'actual' else None
            if declared_generation.setdefault(source_id, generation) != generation:
                raise ValueError(f'{source_id}: větve musejí doložit stejné zapojení chladicích zdrojů.')
            if declared_storage.setdefault(source_id, storage) != storage:
                raise ValueError(f'{source_id}: větve musejí doložit stejný společný zásobník a jeho regulaci.')
            if 'generation' not in group:
                group['generation'] = SharedCoolingGeneration.model_validate(generation) if generation else None
                ids = [entry['source_id'] for entry in generation['sources_in_priority_order']] if generation else [source_id]
                if storage is not None:
                    store = penb_fitout_cold_storage.SharedColdWaterStorage.model_validate(storage)
                    if rule.get('storage_dispatch',{}).get('storage_design_sha256') != penb_fitout_cold_storage.digest(store):
                        raise ValueError(f'{source_id}: zásobník ve výpočtu neodpovídá předání z modulu 3.')
                    if storage_owners.setdefault(store.product.id,source_id) != source_id:
                        raise ValueError('Jeden fyzický zásobník nesmí mít dva nezávislé účty chladicí zásoby.')
                    if store.compressor_id is not None:
                        ids = [store.compressor_id]
                    group['storage'] = store
                for physical_id in ids:
                    if source_owners.setdefault(physical_id, source_id) != source_id:
                        raise ValueError(f'{physical_id}: jeden chladicí zdroj nesmí mít dva nezávislé rozpočty dostupného výkonu.')
            nameplate = design.get('nameplate')
            if role == 'actual' and nameplate is not None:
                if group.setdefault('nameplate', nameplate)['nominal_output_kw'] != nameplate['nominal_output_kw']:
                    raise ValueError(f'{source_id}: podklady si odporují ve jmenovitém výkonu společného zdroje.')
            group['terminals'][zone_id] = dict(index=index, useful=useful[index],
                after_emission=useful[index] / emission, extraction=useful[index] / (emission * distribution),
                source_basis=rule['source_basis'], emission_efficiency=emission, distribution_efficiency=distribution)

    def __bool__(self):
        return bool(self.groups)

    def prepare_storage(self, active, ahu_result, case, thermal, services):
        stores = {sid:group for sid,group in self.groups.items() if 'storage' in group}
        if not stores:
            return
        from .penb_active_central_ahu import groups as central_groups
        from .penb_detailed_ahu_models import selected as detailed

        profile = active.ahu[self.role]
        if detailed(profile):
            devices = {device.physical_device_id:device for device in profile.devices}
            ports = {sid:(devices[sid].equipment_owner_room_id, [(devices[sid].source,
                ahu_result['detailed_device_records'][sid])]) for sid in stores}
        else:
            central = {group.physical_device_id:group for group in central_groups(profile)}
            supplies = {row.zone_id:row for row in active.coil_supplies[self.role]}
            ports = {sid:((central[sid].equipment_owner_room_id, [(supplies[zid],ahu_result['zones'][zid]['hourly'])
                for zid in central[sid].room_ids]) if sid in central else
                (sid,[(supplies[sid],ahu_result['zones'][sid]['hourly'])])) for sid in stores}
        for sid, group in stores.items():
            owner, branches = ports[sid]
            needs = np.zeros(self.electricity.shape[1])
            humidity = np.zeros_like(needs)
            for supply, hours in branches:
                needs += np.asarray([math.fsum(row['coil_cooling_by_service_kwh'].values()) for row in hours]) / supply.cooling_distribution_efficiency
                humidity += np.asarray([row['coil_cooling_by_service_kwh']['humidity'] for row in hours]) / supply.cooling_distribution_efficiency
            if not group['mixed'] and np.any(humidity>1e-9):
                raise ValueError('Společný zásobník pro chlazení a odvlhčování vyžaduje vlastní alokaci zásoby mezi služby.')
            needs += sum(row['extraction'] for row in group['terminals'].values())
            audit, electricity, hours = penb_fitout_cold_storage.calculate(group['storage'],
                owner_zone_id=owner, case=case, thermal=thermal, services=services, profile=profile, requests=needs.tolist(),
                generation=group['generation'])
            group.update(storage_audit=audit, storage_electricity=electricity, storage_hours=hours)
            if group['mixed']:
                from . import penb_cold_storage_services

                split = penb_cold_storage_services.allocate(hours,humidity,electricity)
                group['storage_service_split'] = split
                audit['service_allocation'] = dict(method=penb_cold_storage_services.METHOD,
                    source_basis=group['storage'].mixed_service_basis.model_dump(mode='json'),
                    hours=len(split), humidity_header_kwh=float(humidity.sum()),
                    humidity_generation_kwh=math.fsum(row['humidity_generation_kwh'] for row in split),
                    humidity_input_kwh=math.fsum(row['humidity_electricity_kwh'] for row in split))

    def source(self, calculate, supply, *, zid, n, h, total, source_need, **kwargs):
        group = self.groups.get(zid)
        if group is None:
            return calculate(supply, zid=zid, n=n, h=h, total=total, source_need=source_need, **kwargs)
        if supply.cooling_method == 'absent_no_cooling_or_dehumidification':
            raise ValueError(f'{zid}: společný chladicí zdroj není doložený v soustavách VZT.')
        generation = group['generation']
        expected_method = ('CZ-reference-constant-EER' if self.role != 'actual' else
            'shared_hydronic_generation_dispatch' if generation is not None or 'storage' in group else 'EN16798-13-demand-following-air-compressor')
        if supply.cooling_method != expected_method:
            raise ValueError(f'{zid}: výpočet společného chladicího zdroje neodpovídá výpočtové roli.')
        if n != len(group['hours']):
            raise ValueError(f'{zid}: společný chladicí zdroj musí mít právě jeden výpočet v každé hodině.')
        temperature = group['temperature']
        if total:
            coil_fluid_c = h.get('cooling_request_details', {}).get('actual_fluid_inlet_c')
            if coil_fluid_c is None or temperature > coil_fluid_c + 1e-8:
                raise ValueError(f'{zid}: výstup společného zdroje nedokáže zajistit dosaženou teplotu vody registru VZT.')
        terminals = group['terminals']
        terminal_requests = {zone_id: row['extraction'][n] for zone_id, row in terminals.items()}
        extraction = math.fsum([source_need, *terminal_requests.values()])
        useful_cooling = h['coil_cooling_by_service_kwh']['cooling']
        cooling_fraction = h.get('cooling_source_service_fraction', useful_cooling / total if total else 1.)
        coil_sensible = source_need*cooling_fraction
        coil_humidity = source_need-coil_sensible
        sensible_extraction = math.fsum((coil_sensible, *terminal_requests.values()))
        explicit_humidity = None
        if 'storage' in group:
            row = group['storage_hours'][n]
            electricity = group['storage_electricity'][n]
            if not math.isclose(extraction,row['delivered_cooling_kwh'],rel_tol=1e-10,abs_tol=1e-8):
                raise ValueError(f'{zid}: bilanční požadavek na zásobník neodpovídá odběrům v hodině {n + 1}.')
            record = dict(method=group['storage'].method, removed_heat_kwh=row['delivered_cooling_kwh'],
                total_electricity_kwh=electricity, generator_extraction_kwh=row['required_generator_extraction_kwh'],
                stored_cooling_after_kwh=row['stored_cooling_after_kwh'])
            if generation is not None:
                record['source_count'] = len(generation.sources_in_priority_order)
            if group['mixed']:
                split = group['storage_service_split'][n]
                if not math.isclose(coil_humidity,extraction*split['header_humidity_fraction'],abs_tol=1e-8):
                    raise ArithmeticError('Odvlhčení registru nesouhlasí s odběrem ze společného zásobníku.')
                explicit_humidity = split['humidity_electricity_kwh']
        elif generation is None:
            reference_humidity = group['mixed'] or zid in self.reference_humidity_units
            electricity, record = calculate(supply, zid=zid, n=n, h=h, total=total,
                source_need=sensible_extraction if reference_humidity else extraction, generator_outlet_c=temperature, **kwargs)
            if reference_humidity:
                from .penb_fitout_humidity import EFFICIENCY

                explicit_humidity = coil_humidity/EFFICIENCY['dehumidification']
                electricity += explicit_humidity
                record.update(removed_heat_kwh=extraction,total_electricity_kwh=electricity,
                    reference_dehumidification_efficiency=EFFICIENCY['dehumidification'])
        else:
            electricity, record = self._dispatch(calculate, supply, generation,
                zid=zid, n=n, h=h, total=total, extraction=extraction, temperature=temperature, **kwargs)
        basis = extraction if explicit_humidity is None else sensible_extraction
        power = electricity if explicit_humidity is None else electricity-explicit_humidity
        terminal_input = {zone_id: power*(request/basis) if basis else 0.
            for zone_id, request in terminal_requests.items()}
        for zone_id, value in terminal_input.items():
            self.electricity[terminals[zone_id]['index'], n] = value
        coil_request = source_need if explicit_humidity is None else coil_sensible
        coil_input = power*(coil_request/basis) if basis else power
        coil_cooling_input = coil_input*cooling_fraction if explicit_humidity is None else coil_input
        if explicit_humidity is not None:
            record['coil_service_electricity_kwh'] = dict(cooling=coil_input,humidity=explicit_humidity)
            coil_input += explicit_humidity
        if (not math.isclose(record['removed_heat_kwh'], extraction, rel_tol=1e-12, abs_tol=1e-9)
                or not math.isclose(coil_input+math.fsum(terminal_input.values()), electricity, rel_tol=1e-12, abs_tol=1e-10)):
            raise ArithmeticError(f'{zid}: hodinový účet společného chladiče nezachoval chlad nebo elektřinu v hodině {n + 1}.')
        group['hours'].append(record)
        record['shared_cooling_allocation'] = dict(ahu_useful_kwh=total, ahu_extraction_kwh=source_need,
            ahu_cooling_useful_kwh=useful_cooling, ahu_cooling_input_kwh=coil_cooling_input,
            ahu_cooling_extraction_kwh=coil_sensible,
            ahu_input_kwh=coil_input, terminal_extraction_kwh=terminal_requests)
        return coil_input, record

    def hourly_balance(self, source_id, hour):
        group = self.groups[source_id]
        record = group['hours'][hour]
        allocation = record['shared_cooling_allocation']
        return dict(source_count=record.get('source_count', 1),
            source_extraction_kwh=record['removed_heat_kwh'], source_electricity_kwh=record['total_electricity_kwh'],
            coil_extraction_kwh=allocation['ahu_extraction_kwh'],
            coil_electricity_by_use_kwh=dict(cooling=allocation['ahu_cooling_input_kwh'],
                humidity=allocation['ahu_input_kwh']-allocation['ahu_cooling_input_kwh']),
            terminals={zid:dict(source_extraction_kwh=allocation['terminal_extraction_kwh'][zid],
                electricity_kwh=float(self.electricity[terminal['index'], hour]))
                for zid, terminal in group['terminals'].items()})

    @staticmethod
    def _dispatch(calculate, supply, generation, *, zid, n, h, total, extraction, temperature, **kwargs):
        from .penb_active_composition import WARMUP

        ambient = kwargs['physical'].zones[0].hours[WARMUP + n].temperature_c
        capacities = []
        for unit in generation.sources_in_priority_order:
            enabled = unit.enabled[n] if isinstance(unit.enabled, list) else unit.enabled
            available = 0.
            if extraction and enabled:
                outlet, _, _, available = penb_cooling_generation.compressor_conditions(unit.product, ambient, temperature, 1.)
                if outlet > temperature:
                    available = 0.
            capacities.append(available)
        amounts, unmet = allocate(extraction, capacities, 'priority')
        if unmet > 1e-8:
            raise ValueError(f'{zid}: chladicí zdroje nepokryjí odběr v hodině {n + 1}, chybí {unmet:.6g} kWh.')
        records = {}
        for unit, available, amount in zip(generation.sources_in_priority_order, capacities, amounts, strict=True):
            port = supply.model_copy(update=dict(cooling_method='EN16798-13-demand-following-air-compressor',
                cooling_source=unit.product, source_basis=unit.product.source_basis,
                cooling_control_basis=generation.source_basis, external_cooling_controls=unit.external_controls))
            _, record = calculate(port, zid=zid, n=n, h=h, total=total, source_need=amount,
                generator_outlet_c=temperature, compressor_id=unit.source_id, **kwargs)
            record['dispatch_capacity_kwh'] = available
            records[unit.source_id] = record
        electricity = math.fsum(row['total_electricity_kwh'] for row in records.values())
        return electricity, dict(method=generation.method, source_count=len(records), source_records=records,
            removed_heat_kwh=math.fsum(row['removed_heat_kwh'] for row in records.values()),
            total_electricity_kwh=electricity)

    def summary(self):
        result = {}
        for source_id, group in self.groups.items():
            records = group['hours']
            if len(records) != self.electricity.shape[1]:
                raise ValueError(f'{source_id}: chybí hodinová bilance společného chladicího zdroje.')
            terminals = {zid: dict(source_basis=row['source_basis'], useful_need_kwh=float(row['useful'].sum()),
                emission_input_kwh=float(row['after_emission'].sum()), generator_extraction_kwh=float(row['extraction'].sum()),
                electricity_kwh=float(self.electricity[row['index']].sum()),
                emission_efficiency=row['emission_efficiency'], distribution_efficiency=row['distribution_efficiency'])
                for zid, row in group['terminals'].items()}
            allocations = [r['shared_cooling_allocation'] for r in records]
            summary = {key: math.fsum(r[key] for r in allocations) for key in (
                'ahu_useful_kwh', 'ahu_cooling_useful_kwh', 'ahu_extraction_kwh', 'ahu_cooling_extraction_kwh',
                'ahu_input_kwh', 'ahu_cooling_input_kwh')}
            extraction = math.fsum(r['removed_heat_kwh'] for r in records)
            electricity = math.fsum(r['total_electricity_kwh'] for r in records)
            if not math.isclose(electricity, summary['ahu_input_kwh'] + math.fsum(
                    row['electricity_kwh'] for row in terminals.values()), rel_tol=1e-12, abs_tol=1e-10):
                raise ArithmeticError('Alokace nezachovala elektřinu společného chladicího zdroje.')
            if not math.isclose(extraction, summary['ahu_extraction_kwh'] + math.fsum(
                    row['generator_extraction_kwh'] for row in terminals.values()), rel_tol=1e-12, abs_tol=1e-10):
                raise ArithmeticError('Alokace nezachovala teplo odebrané společným chladicím zdrojem.')
            result[source_id] = dict(summary, terminals_by_zone=terminals, hours=len(records),
                source_count=records[0].get('source_count', 1), method=records[0]['method'], generator_supply_c=group['temperature'],
                generator_extraction_kwh=extraction, electricity_kwh=electricity,
                **(dict(nameplate=group['nameplate']) if 'nameplate' in group else {}))
            if 'storage' in group:
                audit = group['storage_audit']
                total_ports = math.fsum(audit['annual_electricity_by_port_kwh'].values())
                if (not math.isclose(total_ports,electricity,rel_tol=1e-10,abs_tol=1e-8)
                        or not math.isclose(audit['totals']['delivered_cooling_kwh'],extraction,rel_tol=1e-10,abs_tol=1e-8)):
                    raise ArithmeticError('Rozdělení elektřiny nebo odběrů nesouhlasí s roční bilancí zásobníku.')
                if group['mixed']:
                    split = audit['service_allocation']
                    split['humidity_coil_useful_kwh'] = summary['ahu_useful_kwh']-summary['ahu_cooling_useful_kwh']
                    if (not math.isclose(summary['ahu_input_kwh']-summary['ahu_cooling_input_kwh'],split['humidity_input_kwh'],abs_tol=1e-8)
                            or not math.isclose(summary['ahu_extraction_kwh']-summary['ahu_cooling_extraction_kwh'],
                                split['humidity_header_kwh'],abs_tol=1e-8)):
                        raise ArithmeticError('Účet vlhkosti registru neodpovídá rozdělení uloženého chladu.')
                result[source_id].update(storage_dispatch=audit, header_delivered_cooling_kwh=extraction,
                    compressor_extraction_kwh=audit['totals']['required_generator_extraction_kwh'])
                if group['generation'] is not None:
                    units, ambient = self._summarize_storage_sources(group,records)
                    parts = [*units.values(),ambient]
                    if (not math.isclose(math.fsum(row['header_delivery_kwh'] for row in parts),extraction,rel_tol=1e-10,abs_tol=1e-8)
                            or not math.isclose(math.fsum(row['total_extraction_kwh'] for row in parts),
                                audit['totals']['required_generator_extraction_kwh'],rel_tol=1e-10,abs_tol=1e-8)
                            or not math.isclose(math.fsum(row['total_electricity_kwh'] for row in parts),electricity,rel_tol=1e-10,abs_tol=1e-8)):
                        raise ArithmeticError('Účty jednotlivých zdrojů nezachovaly chlad a elektřinu společného zásobníku.')
                    if group['mixed'] and not math.isclose(math.fsum(row['total_electricity_kwh']-row['cooling_electricity_kwh'] for row in parts),
                            audit['service_allocation']['humidity_input_kwh'],rel_tol=1e-10,abs_tol=1e-8):
                        raise ArithmeticError('Přiřazení odvlhčování kompresorům nezachovalo elektřinu.')
                    result[source_id].update(generation_sources=units, ambient_storage_delivery=ambient)
            elif group['generation'] is not None:
                result[source_id]['generation_sources'] = self._summarize_sources(group, records)
        return result

    @staticmethod
    def _summarize_storage_sources(group, records):
        units = group['generation'].sources_in_priority_order
        ids = [unit.source_id for unit in units]
        by_source = {sid:dict.fromkeys(('useful_need_kwh','emission_input_kwh','cooling_extraction_kwh',
            'cooling_electricity_kwh','total_extraction_kwh','header_delivery_kwh','cooling_header_delivery_kwh',
            'compressor_electricity_kwh','source_controls_kwh','generation_pump_kwh','distribution_pump_kwh'),0.) for sid in [*ids,None]}
        controls = group['storage_audit']['unit_controls_kwh']
        for n, (record, physical) in enumerate(zip(records,group['storage_hours'],strict=True)):
            header = physical['delivered_cooling_kwh']
            generated = physical['required_generator_extraction_kwh']
            coil = record['shared_cooling_allocation']['ahu_cooling_useful_kwh']
            useful = coil + math.fsum(row['useful'][n] for row in group['terminals'].values())
            emission = coil + math.fsum(row['after_emission'][n] for row in group['terminals'].values())
            split = group['storage_service_split'][n] if group['mixed'] else {}
            wet_header = split.get('header_humidity_fraction',0.)
            wet_charge = split.get('charge_humidity_fraction',0.)
            wet_controls = split.get('common_humidity_fraction',0.)
            for sid, outlet in [*physical['header_by_source_kwh'].items(),(None,physical['header_from_surroundings_kwh'])]:
                row = by_source[sid]
                from_unit = physical['generation_by_source'].get(sid,{})
                direct, charge = from_unit.get('direct_kwh',0.), from_unit.get('charge_kwh',0.)
                extraction = direct+charge
                sensible = direct*(1.-wet_header)+charge*(1.-wet_charge)
                sensible_fraction = sensible/extraction if extraction else 0.
                weight = outlet/header if header else 0.
                row['useful_need_kwh'] += useful*weight
                row['emission_input_kwh'] += emission*weight
                row['header_delivery_kwh'] += outlet
                row['cooling_header_delivery_kwh'] += outlet*(1.-wet_header)
                row['total_extraction_kwh'] += extraction
                row['cooling_extraction_kwh'] += sensible
                compressor = from_unit.get('compressor_electricity_kwh',0.)
                controls_input = controls.get(sid,0.)
                generation_pump = physical['generation_pump_electricity_kwh']*extraction/generated if generated else 0.
                distribution_pump = physical['distribution_pump_electricity_kwh']*weight
                row['compressor_electricity_kwh'] += compressor
                row['source_controls_kwh'] += controls_input
                row['generation_pump_kwh'] += generation_pump
                row['distribution_pump_kwh'] += distribution_pump
                row['cooling_electricity_kwh'] += (compressor+generation_pump)*sensible_fraction+controls_input*(1.-wet_controls)+distribution_pump*(1.-wet_header)
        for row in by_source.values():
            row['total_electricity_kwh'] = math.fsum(row[key] for key in ('compressor_electricity_kwh',
                'source_controls_kwh','generation_pump_kwh','distribution_pump_kwh'))
        for unit in units:
            by_source[unit.source_id]['nameplate'] = unit.nameplate.model_dump(mode='json') if unit.nameplate else None
        ambient = by_source.pop(None)
        return by_source, ambient

    @staticmethod
    def _summarize_sources(group, records):
        units = group['generation'].sources_in_priority_order
        by_source = {unit.source_id: dict.fromkeys(('useful_need_kwh', 'emission_input_kwh',
            'cooling_extraction_kwh', 'cooling_electricity_kwh', 'total_extraction_kwh', 'total_electricity_kwh'), 0.)
            for unit in units}
        for n, record in enumerate(records):
            a = record['shared_cooling_allocation']
            extraction = record['removed_heat_kwh']
            cooling_extraction = a['ahu_cooling_extraction_kwh'] + math.fsum(a['terminal_extraction_kwh'].values())
            useful = a['ahu_cooling_useful_kwh'] + math.fsum(r['useful'][n] for r in group['terminals'].values())
            after_emission = a['ahu_cooling_useful_kwh'] + math.fsum(r['after_emission'][n] for r in group['terminals'].values())
            for source_id, source in record['source_records'].items():
                row = by_source[source_id]
                part, current = source['removed_heat_kwh'], source['total_electricity_kwh']
                weight = part / extraction if extraction else 0.
                row['useful_need_kwh'] += useful * weight
                row['emission_input_kwh'] += after_emission * weight
                row['cooling_extraction_kwh'] += cooling_extraction * weight
                row['cooling_electricity_kwh'] += current * (cooling_extraction / extraction if extraction else 1.)
                row['total_extraction_kwh'] += part
                row['total_electricity_kwh'] += current
        for unit in units:
            by_source[unit.source_id]['nameplate'] = unit.nameplate.model_dump(mode='json') if unit.nameplate else None
        return by_source


def report_rows(plants, total_useful):
    """Cooling rows only. Dehumidification keeps its own carrier allocation."""
    rows = []
    for source_id, plant in plants.items():
        if 'generation_sources' in plant:
            for physical_id, source in plant['generation_sources'].items():
                useful, emission, extraction, electricity = (source[key] for key in (
                    'useful_need_kwh', 'emission_input_kwh', 'cooling_extraction_kwh', 'cooling_electricity_kwh'))
                rows.append(_report_row(physical_id, source['nameplate'], useful, emission, extraction, electricity, total_useful))
            if (ambient := plant.get('ambient_storage_delivery')) and ambient.get('cooling_header_delivery_kwh',ambient['header_delivery_kwh']) > 1e-8:
                row = _report_row(source_id+':ambient',None,ambient['useful_need_kwh'],ambient['emission_input_kwh'],
                    ambient.get('cooling_header_delivery_kwh',ambient['header_delivery_kwh']),ambient['cooling_electricity_kwh'],total_useful)
                row.update(kind='ambient_storage_transfer',generation_factor=None,
                    generator_input_scope='Pouze podíl distribučního čerpadla na pasivním přestupu zásobníku.')
                rows.append(row)
            continue
        terminals = tuple(plant['terminals_by_zone'].values())
        coil = plant['ahu_cooling_useful_kwh']
        useful = math.fsum([coil, *(row['useful_need_kwh'] for row in terminals)])
        emission_input = math.fsum([coil, *(row['emission_input_kwh'] for row in terminals)])
        extraction = math.fsum([plant['ahu_cooling_extraction_kwh'], *(row['generator_extraction_kwh'] for row in terminals)])
        electricity = math.fsum([plant['ahu_cooling_input_kwh'], *(row['electricity_kwh'] for row in terminals)])
        storage = plant.get('storage_dispatch')
        if storage:
            extraction = storage['totals']['required_generator_extraction_kwh']-storage.get('service_allocation',{}).get('humidity_generation_kwh',0.)
            source_id = storage['compressor_id']
        row = _report_row(source_id, plant.get('nameplate'), useful, emission_input, extraction, electricity, total_useful)
        if storage:
            row['generator_input_scope'] = 'Elektřina kompresoru, čerpadel a regulace vodního zásobníku přiřazená citelnému chlazení.'
        rows.append(row)
    return rows


def _report_row(source_id, nameplate, useful, emission_input, extraction, electricity, total_useful):
    return dict(service='cooling', id=source_id, carrier='electricity', kind='shared_hydronic_cooling_plant',
            nominal_output_kw=(nameplate or {}).get('nominal_output_kw'),
            generator_input_kwh=electricity, generation_factor=extraction/electricity if electricity else None,
            distribution_storage_efficiency=emission_input/extraction if extraction else None,
            emission_efficiency=useful/emission_input if emission_input else None,
            useful_need_kwh=useful, coverage_percent=100*useful/total_useful if total_useful else 0.,
            generator_input_scope='Podíl společného zdroje připsaný chlazení registru a koncových zařízení.')
