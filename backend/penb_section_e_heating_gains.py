"""Annual useful heating gains and reconciled loss categories for Section E."""

import hashlib
import json
import math
from copy import deepcopy
from itertools import combinations, permutations

from . import epb_building, penb_active_ahu_models, penb_duct_native, penb_gain_attribution, penb_pressure_airflow, penb_signed_room_heat
from .penb_active_variants import CounterfactualConvergenceError
from .penb_internal_gains import LEGACY_CONVECTIVE_FRACTION


METHOD = 'section-e-heating-gains-annual-all-removal-orders-v1'
GROUPS = ('solar','people','lighting_technology')


class UnsupportedGainSplit(ValueError):
    """The source components cannot reproduce the actual sensible heat split."""


def lighting_fractions(configuration):
    fractions = {}
    for zid,use in configuration.zones.items():
        fraction = use.lighting_convective_fraction
        if use.reference_lighting_source() is not None:
            fraction = use.reference_lighting_convective_fraction
            if fraction is None:
                fraction = LEGACY_CONVECTIVE_FRACTION
        fractions[zid] = fraction
    return fractions


def _sha(case):
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def _sources(case, actual, services, light_fractions):
    result = {}
    for zone in case.zones:
        meta = services['zones'][zone.id]
        source = meta['hourly_gain_sources_w']
        people,equipment,lights = (penb_gain_attribution._series(source[key],zone.id+'.'+key)
            for key in ('people','equipment','lighting'))
        recovery = [1000.*q for q in penb_gain_attribution._series(
            actual['applied_recoveries_kwh'][zone.id],zone.id+'.applied_recoveries')]
        if any(value<0. for series in (people,equipment,lights) for value in series):
            raise ValueError(f'{zone.id}: lidé, osvětlení a zařízení potřebují nezáporné tepelné zisky.')
        fraction = zone.internal_convective_fraction
        light = light_fractions.get(zone.id,fraction)
        if not math.isfinite(light) or not 0.<=light<=1.:
            raise ValueError(f'{zone.id}: neplatný konvektivní podíl osvětlení.')
        convective_recovery = []
        for n,hour in enumerate(zone.hours):
            i = (n-744)%8760
            total = math.fsum((people[i],equipment[i],lights[i],recovery[i]))
            recovery_fraction = (fraction if hour.internal_convective_fraction is None else LEGACY_CONVECTIVE_FRACTION)
            convective = math.fsum((fraction*people[i],fraction*equipment[i],light*lights[i],recovery_fraction*recovery[i]))
            applied_fraction = fraction if hour.internal_convective_fraction is None else hour.internal_convective_fraction
            tolerance = penb_gain_attribution._roundoff(max(abs(total),abs(recovery[i]),hour.internal_gains_w),4)
            if abs(hour.internal_gains_w-total)>tolerance:
                raise ValueError(f'{zone.id}: zisky neodpovídají použitým hodinovým vstupům.')
            if abs(hour.internal_gains_w*applied_fraction-convective)>tolerance:
                raise UnsupportedGainSplit(f'{zone.id}: zdroje neprokazují použitý konvektivní a sálavý podíl.')
            convective_recovery.append(recovery_fraction*recovery[i])
        result[zone.id] = (people,equipment,lights,recovery,convective_recovery,light)
    return result


