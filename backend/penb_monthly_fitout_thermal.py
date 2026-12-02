"""Source-bound monthly handoff of future heating and hot water."""
import math

from . import penb_auxiliary, penb_monthly_balance as monthly
from .penb_future_fitout import REFERENCE_STATES, ServiceStatus
from .penb_fitout_heat_water import _heating_distribution_efficiency


def bind(comparison, scopes, source_hashes):
    selected = {}
    for zid, scope in scopes.items():
        for use in ('heating', 'dhw'):
            raw = scope['services'].get(use)
            if raw is not None and raw['status'] in REFERENCE_STATES:
                selected.setdefault(zid, {})[use] = ServiceStatus.model_validate(raw)
    roles = {'actual': comparison.actual, 'classification': comparison.classification.building}
    if comparison.requirement is not None:
        roles['requirement'] = comparison.requirement.building
    for zid, facts in comparison.zones.items():
        operations = facts.future_fitout_thermal_operations
        if operations.keys() - selected.get(zid, {}).keys():
            raise ValueError(f'{zid}: provozní podklad nemá odpovídající budoucí soustavu.')
        for use, selection in selected.get(zid, {}).items():
            op = operations.get(use)
            if op is not None and op.source_basis.sha256 not in source_hashes:
                raise ValueError(f'{zid}/{use}: měsíční provozní podklad není mezi přezkoumanými zdroji.')
            design = getattr(selection, use+'_design')
            needs_hours = (penb_auxiliary.controlled_power(design.auxiliary, reference=True)[0] > 0.
                           and design.auxiliary.operation == 'when_service_demand')
            if set(op.auxiliary_operating_hours if op else ()) != (set(roles) if needs_hours else set()):
                raise ValueError(f'{zid}/{use}: doložte efektivní provozní hodiny pomocné energie ve všech použitelných rolích.')
            needs_pipe = use == 'dhw' and design.pipe_inside_m and design.pipe_operation == 'draw_hours'
            if bool(needs_pipe) != (op is not None and op.pipe_operating_hours is not None):
                raise ValueError(f'{zid}/{use}: hodiny rozvodu TV musejí odpovídat doloženému režimu odběru.')
            if op is not None and op.unoccupied_pipe_operating_hours and not needs_pipe:
                raise ValueError(f'{zid}/{use}: režimové hodiny patří pouze k odběrovému rozvodu TV.')
            for role, building in roles.items():
                _check_owner(comparison, building, role, zid, use, selection, op, source_hashes)
    boundary = comparison.actual.shared_service_zones
    if boundary is not None and boundary.source_basis.sha256 not in source_hashes:
        raise ValueError('Napojení skutečných soustav na společný zdroj vyžaduje přezkoumaný zdroj.')
    future_water = {zid for zid,services in selected.items() if 'dhw' in services}
    inventory = comparison.reference_efficiencies.dhw_loss_inventory if comparison.reference_efficiencies else None
    if inventory is not None:
        if future_water & inventory.keys():
            raise ValueError('Budoucí zásobník TV má vlastní návrh a nesmí být součástí soupisu skutečných zásobníků.')
        if any((future_water or row.physical_storage_shares) and row.source_basis.sha256 not in source_hashes
               for row in inventory.values()):
            raise ValueError('Společný soupis skutečných a budoucích zásobníků vyžaduje přezkoumané podklady.')
    return selected


