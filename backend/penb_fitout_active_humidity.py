"""Source-bound ordering of local and central treatment in one room-water balance."""

from dataclasses import dataclass, replace
import math

import numpy as np

from . import penb_profiles
from .penb_fitout_humidity import EFFICIENCY, active_zones, profile_operands, selected as fitout_zones
from .penb_future_fitout import LAW, active_terminal_assignments, detailed_terminal_connections, raw_reference
from .penb_humidity_path import ISO_EVAPORATION_J_KG, MaterialAbsorption, humidity_ratio, zone_need


@dataclass(frozen=True)
class Hour:
    low: float | None
    high: float | None
    material: MaterialAbsorption
    first_limits: tuple[float, float] | None = None
    first_decision: tuple[float, float, float] | None = None
    priority_before_ahu: bool = True

    @property
    def acts_before_supply(self):
        return self.first_limits is not None and self.priority_before_ahu

    def water(self, rhs, denominator, temperature, pressure=101325.):
        if self.first_decision is not None:
            return self.first_decision[0]
        if self.low is not None:
            added = denominator * humidity_ratio(temperature, self.low, pressure) - rhs
            if added > 0.:
                return min(added, self.first_limits[0]) if self.first_limits is not None else added
        if self.high is not None:
            removed = rhs - denominator * humidity_ratio(temperature, self.high, pressure)
            if removed > 0.:
                return -min(removed, self.first_limits[1]) if self.first_limits is not None else -removed
        return 0.

    def before_supply(self, rhs, denominator, temperature, pressure=101325.):
        if rhs < 0.:
            raise ValueError('Výchozí bilance před místní úpravou má záporný obsah vody.')
        water = self.water(rhs, denominator, temperature, pressure)
        return replace(self, first_decision=(water, rhs / denominator, (rhs + water) / denominator))

    def receipt(self, water, before, after):
        if self.first_decision is not None:
            _, before, after = self.first_decision
        row = dict(added_water_kg=max(water,0.), removed_water_kg=max(-water,0.),
            before_local_humidity_ratio_kg_kg=before, after_local_humidity_ratio_kg_kg=after,
            minimum_relative_humidity_percent=self.low, maximum_relative_humidity_percent=self.high)
        if self.acts_before_supply:
            row.update(control_priority='room_then_active_ahu', baseline='attained_supply_with_sensible_control_only')
        elif self.first_limits is not None:
            row['control_priority'] = 'active_ahu_then_room'
        return row


def supply_limits(boundary, flow_m3_h, *, control=None, baseline_x=None, outdoor_x=None):
    """Invert the attained ISO 52016 water balance for the remaining AHU load."""
    need = zone_need(boundary)
    rho = need['density_kg_m3']
    outdoor_x = need['outdoor_humidity_ratio_kg_kg'] if outdoor_x is None else outdoor_x
    incoming = boundary.infiltration_and_other_outdoor_flow_m3_h
    mechanical_mass = rho * flow_m3_h
    denominator = rho * (boundary.air_volume_m3 + flow_m3_h + incoming +
        math.fsum(stream.flow_m3_h for stream in boundary.adjacent_air))
    other = rho * (boundary.air_volume_m3 * boundary.previous_humidity_ratio_kg_kg + incoming * outdoor_x +
        math.fsum(stream.flow_m3_h * stream.previous_hour_humidity_ratio_kg_kg for stream in boundary.adjacent_air))
    other += boundary.internal_water_kg_h - boundary.material_absorption.water_kg_h
    if control is not None and control.acts_before_supply:
        control = control.before_supply(other + mechanical_mass * baseline_x, denominator,
            boundary.air_temperature_c, boundary.outdoor.atmospheric_pressure_pa)
        other += control.first_decision[0]
    low = (denominator * need['minimum_zone_humidity_ratio_kg_kg'] - other) / mechanical_mass
    high = (denominator * need['maximum_zone_humidity_ratio_kg_kg'] - other) / mechanical_mass
    return (max(0., low), min(.5, high)), control


def routes(service_zones, ahu, case):
    """Decide which solver owns each room before either water book is run."""
    zones = {zid: row['humidity_design'] for zid, use in service_zones.items()
             if (row := raw_reference(use,'humidity')) is not None}
    shared = {zid for zid, design in zones.items()
              if design.get('active_ahu_priority_basis') or design.get('room_first_priority')}
    independent = zones.keys() - shared
    if not independent or ahu is None:
        return set(shared), independent
    from .penb_active_moisture_network import connected_rooms, graph

    detailed = detailed_terminal_connections(ahu)
    network = getattr(ahu, 'moisture_network', None)
    if detailed is not None:
        served = {zid for zid, connections in detailed.items() if any(supply for _, _, supply in connections)}
        available = {z.zone_id for z in ahu.zones} - served
    else:
        served = {z.zone_id for z in ahu.zones}
        available = {z.zone_id for z in network.passive_zones} if network is not None else set()
    graph_rooms = {zid for zid in independent & available
        if not zones[zid].get('ventilation_moisture')}
    if served & independent or (connected_rooms(served | graph_rooms, graph(case)[3]) & independent) - graph_rooms:
        raise ValueError('Vzduchově spojená zóna s místní úpravou potřebuje jedinou doloženou vodní bilanci s VZT.')
    return set(shared) | graph_rooms, independent - graph_rooms