def _variant(case, sources, retained, origin_sha):
    raw = case.model_dump(mode='json')
    for zone,original in zip(raw['zones'],case.zones,strict=True):
        if 'solar' not in retained:
            for surface in zone['surfaces']:
                surface['window_solar_transmittance'] = 0.
        if 'people' in retained and 'lighting_technology' in retained:
            continue
        people,equipment,lighting,recovery,convective_recovery,light_fraction = sources[original.id]
        people_retained = 'people' in retained
        technology_retained = 'lighting_technology' in retained
        convective_sink = [0.]*8760
        radiant_sink = [0.]*8760
        for n,hour in enumerate(zone['hours']):
            i = (n-744)%8760
            person = people[i] if people_retained else 0.
            tech = equipment[i] if technology_retained else 0.
            light = lighting[i] if technology_retained else 0.
            recovered = recovery[i] if technology_retained else 0.
            recovered_convective = convective_recovery[n] if technology_retained else 0.
            if recovered < 0.:
                convective_sink[i],radiant_sink[i] = recovered_convective,recovered-recovered_convective
                recovered = recovered_convective = 0.
            total = math.fsum((person,tech,light,recovered))
            fraction = original.internal_convective_fraction
            convective = math.fsum((fraction*person,fraction*tech,light_fraction*light,recovered_convective))
            hour.update(internal_gains_w=total,internal_convective_fraction=convective/total if total else None)
        if any(convective_sink) or any(radiant_sink):
            if zone['hours'][:744]!=zone['hours'][-744:] or convective_recovery[:744]!=convective_recovery[-744:]:
                raise UnsupportedGainSplit(f'{original.id}: záporný tok vyžaduje doložené opakování prosincových hodin.')
            recipe = hashlib.sha256(f'section-e-heating-recovery:{origin_sha}:{original.id}'.encode()).hexdigest()
            source_result = hashlib.sha256(json.dumps([convective_sink,radiant_sink],separators=(',',':')).encode()).hexdigest()
            penb_signed_room_heat.bind(zone,penb_signed_room_heat.Port(
                method='source-owned-signed-room-system-heat-v1',source_basis=original.source_basis,
                physical_recipient_zone_id=original.id,role='actual',source_recipe_sha256=recipe,
                source_result_sha256=source_result,calendar='hourly_nonleap_local_standard_time_no_DST',
                warmup='repeat_final_744_hours_of_same_year',convective_w=convective_sink,radiant_w=radiant_sink))
    return epb_building.Building.model_validate(raw)