def _check_owner(comparison, building, role, zid, use, selection, operation, source_hashes):
    zone = building.zones[zid]
    solar = building.solar_thermal or building.solar_thermal_method1
    connected = role == 'actual' and operation is not None and operation.existing_shared_generator
    if connected != (zid in building.shared_owners()[use]):
        raise ValueError(f'{zid}/{use}: napojení budoucí soustavy na společný zdroj musí odpovídat doloženému rozvodu.')
    if connected:
        sources = _service_sources(building, use)
        if (selection.status != 'distribution_only' or building.shared_service_zones is None or not sources
                or building.shared_supply.source_basis.sha256 not in source_hashes
                or any(source.source_basis.sha256 not in source_hashes for source in sources)
                or not any(source.carrier == getattr(selection, use+'_design').carrier for source in sources)):
            raise ValueError(f'{zid}/{use}: doložte instalovaný společný zdroj a rozsah nedokončeného rozvodu.')
    storage_boundary = operation.existing_solar_dhw_storage if operation is not None else None
    extra_solar_storage = operation.solar_reference_storage if operation is not None else None
    solar_heat = operation.existing_solar_heating if operation is not None else False
    if storage_boundary is not None and use != 'dhw':
        raise ValueError(f'{zid}/{use}: hranice zásobníku solární soustavy patří jen přípravě TV.')
    if solar_heat and use != 'heating':
        raise ValueError(f'{zid}/{use}: solární otopný rozvod patří jen vytápění.')
    if (storage_boundary == 'separate_downstream') != (extra_solar_storage is not None):
        raise ValueError(f'{zid}/{use}: oddělené zásobníky TV vyžadují soupis solárního zásobníku pro referenční výpočet.')
    solar_covers_service = solar is not None and zid in solar.served_zones and getattr(solar, 'serves_'+use, use == 'dhw')
    if bool(role == 'actual' and (storage_boundary or solar_heat)) != solar_covers_service:
        raise ValueError(f'{zid}/{use}: budoucí soustava vyžaduje doloženou hranici se solární přípravou stejné služby.')
    if solar_covers_service:
        plant = solar.method2 if building.solar_thermal is not None else solar.method1
        if (selection.status != 'distribution_only' or plant.source_basis.sha256 not in source_hashes):
            raise ValueError(f'{zid}/{use}: doložte existující solární výrobu, dohřev a nedokončený rozvod.')
        supply = zone.services.heating if use == 'heating' else zone.services.dhw.supply
        if not connected and supply.carrier != getattr(selection,use+'_design').carrier:
            raise ValueError(f'{zid}/{use}: energonositel solární zálohy musí odpovídat doloženému zapojení.')
    if solar_covers_service and use == 'heating' and zid not in solar.future_heating_zone_ids:
        raise ValueError(f'{zid}: budoucí vytápění vyžaduje doložený odběr stávající solární soustavy.')
    if solar_covers_service and use == 'dhw':
        water = selection.dhw_design
        solar_volume = (water.storage_l if storage_boundary == 'part_of_solar_plant' else
                        extra_solar_storage.volume_l if extra_solar_storage is not None else None)
        if solar_volume is not None and (not solar_volume or (building.solar_thermal is not None
                and not math.isclose(solar_volume,plant.system.tank_volume_l,rel_tol=0.,abs_tol=1e-8))):
            raise ValueError(f'{zid}: referenční soupis TV musí převzít doložený objem solárního zásobníku.')
        ambient = plant.system.storage_ambient if building.solar_thermal is not None else None
        location = ambient.location if ambient is not None else getattr(plant,'storage_location',None)
        if location == 'OUTSIDE' and (
                (extra_solar_storage is not None and extra_solar_storage.ambient_zone_id is not None)
                or (storage_boundary == 'part_of_solar_plant' and water.storage_recovery_fraction)):
            raise ValueError(f'{zid}: venkovní solární zásobník nemůže vracet ztráty do budovy.')
    if use == 'heating':
        supply = zone.services.heating
        if (zid in (building.independent_heating_transfer or {}) or zid in (building.heating_pipes_by_owner or {})
                or zid in (building.shared_heating_transfer or {})
                or zid in (building.heating_pumps_by_owner or {})
                or zid in (comparison.reference_heating_auxiliary or {}).get(role, {})):
            raise ValueError(f'{zid}: budoucí vytápění nesmí zdvojit samostatně zadaný rozvod nebo pomocnou energii.')
    else:
        water = zone.services.dhw
        actual = comparison.actual.zones[zid].services.dhw
        design = selection.dhw_design
        if (water is None or actual is None or not any(monthly._monthly_water_draw(zone))
                or not math.isclose(water.temperature_lift_k,design.hot_c-design.cold_c,abs_tol=1e-8)
                or water.drawn_l != actual.drawn_l
                or water.unoccupied_full_month_drawn_l != actual.unoccupied_full_month_drawn_l):
            raise ValueError(f'{zid}: budoucí TV vyžaduje shodný doložený odběr a teplotní spád ve všech rolích.')
        if (any(water.unrecovered_storage_and_distribution_kwh) or water.documented_full_month_loss_modes
                or any(zid in (getattr(building, field) or {}) for field in (
                    'dhw_loss_recovery_by_owner', 'dhw_physical_losses_by_owner', 'dhw_pumps_by_owner'))):
            raise ValueError(f'{zid}: budoucí TV nesmí zdvojit samostatně zadané ztráty nebo čerpadla.')
        supply = water.supply
    if any(supply.auxiliary_electricity_kwh) or (role == 'actual' and supply.source_basis != selection.source_basis):
        raise ValueError(f'{zid}/{use}: účet budoucí soustavy vyžaduje stejný podklad a volný vstup pomocné energie.')