def prepare(configuration, services, ahu, role, *, zone_ids=None):
    selected = (active_zones(configuration) if zone_ids is None else
                {zid: row for zid, row in fitout_zones(configuration).items() if zid in zone_ids})
    if not selected:
        return {}
    if ahu is None:
        raise ValueError(f'{role}: zbytková úprava vlhkosti vyžaduje vlastní návrh aktivní VZT.')
    assignments = active_terminal_assignments(services['zones'], ahu, role)
    network = getattr(ahu, 'moisture_network', None)
    by_zone = {p.zone_id:p for p in (*ahu.zones, *(network.passive_zones if network is not None else []))}
    result = {}
    for zid, record in selected.items():
        use = configuration.zones[zid]
        spec = record.humidity_design
        if not spec.shares_active_ahu and spec.adjacent_passive_zones:
            raise ValueError(f'{zid}: sousední zóny doložte v jediném společném návrhu vodní sítě VZT.')
        rule = assignments.get(zid,{}).get('humidity',{})
        first = spec.room_first_priority
        priority_basis = first.source_basis if first is not None else spec.active_ahu_priority_basis
        schedule = first.local_priority_schedule if first is not None else None
        priority = ('hourly_source_declared_order' if schedule is not None else
                    'room_then_active_ahu' if first is not None else 'active_ahu_then_room')
        if priority_basis is not None and (rule.get('control_priority') != priority
                or rule.get('source_basis') != priority_basis.model_dump(mode='json') or (
                first is not None and rule.get('local_capacity') != first.model_dump(mode='json'))):
            raise ValueError(f'{zid}: předání úpravy vlhkosti neodpovídá doloženému pořadí zařízení.')
        if services['zones'][zid]['future_fitout']['services']['humidity'] != record.model_dump(mode='json'):
            raise ValueError(f'{zid}: předané místní zařízení neodpovídá původnímu zadání.')
        profile = penb_profiles.expand(use.profile_id)
        low, high, generated = profile_operands(zid,use,profile,conditioned=True,with_active_graph=True)
        physical = by_zone[zid]
        if physical.initial_humidity_ratio_kg_kg != spec.initial_humidity_ratio_kg_kg:
            raise ValueError(f'{zid}: VZT a místní zařízení vyžadují jeden počáteční obsah vody.')
        area = services['zones'][zid]['area_m2']
        if any(not math.isclose(actual, normative*area/1000, rel_tol=1e-10, abs_tol=1e-12)
                for actual,normative in zip(physical.internal_water_kg_h,generated,strict=True)):
            raise ValueError(f'{zid}: VZT a místní zařízení vyžadují tutéž hodinovou produkci vody podle profilu.')
        if any((l is not None and l > central_high) or (h is not None and h < central_low)
                for l,h,central_low,central_high in zip(low,high,physical.minimum_zone_rh_percent,
                    physical.maximum_zone_rh_percent,strict=True)):
            raise ValueError(f'{zid}: mez místního zařízení je v rozporu s regulací aktivní VZT.')
        material = spec.material_absorption_kg_h
        def capacity(direction, k):
            value = first.available_water_kg_h.get(direction, 0.)
            return value[k] if isinstance(value, list) else value

        result[zid] = [Hour(l,h,MaterialAbsorption(method=spec.material_exchange,water_kg_h=material[k] if material else 0.,
                source_basis=spec.source_basis if material is not None else None),
                (capacity('humidification', k), capacity('dehumidification', k)) if first is not None else None,
                priority_before_ahu=schedule[k] if schedule is not None else True)
            for k,(l,h) in enumerate(zip(low,high,strict=True))]
    return result


def room_water_rows(ahu_result, zid):
    zone = ahu_result['zones'].get(zid) or ahu_result['passive_moisture_zones'][zid]
    return zone['hourly']