def _interzone_losses(case, replay, masks, room_ports):
    """Loss from a room, at its own interior face and selected heating hours."""
    partitions = {p.id:p for p in case.partitions} if case.partition_coupling != 'uncoupled_iso52016' else {}
    directed = case.directed_airflow
    bridges = case.operative_bridge_links or ()
    coupled = bool(partitions or case.air_links or case.thermal_links or directed
        or any(link.zone_b is not None for link in bridges))
    if not coupled:
        return None
    hourly = replay['hourly']
    contacts = replay.get('partition_hourly') if partitions else [()] * len(hourly)
    if contacts is None or len(contacts)!=len(hourly):
        raise UnsupportedGainSplit('Chybí hodinové výsledky vnitřních líců příček.')
    zones = {z.id:z for z in case.zones}
    # The thermal core distributes radiant power over all indoor faces in
    # proportion to area, including both faces of a same-zone internal mass.
    faces = {zid:math.fsum(s.area_m2 for s in zone.surfaces) for zid,zone in zones.items()}
    for p in [*partitions.values(),*case.internal_masses]:
        faces[p.zone_a] += p.area_m2
        faces[p.zone_b] += p.area_m2
    by_zone = {zid:dict(partitions=0.,junctions=0.,air=0.) for zid in zones}
    split = dict(shared_storage_both_heating_kwh=0.,shared_face_one_heating_kwh=0.,
        local_partition_storage_kwh=0.,local_partition_boundary_kwh=0.)
    for k,(hour,contact_rows) in enumerate(zip(hourly,contacts,strict=True)):
        heating = {zid for zid in zones if masks[zid][k]}
        if not heating:
            continue
        rows = hour['zones']
        ta = {zid:row['air_temperature_c'] for zid,row in rows.items()}
        bridge_net = dict.fromkeys(zones,0.)
        for link in bridges:
            flow = hour['operative_bridge_w'][link.id]/1000
            bridge_net[link.zone_a] += flow
            if link.zone_b is not None:
                bridge_net[link.zone_b] -= flow
                if link.zone_a in heating:
                    by_zone[link.zone_a]['junctions'] += flow
                if link.zone_b in heating:
                    by_zone[link.zone_b]['junctions'] -= flow
        radiant = {zid:(math.fsum(((1-zones[zid].heating_convective_fraction)*rows[zid]['power_w'],
            *(port.radiant_w[k] for port in room_ports[zid])))/1000-.5*bridge_net[zid])
            for zid in heating} if partitions else {}
        seen = set()
        for row in contact_rows:
            if row['id'] not in partitions:
                continue
            p = partitions[row['id']]
            if row['id'] in seen or (row['zone_a'],row['zone_b']) != (p.zone_a,p.zone_b):
                raise UnsupportedGainSplit('Hodinový výkaz líců neodpovídá fyzickým příčkám.')
            seen.add(p.id)
            copies = {c['zone_id']:c for c in row.get('copies',())}
            if case.partition_coupling == 'annex_d_previous_surface' and set(copies)!={p.zone_a,p.zone_b}:
                raise UnsupportedGainSplit(f'{p.id}: chybí lokální tepelná bilance příčky na obou stranách.')
            selected = []
            for side,zid in (('a',p.zone_a),('b',p.zone_b)):
                if zid not in heating:
                    continue
                if case.partition_coupling == 'annex_d_previous_surface':
                    copy = copies[zid]
                    value = (copy['storage_change_w']-copy['incoming_boundary_w'])/1000
                    split['local_partition_storage_kwh'] += copy['storage_change_w']/1000
                    split['local_partition_boundary_kwh'] -= copy['incoming_boundary_w']/1000
                else:
                    value = radiant[zid]*p.area_m2/faces[zid]-row['into_'+side+'_w']/1000
                by_zone[zid]['partitions'] += value
                selected.append(value)
            if case.partition_coupling != 'annex_d_previous_surface':
                if len(selected)==2:
                    storage = row['storage_change_w']/1000
                    if not math.isclose(math.fsum(selected),storage,rel_tol=1e-10,abs_tol=1e-8):
                        raise UnsupportedGainSplit(f'{p.id}: oba vnitřní líce neuzavřely akumulaci společné příčky.')
                    split['shared_storage_both_heating_kwh'] += storage
                elif selected:
                    # One selected face of a shared capacitive element has
                    # no unique decomposition into exchange and storage.
                    split['shared_face_one_heating_kwh'] += selected[0]
        if seen!=partitions.keys():
            raise UnsupportedGainSplit('Hodinový výkaz nepokrývá všechny fyzické příčky.')
        for link in case.thermal_links:
            flow = link.conductance_w_k*(ta[link.zone_a]-ta[link.zone_b])/1000
            if link.zone_a in heating:
                by_zone[link.zone_a]['junctions'] += flow
            if link.zone_b in heating:
                by_zone[link.zone_b]['junctions'] -= flow
        for link in case.air_links:
            flow = link.flow_m3_h*link.air_capacity_wh_m3k*(ta[link.zone_a]-ta[link.zone_b])/1000
            if link.zone_a in heating:
                by_zone[link.zone_a]['air'] += flow
            if link.zone_b in heating:
                by_zone[link.zone_b]['air'] -= flow
        if directed:
            outside = case.zones[0].hours[744+k].temperature_c
            for link in directed.transfers:
                # Using the same outdoor reference at both ends conserves
                # transferred enthalpy. The outdoor exhaust then carries
                # exactly the excess heat of its own zone above that reference.
                flow = directed.air_capacity_wh_m3k*link.flow_m3_h*(ta[link.source_zone]-outside)/1000
                if link.source_zone in heating:
                    by_zone[link.source_zone]['air'] += flow
                if link.target_zone in heating:
                    by_zone[link.target_zone]['air'] -= flow
    return dict(zones=by_zone,partition_balance=split)