def _service_sources(building, use):
    return [source for source in building.shared_supply.sources if getattr(source, use+'_available_kw') > 0.]


def _auxiliary(design, operation, role, hours):
    item = design.auxiliary
    power = penb_auxiliary.controlled_power(item, reference=True)[0]
    fraction = item.operating_fraction
    if isinstance(fraction, list):
        if len(fraction) != sum(hours):
            raise ValueError('Provozní zlomky budoucí soustavy musejí pokrýt všechny hodiny roku.')
        capacity = []
        offset = 0
        for duration in hours:
            capacity.append(math.fsum(fraction[offset:offset+duration]))
            offset += duration
    else:
        capacity = [h*fraction for h in hours]
    operation_hours = ([0.]*12 if not power else capacity if item.operation == 'continuous'
        else operation.auxiliary_operating_hours[role])
    if any(used > available+1e-8 for used, available in zip(operation_hours, capacity, strict=True)):
        raise ValueError('Efektivní doba budoucího čerpadla přesahuje doložený časový rozpočet.')
    return [h*power/1000 for h in operation_hours], operation_hours


def storage_inventory(comparison, selected):
    water = {zid: services['dhw'] for zid,services in selected.items() if 'dhw' in services}
    inventory = comparison.reference_efficiencies.dhw_loss_inventory if comparison.reference_efficiencies else None
    if not water and not any(row.physical_storage_shares for row in (inventory or {}).values()):
        return None, {}
    building = comparison.actual
    future_stores = {}
    physical_stores = {}
    shared_actual_losses = {}
    litres = 0.
    solar = building.solar_thermal or building.solar_thermal_method1
    solar_owned_storage = set()
    downstream_storage = set()
    solar_group = []

    def add_storage(ident, volume, ambient, share):
        prior_volume, prior_ambient, shares = physical_stores.setdefault(ident,(volume,ambient,[]))
        if prior_volume!=volume or prior_ambient!=ambient:
            raise ValueError(f'{ident}: fyzický zásobník TV vyžaduje shodný objem a umístění u všech odběrů.')
        shares.append(share)

    for zid, selection in water.items():
        d = selection.dhw_design
        shared = d.shared_storage
        operation = comparison.zones[zid].future_fitout_thermal_operations.get('dhw')
        if operation is not None and operation.existing_solar_dhw_storage == 'part_of_solar_plant':
            solar_group.append(shared.id if shared else None)
            if shared is not None:
                solar_owned_storage.add(shared.id)
        if operation is not None and (solar_storage := operation.solar_reference_storage) is not None:
            if solar_storage.ambient_zone_id is not None and solar_storage.ambient_zone_id not in building.zones:
                raise ValueError('Doložené umístění solárního zásobníku TV musí patřit známé zóně.')
            ident = solar_storage.physical_storage_id
            solar_group.append(ident)
            solar_owned_storage.add(ident)
            add_storage(ident,solar_storage.volume_l,solar_storage.ambient_zone_id,solar_storage.standby_loss_share)
        if shared is None:
            litres += d.storage_l
        else:
            if operation is None or operation.existing_solar_dhw_storage != 'part_of_solar_plant':
                downstream_storage.add(shared.id)
            future_stores.setdefault(shared.id, []).append(d)
    if solar_group and len(solar.served_zones) > 1 and (None in solar_group or len(set(solar_group)) != 1):
        raise ValueError('Jeden společný solární zásobník TV vyžaduje jedno fyzické ID a podíly odběrů.')
    if solar_owned_storage & downstream_storage:
        raise ValueError('Samostatný zásobník TV nesmí sdílet fyzické ID se solárním zásobníkem.')
    for ident, group in future_stores.items():
        first = group[0]
        anchor = first.shared_storage
        if (anchor.ambient_zone_id not in building.zones
                or any((d.storage_l,d.hot_c,d.cold_c,d.carrier,d.storage_recovery_fraction,d.shared_storage.ambient_zone_id,
                        d.shared_storage.source_basis) != (first.storage_l,first.hot_c,first.cold_c,first.carrier,first.storage_recovery_fraction,
                        anchor.ambient_zone_id,anchor.source_basis) for d in group)):
            raise ValueError('Společný budoucí zásobník TV vyžaduje shodný návrh a zónu umístění.')
        for design in group:
            add_storage(ident,design.storage_l,anchor.ambient_zone_id,design.shared_storage.standing_loss_share)
    ordinary = {zid for zid,zone in building.zones.items() if zone.services.dhw is not None}-water.keys()
    if ordinary:
        if inventory is None:
            if litres or physical_stores:
                raise ValueError('Celkový objem pro ztráty budoucí TV vyžaduje doložený společný soupis budoucích a skutečných zásobníků.')
            return None, {}
        if inventory.keys() != ordinary:
            raise ValueError('Soupis objemů musí pokrýt právě skutečné zásobníky mimo budoucí soustavy.')
        for zid,row in inventory.items():
            if row.physical_storage_shares:
                for item in row.physical_storage_shares:
                    ident = item.physical_storage_id
                    add_storage(ident,item.total_storage_l,item.ambient_zone_id,item.standby_loss_share)
                    if ident in solar_owned_storage:
                        if zid not in solar.served_zones or any(item.actual_monthly_standby_loss_kwh or ()):
                            raise ValueError(f'{ident}: skutečná ztráta solárního zásobníku patří výhradně solární metodě.')
                    elif ident in future_stores:
                        future = future_stores[ident][0]
                        actual_water = building.zones[zid].services.dhw
                        losses = item.actual_monthly_standby_loss_kwh
                        if (losses is None or shared_actual_losses.setdefault(ident,losses)!=losses
                                or not math.isclose(actual_water.temperature_lift_k,future.hot_c-future.cold_c,abs_tol=1e-8)):
                            raise ValueError(f'{ident}: společný skutečný zásobník vyžaduje stejnou teplotní hranici a doložené měsíční ztráty celého zásobníku.')
            else:
                litres += row.storage_volume_l
    for ident, (volume,_,shares) in physical_stores.items():
        if (ident in future_stores and len(shares)<2) or not math.isclose(math.fsum(shares),1.,rel_tol=0.,abs_tol=1e-9):
            raise ValueError(f'{ident}: doložené podíly ztrát společného zásobníku TV musejí dát dohromady celý zásobník.')
        litres += volume
    return litres, shared_actual_losses


