"""Reuse the thermal airflow graph for local room humidity treatment."""
import math
from types import SimpleNamespace

from . import penb_active_moisture_network, penb_moisture
from .penb_fitout_supply_moisture import recovered_transfer, sensible_boundary
from .penb_pipeline_document_inputs import digest


def _streams(incoming,outside_in,outside_out,zones):
    return dict(incoming={z:incoming[z] for z in sorted(zones)},
        outside_in_m3_h={z:outside_in[z] for z in sorted(zones)},
        outside_out_m3_h={z:outside_out[z] for z in sorted(zones)})


def passive_designs(zones):
    result={}
    for record in zones.values():
        for zid,passive in (record.humidity_design.adjacent_passive_zones or {}).items():
            if zid in zones or zid in result:
                raise ValueError(f'{zid}: vlhkostní síť vyžaduje jedinou aktivní nebo pasivní deklaraci zóny.')
            result[zid]=passive
    return result


def bind(configuration,case,zones):
    if not zones:
        return None
    passive=passive_designs(zones)
    incoming,outside_in,outside_out,edges=penb_active_moisture_network.graph(case)
    included=penb_active_moisture_network.connected_rooms(zones,edges)
    needed=included-set(zones)
    if set(passive)!=needed:
        missing=', '.join(sorted(needed-set(passive)))
        extra=', '.join(sorted(set(passive)-needed))
        raise ValueError(f'Pasivní zóny vlhkostní sítě neodpovídají tepelným vazbám. Chybí [{missing}], navíc [{extra}].')
    states={**{zid:record.humidity_design for zid,record in zones.items()},**passive}
    mechanical=set()
    for zid in included:
        use=configuration.zones[zid]
        has_profile=states[zid].ventilation_moisture is not None
        if use.mechanical_ventilation!=has_profile or use.pressure_infiltration is not None:
            raise ValueError(f'{zid}: doložte samostatný vlhkostní profil nuceného přívodu a vyvážený průtok.')
        if has_profile:
            mechanical.add(zid)
            for role in states[zid].ventilation_moisture:
                sensible,predicted=sensible_boundary(configuration,zid,role)
                if sensible is None and not predicted:
                    raise ValueError(f'{zid}: pro roli {role} doložte hodinovou teplotu nuceného přívodu v tepelném modelu.')
        if zid in passive and use.future_fitout is not None and 'humidity' in use.future_fitout.services:
            raise ValueError(f'{zid}: zónu s vlastní úpravou vlhkosti nelze vykázat jako pasivní.')
        if zid in passive and passive[zid].internal_moisture_kg_h is None and use.declared_profile is not None:
            raise ValueError(f'{zid}: u individuálního profilu doložte hodinovou produkci vody pasivní zóny.')
    for settings in (configuration.reference_ventilation_supply_profiles,
                     configuration.reference_passive_balanced_heat_recovery):
        if settings and any((included-mechanical)&role.keys() for role in settings.values()):
            raise ValueError('Vlhkostní síť místních zařízení vyžaduje neupravovaný přívod i v referenčních zónách.')
    if not mechanical and not any(incoming[z] or outside_in[z] or outside_out[z] for z in included):
        return None
    topology=dict(air_links=[link.model_dump(mode='json') for link in case.air_links],
        directed_airflow=case.directed_airflow.model_dump(mode='json') if case.directed_airflow is not None else None)
    return dict(topology=topology,topology_sha256=digest(topology),
        **_streams(incoming,outside_in,outside_out,included))


def verify_topology(context,thermal):
    from .epb_building import AirLink
    from .penb_airflow import DirectedNetwork

    topology={key:thermal.get(key) for key in ('air_links','directed_airflow')}
    if topology!=context['topology'] or digest(topology)!=context['topology_sha256']:
        raise ValueError('Vlhkostní síť a hodinový tepelný výsledek nemají shodné vzduchové vazby.')
    directed=topology['directed_airflow']
    native=SimpleNamespace(zones=[SimpleNamespace(id=zid) for zid in thermal['hourly'][0]['zones']],
        air_links=[AirLink.model_validate(link) for link in topology['air_links']],
        directed_airflow=DirectedNetwork.model_validate(directed) if directed is not None else None)
    incoming,outside_in,outside_out,_=penb_active_moisture_network.graph(native)
    included=set(context['incoming'])
    expected=_streams(incoming,outside_in,outside_out,included)
    if any(context[key]!=value for key,value in expected.items()):
        raise ValueError('Přenášené průtoky se liší od doložených tepelných vazeb.')