def _air_losses(case_zone, service, active_port, hourly, mask, *, natural_flow=None):
    flow = service.get('infiltration_flow_m3_h')
    if type(flow) not in (int,float) or not math.isfinite(flow) or flow < 0.:
        raise UnsupportedGainSplit(f'{case_zone.id}: chybí doložený průtok infiltrace.')
    if natural_flow is None:
        natural_flow = [0.]*8760
    if active_port is not None:
        if any(not math.isclose(q,flow+natural,rel_tol=1e-12,abs_tol=1e-12)
                for q,natural in zip(active_port.unrecovered_flow_m3_h,natural_flow,strict=True)):
            raise UnsupportedGainSplit(f'{case_zone.id}: nerekuperovaný průtok VZT se neshoduje s doloženou infiltrací.')
    else:
        passive_port = case_zone.passive_balanced_heat_recovery or case_zone.ventilation_supply_profile
        if passive_port and not math.isclose(passive_port.unrecovered_flow_m3_h,flow,rel_tol=1e-12,abs_tol=1e-12):
            raise UnsupportedGainSplit(f'{case_zone.id}: nerekuperovaný průtok VZT se neshoduje s doloženou infiltrací.')
        if any(flow > h.airflow_m3_h and not math.isclose(flow,h.airflow_m3_h,rel_tol=1e-12,abs_tol=1e-12)
               for h in case_zone.hours):
            raise UnsupportedGainSplit(f'{case_zone.id}: infiltrace překračuje celkový přímý průtok vzduchu.')

    pressure = case_zone.pressure_infiltration
    if pressure and flow:
        raise UnsupportedGainSplit(f'{case_zone.id}: tlaková infiltrace nesmí být započtena zároveň pevným průtokem.')
    solve_pressure = penb_pressure_airflow.solver(pressure.envelope) if pressure else None
    pressure_port = active_port.duct_pressure_airflow if active_port else None
    feedback = active_port.convective_heat_feedback if active_port else None
    recirculation = active_port.recirculated_flow_m3_h if active_port else None
    zone = case_zone.model_copy(update={'active_ahu_supply':active_port}) if solve_pressure else case_zone
    if pressure_port:
        penb_duct_native.validate(zone,active_port)
    losses = []
    local_air_losses = []
    supply_losses = []
    natural_losses = []
    for k,(enabled,row,hour) in enumerate(zip(mask,hourly,case_zone.hours[744:],strict=True)):
        if not enabled:
            continue
        inside = row['zones'][case_zone.id]['air_temperature_c']
        conductance = flow*case_zone.air_capacity_wh_m3k
        if solve_pressure is not None:
            conductance = penb_duct_native.solve_hour(zone,hour,k+744,inside,solve_pressure)['infiltration_heat_transfer_w_k']
        losses.append(conductance*(inside-hour.temperature_c)/1000)
        if active_port is not None:
            supply_delta = (inside-active_port.supply_temperature_c[k])*case_zone.air_capacity_wh_m3k
            local = (recirculation[k]*supply_delta if recirculation is not None else 0.)
            direct = -active_port.additional_room_convective_gain_w[k]
            if feedback is not None:
                direct += feedback.coefficient_w_k[k]*(inside-feedback.reference_room_temperature_c[k])
            supply_losses.append(active_port.eligible_flow_m3_h[k]*supply_delta/1000)
            natural_losses.append(natural_flow[k]*case_zone.air_capacity_wh_m3k*(inside-hour.temperature_c)/1000)
            local_air_losses.append((local+direct)/1000)
    return (math.fsum(losses),math.fsum(local_air_losses),math.fsum(supply_losses),
        math.fsum(natural_losses),pressure_port.hourly_flow_recipe_sha256 if pressure_port else None)