def _water_losses(zid, zone, design, operation, storage_rate, mode_deltas, actual_storage_loss=None,
                  *, solar_owns_storage=False, solar_reference_storage=None):
    hours = [m.hours for m in zone.climate]
    water = zone.services.dhw
    occupied = list(operation.pipe_operating_hours) if operation and operation.pipe_operating_hours is not None else hours[:]
    vacant_hours = operation.unoccupied_pipe_operating_hours if operation else {}
    vacancy = {mode.month: mode.fraction for mode in zone.unoccupied_months}
    if vacant_hours.keys() - vacancy.keys():
        raise ValueError(f'{zid}: provoz rozvodu TV odkazuje na nedoloženou neobsazenost.')
    if design.pipe_inside_m and design.pipe_operation == 'draw_hours':
        if any(h > n or (h > 0.) != (draw > 0.) for h,n,draw in zip(occupied,hours,water.drawn_l,strict=True)):
            raise ValueError(f'{zid}: provozní hodiny rozvodu TV neodpovídají odběru nebo měsíci.')
        for month in vacancy:
            draw = water.unoccupied_full_month_drawn_l.get(month,water.drawn_l[month-1])
            off = vacant_hours.get(month,occupied[month-1])
            if off > hours[month-1] or (off > 0.) != (draw > 0.):
                raise ValueError(f'{zid}: provoz rozvodu TV při neobsazenosti neodpovídá odběru.')
    runtime = occupied[:]
    share = design.shared_storage.standing_loss_share if design.shared_storage else 1.
    if solar_owns_storage:
        tank, storage_origin = [0.]*12, 'included_in_solar_generation'
    elif actual_storage_loss is not None:
        tank, storage_origin = [loss*share for loss in actual_storage_loss], 'declared_existing_storage'
    else:
        tank, storage_origin = [design.storage_l*storage_rate*share*h/24000 for h in hours], 'annex_1_table_1'
    extra = ([solar_reference_storage.volume_l*storage_rate*solar_reference_storage.standby_loss_share*h/24000
              for h in hours] if solar_reference_storage is not None else [0.]*12)
    pipe_per_hour = design.pipe_inside_m*150./24000
    modes = {}
    for month, fraction in vacancy.items():
        i = month-1
        off = vacant_hours.get(month,occupied[i])
        runtime[i] = (1.-fraction)*occupied[i]+fraction*off
        if off != occupied[i]:
            factor = pipe_per_hour*design.indoor_pipe_recovery_fraction
            if factor:
                mode_deltas.setdefault(zid,{}).setdefault(month,{})[zid] = (
                    factor*(occupied[i]-runtime[i]),factor*(off-runtime[i]))
            modes[month] = {label: dict(storage_kwh=tank[i]+extra[i], inside_distribution_kwh=pipe_per_hour*h,
                gross_loss_kwh=tank[i]+extra[i]+pipe_per_hour*h,electric_trace_kwh=0.)
                for label,h in (('occupied',occupied[i]),('unoccupied',off))}
    pipes = [h*pipe_per_hour for h in runtime]
    gross = [s+p+x for s,p,x in zip(tank,pipes,extra,strict=True)]
    storage_zone = design.shared_storage.ambient_zone_id if design.shared_storage else zid
    extra_zone = solar_reference_storage.ambient_zone_id if solar_reference_storage is not None else None
    extra_recovery = solar_reference_storage.recovery_fraction if solar_reference_storage is not None else 0.
    recovery = {}
    for recipient in sorted({zid,storage_zone,extra_zone}-{None}):
        gains = [s*design.storage_recovery_fraction*(recipient==storage_zone)
                 +p*design.indoor_pipe_recovery_fraction*(recipient==zid)
                 +x*extra_recovery*(recipient==extra_zone) for s,p,x in zip(tank,pipes,extra,strict=True)]
        if any(gains):
            recovery[recipient] = [min(1.,gain/loss) if loss else 0. for gain,loss in zip(gains,gross,strict=True)]
    return gross, recovery, modes, dict(storage_kwh=tank,inside_distribution_kwh=pipes,
        inside_distribution_operating_hours=runtime, outside_pipe_length_m=design.pipe_outside_m,
        standing_loss_wh_l_day=storage_rate if storage_origin == 'annex_1_table_1' else None, storage_zone_id=storage_zone,
        storage_loss_origin=storage_origin,
        **(dict(additional_solar_reference_storage_kwh=extra,additional_solar_reference_storage_zone_id=extra_zone)
           if solar_reference_storage is not None else {}),
        **(dict(physical_storage_id=design.shared_storage.id,standby_loss_share=share) if design.shared_storage else {}))