def book(configuration, ahu_result, role):
    carriers, audit = {}, {}
    zones = fitout_zones(configuration)
    for zid in ahu_result.get('local_humidity_zone_ids', active_zones(configuration)):
        record = zones[zid]
        spec = record.humidity_design
        hours = room_water_rows(ahu_result,zid)
        room = [hour['actual_zone'] for hour in hours]
        local = [hour['local_residual_humidity'] for hour in room]
        directions = {}
        convective, radiant, boundary = (np.zeros(len(hours)) for _ in range(3))
        for direction, key, sign in (('humidification','added_water_kg',1.),('dehumidification','removed_water_kg',-1.)):
            carrier = getattr(spec,direction+'_carrier')
            if carrier is None:
                continue
            carrier = carrier if role == 'actual' else 'electricity'
            water = np.asarray([row[key] for row in local])
            efficiency = EFFICIENCY[direction]
            latent = water * ISO_EVAPORATION_J_KG / 3.6e6
            energy = latent / efficiency
            carriers.setdefault(carrier,np.zeros(len(hours)))
            carriers[carrier] += energy
            directions[direction] = dict(carrier=carrier,efficiency=efficiency,local_water_kg=float(water.sum()),
                useful_need_kwh=float(latent.sum()),delivered_kwh=float(energy.sum()))
            if spec.room_effects is not None:
                effect = spec.room_effects[direction]
                air, surface = water*effect.convective_kwh_per_kg, water*effect.radiant_kwh_per_kg
                convective += air; radiant += surface
                boundary += energy - sign*latent - air - surface
        supersaturated = sum('zone_condensation_model' in hour['unresolved_requirements'] for hour in room)
        audit[zid] = dict(directions=directions,method=spec.method,legal_source=LAW,
            profile_id=configuration.zones[zid].profile_id,source_basis=record.source_basis.model_dump(mode='json'),
            design_source_basis=spec.source_basis.model_dump(mode='json'),
            **(dict(room_first_priority=spec.room_first_priority.model_dump(mode='json'),
                control_priority=('hourly_source_declared_order' if spec.room_first_priority.local_priority_schedule is not None
                                  else 'room_then_active_ahu')) if spec.room_first_priority is not None else
                dict(active_ahu_priority_basis=spec.active_ahu_priority_basis.model_dump(mode='json'))
                if spec.active_ahu_priority_basis is not None else dict(control_priority='local_device_only')),
            active_supply_role=role,hourly_water_ledger_from_active_ahu=True,
            material_exchange_method=spec.material_exchange,
            annual_water_balance=dict(ideal_added_moisture_kg=math.fsum(r['added_water_kg'] for r in local),
                ideal_removed_moisture_kg=math.fsum(r['removed_water_kg'] for r in local)),
            supersaturated_hours_without_condensation_model=supersaturated,
            maximum_moisture_balance_error_kg=max(abs(r['water_balance_residual_kg']) for r in room))
        if spec.room_effects is not None:
            audit[zid]['room_effects'] = dict(convective_w=(1000*convective).tolist(),radiant_w=(1000*radiant).tolist(),
                convective_kwh=float(convective.sum()),radiant_kwh=float(radiant.sum()),
                residual_equipment_boundary_heat_kwh=float(boundary.sum()),
                supersaturated_hours_without_condensation_model=supersaturated,
                source_basis=spec.room_effects_basis.model_dump(mode='json'))
    if independent := ahu_result.get('standalone_local_humidity'):
        if audit.keys() & independent['audit'].keys():
            raise ValueError('Místní zařízení bylo započteno ve dvou vlhkostních bilancích.')
        audit.update(independent['audit'])
        for carrier, values in independent['carriers'].items():
            carriers.setdefault(carrier,np.zeros(len(values)))
            carriers[carrier] += values
    return dict(carriers=carriers,audit=audit)


def sensible_audit(configuration, physical, thermal, book, role):
    from .penb_fitout_humidity_coupling import applied_room_heat, _recipe
    from .penb_signed_room_heat import sources

    effects={zid:row['room_effects'] for zid,row in book['audit'].items() if 'room_effects' in row}
    if not effects:
        return None
    identities, applied = {}, {}
    for zone in physical.zones:
        zid=zone.id
        if zid not in effects:
            continue
        recipe=_recipe(zid,configuration.zones[zid].future_fitout.reference_for('humidity').humidity_design)
        candidates=[port for port in sources(zone.signed_room_system_heat) if port.source_recipe_sha256==recipe]
        if not candidates:
            return None
        port,=candidates
        if port.role!=role:
            raise ValueError(f'{zid}: tok místní úpravy vlhkosti patří jiné výpočtové roli.')
        identities[zid]=(recipe,port.source_result_sha256)
        applied[zid]=np.asarray([port.convective_w,port.radiant_w])
    error=max(float(np.max(np.abs(applied[zid]-[row['convective_w'],row['radiant_w']])))/1000 for zid,row in effects.items())
    return dict(role=role,maximum_hourly_room_heat_difference_kwh=error,
        applied_heat_ports=applied_room_heat(thermal,identities,applied),method='source_bound_active_supply_and_local_residual')