def _room_ports(case, replay, duct_book):
    from .penb_ahu_duct_main import bind_room_port

    native = replay.get('signed_room_system_heat_audit',{})
    humidity = replay.get('humidity_counterfactual_witness')
    result = {}
    for zone in case.zones:
        saved = zone.signed_room_system_heat
        if humidity is not None:
            result[zone.id] = humidity['room_ports'][zone.id]
        elif duct_book is not None:
            raw = {'id':zone.id}
            remaining = [port.model_dump(mode='json') for port in penb_signed_room_heat.sources(saved)
                if port.source_recipe_sha256!=duct_book['source_profile_sha256']]
            if remaining:
                raw['signed_room_system_heat'] = remaining
            bind_room_port(raw,duct_book)
            selected = raw.get('signed_room_system_heat')
            result[zone.id] = tuple(penb_signed_room_heat.Port.model_validate(port)
                for port in penb_signed_room_heat.sources(selected))
        else:
            result[zone.id] = penb_signed_room_heat.sources(saved)
        audit = native.get(zone.id)
        entries = (audit.get('sources') or [audit]) if audit else ()
        applied = {(item['source_recipe_sha256'],item['source_result_sha256']) for item in entries}
        reported = {(p.source_recipe_sha256,p.source_result_sha256) for p in result[zone.id]}
        if applied!=reported:
            raise UnsupportedGainSplit(f'{zone.id}: samostatné tepelné toky neodpovídají použité variantě bez zisků.')
    return result