def apply(building, comparison, selected, role, mode_deltas, loss_modes, storage_volume_l, shared_actual_losses):
    building = building.model_copy(deep=True)
    transfer = dict(building.independent_heating_transfer or {})
    shared_transfer = dict(building.shared_heating_transfer or {})
    recovery = dict(building.dhw_loss_recovery_by_owner or {})
    storage_rate = 7. if (storage_volume_l or 0.) <= 400. else 5.
    audit = {}
    for zid, services in selected.items():
        zone = building.zones[zid]
        operations = comparison.zones[zid].future_fitout_thermal_operations
        for use, selection in services.items():
            design = getattr(selection,use+'_design')
            basis = selection.source_basis
            carrier = design.carrier if role == 'actual' else 'gas'
            operation = operations.get(use)
            connected = role == 'actual' and operation is not None and operation.existing_shared_generator
            solar_storage = operation.existing_solar_dhw_storage if role == 'actual' and operation is not None else None
            solar_heat = role == 'actual' and operation is not None and operation.existing_solar_heating
            electricity, runtime = _auxiliary(design,operation,role,[m.hours for m in zone.climate])
            efficiency = .92 if use == 'heating' else .88
            row = dict(source_basis=basis.model_dump(mode='json'), auxiliary_operating_hours=runtime,
                auxiliary_electricity_kwh=electricity, auxiliary_operation=design.auxiliary.operation)
            if connected:
                row.update(existing_shared_generator_ids=[source.id for source in _service_sources(building, use)],
                    connection_source_basis=building.shared_service_zones.source_basis.model_dump(mode='json'))
            elif solar_storage is not None or solar_heat:
                supply = zone.services.heating if use == 'heating' else zone.services.dhw.supply
                updated = supply.model_copy(update={'auxiliary_electricity_kwh': electricity})
                if use == 'heating':
                    zone.services.heating = updated
                else:
                    zone.services.dhw.supply = updated
                row.update(existing_solar_backup=dict(carrier=supply.carrier,efficiency=supply.efficiency))
            else:
                supply = monthly.MonthlySupply(source_basis=basis,carrier=carrier,efficiency=efficiency,
                    input_boundary='delivered_energy_net_calorific_value_for_fuels',auxiliary_electricity_kwh=electricity)
                if use == 'heating':
                    zone.services.heating = supply
                else:
                    zone.services.dhw.supply = supply
                row.update(carrier=carrier,generation_efficiency=efficiency)
            if use == 'heating':
                fraction = design.indoor_distribution_recovery_fraction
                heating_transfer = monthly.IndependentHeatingTransfer(source_basis=basis,
                    distribution_efficiency=_heating_distribution_efficiency(design),emission_efficiency=.88,
                    loss_boundary='distribution_loss_recovery_in_served_zone' if fraction else 'distribution_and_emission_losses_unrecovered',
                    indoor_distribution_recovery_fraction=fraction)
                (shared_transfer if connected else transfer)[zid] = heating_transfer
                row['transfer'] = heating_transfer.model_dump(mode='json')
                if solar_heat:
                    row['existing_solar_heating'] = True
            else:
                shared = design.shared_storage
                actual_loss = shared_actual_losses.get(shared.id) if role=='actual' and shared is not None else None
                gross, recipients, modes, operands = _water_losses(
                    zid,zone,design,operation,storage_rate,mode_deltas,actual_loss,
                    solar_owns_storage=solar_storage == 'part_of_solar_plant',
                    solar_reference_storage=operation.solar_reference_storage if role != 'actual' and operation is not None else None)
                if recipients:
                    recovery[zid] = monthly.WaterLossRecovery(source_basis=basis,
                        gross_storage_and_distribution_loss_kwh=gross,recoverable_fraction_by_receiving_zone=recipients)
                else:
                    zone.services.dhw.unrecovered_storage_and_distribution_kwh = gross
                if modes:
                    loss_modes[zid] = modes
                row.update(operands)
                if solar_storage is not None:
                    row['existing_solar_dhw_storage'] = solar_storage
                if storage_volume_l is not None:
                    row['total_reference_storage_volume_l'] = storage_volume_l
            audit.setdefault(zid,{})[use] = row
    building.independent_heating_transfer = transfer or None
    building.shared_heating_transfer = shared_transfer or None
    building.dhw_loss_recovery_by_owner = recovery or None
    return building, audit