def calculate(requests,context,density,*,mechanical_supplies=None):
    mechanical_supplies=mechanical_supplies or {}
    incoming={zid:{donor:flow*density for donor,flow in edges.items()} for zid,edges in context['incoming'].items()}
    delta_external={zid:(context['outside_out_m3_h'][zid]-context['outside_in_m3_h'][zid])*density for zid in incoming}
    previous={zid:request.initial_humidity_ratio_kg_kg for zid,request in requests.items()}
    masses={zid:request.air_volume_m3*density for zid,request in requests.items()}
    totals={zid:penb_moisture.water_totals() for zid in requests}
    rows={zid:[] for zid in requests}
    max_zone=dict.fromkeys(requests,0.)
    warmup=next(iter(requests.values())).warmup_hours
    global_error=0.
    lag_annual=0.
    recovered_water=dict.fromkeys(mechanical_supplies,0.)
    mechanical_lag_annual=external_after_recovery_annual=0.
    for n in range(8760+warmup):
        current={}
        exterior=[]
        recovered=[]
        k=(n-warmup)%8760
        for zid,request in requests.items():
            hour=request.hours[n]
            donors=incoming[zid]
            transfer=0.
            if zid in mechanical_supplies:
                supply=mechanical_supplies[zid]
                transfer=recovered_transfer(supply,k,previous[zid],
                                            hour.supplies[0].humidity_ratio_kg_kg,density)
                recovered.append(transfer)
                if n>=warmup:
                    recovered_water[zid]+=transfer
            row=penb_moisture.advance(hour,previous[zid],masses[zid],request.atmospheric_pressure_pa,
                request.evaporation_heat_j_kg,controlled=request.control=='ideal_room_humidity',
                adjacent_mass=math.fsum(donors.values()),
                adjacent_water=math.fsum(flow*previous[donor] for donor,flow in donors.items())+transfer)
            current[zid]=row
            if n>=warmup:
                rows[zid].append(dict(hour=n-warmup+1,**row))
                for key in totals[zid]:
                    totals[zid][key]+=row[key]
            max_zone[zid]=max(max_zone[zid],row['moisture_balance_error_kg'])
            outdoor,=hour.supplies
            exterior.append(outdoor.dry_air_mass_flow_kg_h*outdoor.humidity_ratio_kg_kg
                -(outdoor.dry_air_mass_flow_kg_h+delta_external[zid])*row['humidity_ratio_kg_kg'])
        following={zid:row['humidity_ratio_kg_kg'] for zid,row in current.items()}
        lag=math.fsum(flow*(previous[donor]-following[donor]) for edges in incoming.values() for donor,flow in edges.items())
        mechanical_lag=density*math.fsum(supply.profile.eligible_flow_m3_h[k]*(previous[zid]-following[zid])
            for zid,supply in mechanical_supplies.items())
        external_after_recovery=math.fsum(exterior)+math.fsum(recovered)-mechanical_lag
        residual=math.fsum(row['storage_change_kg']-row['internal_moisture_kg']+row['material_absorption_kg']
            -row['ideal_added_moisture_kg']+row['ideal_removed_moisture_kg'] for row in current.values())-external_after_recovery-lag-mechanical_lag
        global_error=max(global_error,abs(residual))
        if abs(residual)>1e-8:
            raise ArithmeticError(f'Vlhkostní síť nemá uzavřenou společnou bilanci vody v kroku {n+1}.')
        if n>=warmup:
            lag_annual+=lag
            mechanical_lag_annual+=mechanical_lag
            external_after_recovery_annual+=external_after_recovery
        previous=following
    results={zid:dict(hourly=rows[zid],annual_or_period_totals=totals[zid],
        maximum_moisture_balance_error_kg=max_zone[zid],
        supersaturated_hours_without_condensation_model=sum(row['relative_humidity_percent']>100+1e-9 for row in rows[zid]))
        for zid in rows}
    audit=dict(method=penb_active_moisture_network.METHOD,topology_sha256=context['topology_sha256'],
        annual_previous_donor_boundary_water_kg=lag_annual,maximum_global_water_balance_error_kg=global_error,
        final_humidity_ratio_kg_kg=previous,passive_annual_water_balance={
            zid:totals[zid] for zid,request in requests.items() if request.control=='free_floating'},
        passive_source_basis={zid:request.source_basis.model_dump(mode='json')
            for zid,request in requests.items() if request.control=='free_floating'},
        supersaturated_hours_by_zone={zid:row['supersaturated_hours_without_condensation_model'] for zid,row in results.items()})
    if mechanical_supplies:
        audit.update(annual_recovered_water_kg_by_zone=recovered_water,
            annual_external_air_water_after_recovery_kg=external_after_recovery_annual,
            annual_previous_mechanical_return_boundary_water_kg=mechanical_lag_annual)
    return results,audit