def _loss_report(case, services, replay, without, *, recomputed_active, actual_ahu):
    hourly = replay.get('hourly')
    if not hourly or len(hourly) != 8760:
        return dict(losses_unavailable_reason='Chybí hodinový výsledek varianty bez vykazovaných zisků.')
    if recomputed_active:
        applied = replay['active_counterfactual_witness']['applied_ahu_result']
        ports = {zid:penb_active_ahu_models.BoundActiveSupply.model_validate(raw)
            for zid,raw in applied['bound_supply_by_zone'].items()}
    else:
        applied = actual_ahu or {}
        ports = {zone.id:zone.active_ahu_supply for zone in case.zones if zone.active_ahu_supply}
    duct_book = applied.get('post_AHU_distribution')
    try:
        room_ports = _room_ports(case,replay,duct_book)
    except UnsupportedGainSplit as error:
        return dict(losses_unavailable_reason=str(error))
    zones = {}
    masks = {}
    effects = {}
    active_air = {}
    for zone in case.zones:
        months = replay['monthly_zone_balance']['zones'][zone.id]
        if [m['month'] for m in months] != list(range(1,13)):
            raise ValueError('Roční ztráty vytápění vyžadují úplnou režimovou bilanci všech měsíců.')
        heating = [m['modes']['heating'] for m in months]
        mask = [h['zones'][zone.id]['power_w']>1e-7 for h in hourly]
        masks[zone.id] = mask
        if sum(mask) != sum(m['hours'] for m in heating):
            raise ArithmeticError('Výběr hodin vytápění se neshoduje s režimovou bilancí.')
        if any(m['internal_gains_kwh'] or m['solar_gains_kwh'] for m in heating):
            raise ValueError('Varianta bez vykazovaných zisků stále obsahuje vnitřní nebo okenní solární zisky.')
        signed_sources = [dict(source_recipe_sha256=p.source_recipe_sha256,source_result_sha256=p.source_result_sha256,
            source='duct' if duct_book and p.source_recipe_sha256==duct_book['source_profile_sha256'] else 'other',
            convective_to_room_kwh=math.fsum(v for v,on in zip(p.convective_w,mask,strict=True) if on)/1000,
            radiant_to_room_kwh=math.fsum(v for v,on in zip(p.radiant_w,mask,strict=True) if on)/1000)
            for p in room_ports[zone.id]]
        signed_heat = math.fsum(row[key] for row in signed_sources for key in
            ('convective_to_room_kwh','radiant_to_room_kwh'))
        native_heat = math.fsum(m.get('signed_room_system_heat_kwh',0.) for m in heating)
        if abs(signed_heat-native_heat)>penb_gain_attribution._roundoff(max(abs(signed_heat),abs(native_heat))):
            return dict(losses_unavailable_reason=f'{zone.id}: zdrojové teplo neodpovídá hodinám vytápění v bilanci.')
        active_port = ports.get(zone.id)
        native_air = (applied.get('zones') or {}).get(zone.id,{}).get('hourly',[])
        natural_flow = ([row['natural_background_flow_m3_h'] for row in native_air]
            if active_port is not None and active_port.device_supply is not None else None)
        try:
            infiltration,local_air,supply,natural,pressure_recipe = _air_losses(
                zone,services['zones'][zone.id],active_port,hourly,mask,natural_flow=natural_flow)
        except UnsupportedGainSplit as error:
            return dict(losses_unavailable_reason=str(error))
        sums = {key:math.fsum(m[key] for m in heating) for key in ('transmission_loss_kwh',
            'thermal_bridges_loss_kwh','air_furniture_storage_kwh','ventilation_loss_kwh','heating_kwh')}
        envelope = math.fsum(sums[key] for key in ('transmission_loss_kwh','thermal_bridges_loss_kwh',
            'air_furniture_storage_kwh'))
        ventilation = math.fsum((sums['ventilation_loss_kwh'],-infiltration,-local_air))
        residual = math.fsum((envelope,sums['ventilation_loss_kwh'],-signed_heat,-sums['heating_kwh']))
        if abs(residual)>penb_gain_attribution._roundoff(max(map(abs,sums.values()))):
            return dict(losses_unavailable_reason=f'{zone.id}: režimové toky a akumulace neuzavřely výkaz ztrát.')
        zones[zone.id] = dict(**sums,envelope=envelope,ventilation=ventilation,infiltration=infiltration,
            hours=sum(mask),below_mode_threshold_kwh=math.fsum(m['modes']['free']['heating_kwh'] for m in months),
            balance_error_kwh=residual)
        if signed_sources or local_air:
            effects[zone.id] = dict(signed_ports=signed_sources,local_active_air_loss_kwh=local_air,
                net_loss_kwh=math.fsum((local_air,-signed_heat)))
        if active_port:
            active_air[zone.id] = dict(supply=supply,natural=natural,pressure_recipe=pressure_recipe)
    try:
        interzone = _interzone_losses(case,replay,masks,room_ports)
    except UnsupportedGainSplit as error:
        return dict(losses_unavailable_reason=str(error))
    internal = 0.
    if interzone:
        for zid,flows in interzone['zones'].items():
            zones[zid]['envelope'] -= math.fsum((flows['partitions'],flows['junctions']))
            zones[zid]['ventilation'] -= flows['air']
        internal = math.fsum(value for flows in interzone['zones'].values() for value in flows.values())
        interzone['net_kwh'] = internal
    for zid,air in active_air.items():
        # In the native room balance the outdoor supply is the only remaining
        # active stream once room air effects, infiltration and links are
        # removed. An independent directed exhaust may also cross outdoors.
        directed = case.directed_airflow
        outdoor_exhaust = 0.
        if directed:
            zone = next(z for z in case.zones if z.id==zid)
            outdoor_exhaust = directed.outdoor_exhaust_m3_h[zid]*directed.air_capacity_wh_m3k*math.fsum(
                (h['zones'][zid]['air_temperature_c']-weather.temperature_c)/1000
                for h,weather,on in zip(hourly,zone.hours[744:],masks[zid],strict=True) if on)
        ventilation = zones[zid]['ventilation']
        delta = math.fsum((ventilation,-air['supply'],-air['natural'],-outdoor_exhaust))
        pressure_error = (replay.get('pressure_airflow_audit') or {}).get('maximum_flow_heat_iteration_error_w',0.)
        tolerance = penb_gain_attribution._roundoff(max(abs(ventilation),abs(air['supply']),abs(air['natural']),abs(outdoor_exhaust)))
        if abs(delta)>tolerance+pressure_error*zones[zid]['hours']/1000:
            return dict(losses_unavailable_reason=f'{zid}: skutečný přívod VZT neuzavřel citelnou bilanci větrání.')
        if air['pressure_recipe'] is not None:
            zones[zid]['active_duct_pressure'] = dict(hourly_flow_recipe_sha256=air['pressure_recipe'],
                outdoor_supply_loss_kwh=air['supply'],air_balance_error_kwh=delta)
            if air['natural']:
                zones[zid]['active_duct_pressure']['natural_ventilation_loss_kwh'] = air['natural']
    losses = {key:math.fsum(row[key] for row in zones.values()) for key in ('envelope','ventilation','infiltration')}
    losses['total'] = math.fsum(losses.values())
    below_threshold = math.fsum(row['below_mode_threshold_kwh'] for row in zones.values())
    room_loss = math.fsum(row['net_loss_kwh'] for row in effects.values())
    residual = math.fsum((losses['total'],internal,room_loss,below_threshold,-without))
    scale = max(map(abs,(losses['total'],internal,room_loss,without)))
    if abs(residual)>penb_gain_attribution._roundoff(scale,8760*len(zones)):
        return dict(losses_unavailable_reason='Rozlišené ztráty neodpovídají roční potřebě bez vykazovaných zisků.')
    method = ('no-reported-gains-heating-hours-v3' if effects or any(air['pressure_recipe'] for air in active_air.values())
        else 'no-reported-gains-heating-hours-v2' if interzone else 'no-reported-gains-heating-hours-v1')
    return dict(losses_kwh=losses,loss_audit=dict(method=method,
        input_sha256=replay['input_sha256'],zones=zones,
        **(dict(interzone=interzone) if interzone else {}),
        **(dict(room_system_exchange=dict(net_loss_kwh=room_loss,zones=effects)) if effects else {}),
        below_mode_threshold_kwh=below_threshold,balance_error_kwh=residual))