def verify_usage(result, audit):
    for zid, services in audit.items():
        for use, row in services.items():
            if row['auxiliary_operation'] != 'when_service_demand':
                continue
            if use == 'heating' and 'existing_shared_generator_ids' in row:
                book = result['shared_supply_audit']['heating_transfer_by_zone'][zid]
            else:
                book = result['zones'][zid]['heating_thermal_operands' if use=='heating' else 'dhw_thermal_operands']
            need = book['generator_output_required_kwh' if use=='heating' else 'generator_need_kwh']
            if any(e > 1e-9 and q <= 1e-9 for e,q in zip(row['auxiliary_electricity_kwh'],need,strict=True)):
                raise ValueError(f'{zid}/{use}: provoz pomocného zařízení bez potřeby neodpovídá zvolenému režimu.')


def verify_existing_storage_loss(result, inventory, shared_actual_losses):
    for zid,row in inventory.items():
        shared = {item.physical_storage_id:item.standby_loss_share for item in row.physical_storage_shares
                  if item.physical_storage_id in shared_actual_losses}
        if not shared:
            continue
        gross = result['zones'][zid]['dhw_thermal_operands']['gross_loss_kwh']
        for month, loss in enumerate(gross):
            assigned = math.fsum(shared_actual_losses[ident][month]*share for ident,share in shared.items())
            if loss+1e-8 < assigned:
                raise ValueError(f'{zid}: skutečné ztráty TV v měsíci {month+1} nepokrývají přidělený díl společného zásobníku.')