def legacy_ventilation_projection(report, method):
    """Replay the previous classification of local active heat as ventilation."""
    if method not in ('no-reported-gains-heating-hours-v1','no-reported-gains-heating-hours-v2'):
        return report
    audit = report.get('loss_audit') or {}
    exchange = audit.get('room_system_exchange')
    if not exchange or any(row['signed_ports'] for row in exchange['zones'].values()):
        return report
    if any('active_duct_pressure' in row for row in audit['zones'].values()):
        return report
    old = deepcopy(report)
    audit = old['loss_audit']
    del audit['room_system_exchange']
    interzone = audit.get('interzone')
    audit['method'] = 'no-reported-gains-heating-hours-v2' if interzone else 'no-reported-gains-heating-hours-v1'
    for zid,row in audit['zones'].items():
        row['ventilation'] = row['ventilation_loss_kwh']-row['infiltration']
        if interzone:
            row['ventilation'] -= interzone['zones'][zid]['air']
    losses = old['losses_kwh']
    losses['ventilation'] = math.fsum(row['ventilation'] for row in audit['zones'].values())
    losses['total'] = math.fsum(value for key,value in losses.items() if key!='total')
    audit['balance_error_kwh'] = math.fsum((losses['total'],interzone['net_kwh'] if interzone else 0.,
        audit['below_mode_threshold_kwh'],-old['without_gains_heating_need_kwh']))
    return old


def calculate(actual, services, *, light_fractions=None, thermal_calculator=None, humidity_replay=None):
    from . import penb_section_e_humidity
    case = actual['physical_input']
    if not isinstance(case,epb_building.Building):
        case = epb_building.Building.model_validate(case)
    if not any(zone.heating_capacity_w>0 for zone in case.zones):
        return None
    if any('hourly_gain_sources_w' not in services.get('zones',{}).get(zone.id,{}) for zone in case.zones):
        return None
    thermal = actual['thermal']
    original_sha = _sha(case)
    if thermal['input_sha256']!=original_sha or thermal['hours_calculated']!=8760:
        raise ValueError('Roční zisky vytápění vyžadují vlastní hodnocené zadání a úplný výpočet.')
    active = any(zone.active_ahu_supply is not None for zone in case.zones)
    try:
        sources = _sources(case,actual,services,light_fractions or {})
    except UnsupportedGainSplit as error:
        return dict(method=METHOD,unavailable_reason=str(error))
    present = set()
    if any(any(source[0]) for source in sources.values()):
        present.add('people')
    if any(any(series) for source in sources.values() for series in source[1:4]):
        present.add('lighting_technology')
    if any(surface.window_solar_transmittance and any(hour.irradiation_w_m2[surface.solar_plane] for hour in zone.hours)
           for zone in case.zones for surface in zone.surfaces):
        present.add('solar')
    if active and present and thermal_calculator is None:
        return dict(method=METHOD,unavailable_reason='Roční zisky vyžadují nový přepočet aktivního přívodu v každé variantě.')
    cache = {frozenset(present):dict(input_sha256=original_sha,heating_need_kwh=thermal['annual_heating_need_kwh'])}
    no_gains_replay = thermal if not present else None
    scenarios = {}
    for size in range(len(GROUPS)+1):
        for group_tuple in combinations(GROUPS,size):
            retained = frozenset(group_tuple)&present
            if retained not in cache:
                try:
                    variant = _variant(case,sources,retained,original_sha)
                    if active:
                        calculated = thermal_calculator(variant)
                    else:
                        solve = humidity_replay or epb_building.calculate
                        calculated = solve(variant,include_hourly=not retained)
                        if humidity_replay is not None and 'humidity_counterfactual_witness' not in calculated:
                            raise ValueError('Varianta vytápění nedoložila použitý přepočet úpravy vlhkosti.')
                except UnsupportedGainSplit as error:
                    return dict(method=METHOD,unavailable_reason=str(error))
                except penb_section_e_humidity.ReplayUnavailable as error:
                    return dict(method=METHOD,losses_unavailable_reason=str(error))
                except CounterfactualConvergenceError:
                    return dict(method=METHOD,unavailable_reason='Přepočet ročních zisků nedosáhl ustáleného aktivního přívodu.')
                expected_input = (calculated['active_counterfactual_witness']['final_input_sha256'] if active
                    else penb_section_e_humidity.replay_input(calculated,_sha(variant),None))
                if (calculated['input_sha256'],calculated['engine'],calculated['implementation_sha256'],
                        calculated['hours_calculated']) != (expected_input,thermal['engine'],thermal['implementation_sha256'],8760):
                    raise ValueError('Roční přepočet zisků musí zachovat tepelné jádro a doložit použitý hodinový vstup.')
                cache[retained] = dict(input_sha256=expected_input,heating_need_kwh=calculated['annual_heating_need_kwh'])
                if not retained:
                    no_gains_replay = calculated
            scenarios[group_tuple] = cache[retained]
    needs = {frozenset(key):row['heating_need_kwh'] for key,row in scenarios.items()}
    if any(not math.isfinite(value) or value<0. for value in needs.values()):
        raise ValueError('Roční potřeby vytápění musí být konečné a nezáporné.')
    increments = {key:[] for key in GROUPS}
    for order in permutations(GROUPS):
        current = frozenset()
        for group in order:
            following = current|{group}
            increments[group].append(needs[current]-needs[following])
            current = following
    useful = {key:math.fsum(values)/len(values) for key,values in increments.items()}
    total = math.fsum(useful.values())
    actual_need = needs[frozenset(GROUPS)]
    without = needs[frozenset()]
    residual = math.fsum((total,actual_need,-without))
    if abs(residual)>penb_gain_attribution._roundoff(max(needs.values())):
        raise ArithmeticError('Roční přiřazení využitelných zisků neuzavřelo potřebu vytápění.')
    return dict(method=METHOD,actual_input_sha256=original_sha,actual_heating_need_kwh=actual_need,
        without_gains_heating_need_kwh=without,useful_gains_kwh=useful,total_useful_gains_kwh=total,
        balance_error_kwh=residual,active_supply_recomputed=active and bool(present),
        **(dict(humidity_replay_bound=True) if humidity_replay else {}),
        **_loss_report(case,services,no_gains_replay,without,recomputed_active=active and bool(present),
            actual_ahu=actual.get('applied_ahu_result')),
        scenarios=[dict(retained_sources=list(groups),**row) for groups,row in scenarios.items()])
