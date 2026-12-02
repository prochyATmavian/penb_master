"""ISO52016 §6.5.14.1.3/2/3 room-water transport on the native air graph.

Adjacent inlet water content is the donor's PREVIOUS hourly state (printed
p92), distinct from current donor temperature used by the sensible DAG.
Each zone is advanced once from the same frozen previous water dictionary.
The norm's explicit donor delay is retained as a separate boundary-reservoir
term; it is not hidden as disappearance or instantaneous mixing of water.
"""
import hashlib,json,math
from pathlib import Path
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_humidity_path as moisture

METHOD='ISO52016-6.5.14-previous-hour-donor-water-network-v1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
YEAR,WARMUP=8760,744
Vector=Annotated[list[Number],Field(min_length=YEAR,max_length=YEAR)]


class PassiveZone(Model):
    zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    air_volume_m3:float=Field(gt=0,le=1e7)
    site_altitude_m:float=Field(ge=-500,le=9000)
    initial_humidity_ratio_kg_kg:float=Field(ge=0,le=.5)
    initialization_basis:Basis
    minimum_zone_rh_percent:Vector
    maximum_zone_rh_percent:Vector
    internal_water_kg_h:Vector
    internal_water_basis:Basis
    unrecovered_flow_m3_h:Vector
    unrecovered_flow_basis:Basis

    @model_validator(mode='after')
    def physical(self):
        for a,b in zip(self.minimum_zone_rh_percent,self.maximum_zone_rh_percent):
            if not 0<=a<=b<=100:raise ValueError('Passive moisture targets must satisfy0<=minimum<=maximum<=100.')
        if any(v<0 for v in self.internal_water_kg_h+self.unrecovered_flow_m3_h):
            raise ValueError('Passive room water production and outdoor flow must be nonnegative.')
        return self


class Network(Model):
    method:Literal['ISO52016-6.5.14-previous-hour-donor-water-network-v1']
    source_basis:Basis
    adjacent_water_boundary:Literal['previous_hour_actual_donor_water_content']
    passive_zones:list[PassiveZone]=Field(default_factory=list,max_length=20)
    pressure_flow:Literal['current_native_EN16798_7_infiltration_mass_over_ISO_water_density'] | None=Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def identities(self):
        if len({z.zone_id for z in self.passive_zones})!=len(self.passive_zones):
            raise ValueError('Passive moisture rooms must have unique source IDs.')
        return self


def _raw(value):return value.model_dump(mode='json')if hasattr(value,'model_dump')else value


def topology_sha(case):
    # A context binding, not source authentication or normative acceptance.
    data=dict(zones=sorted(z.id for z in case.zones),
        directed_airflow=_raw(case.directed_airflow),air_links=[_raw(x)for x in case.air_links],
        pressure={z.id:_raw(z.pressure_infiltration)for z in case.zones})
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def graph(case):
    ids={z.id for z in case.zones};incoming={z:{}for z in ids};edges=[]
    supply=dict.fromkeys(ids,0.);exhaust=dict(supply)
    if case.directed_airflow is not None:
        case.directed_airflow.audit(ids)
        supply.update(case.directed_airflow.outdoor_supply_m3_h);exhaust.update(case.directed_airflow.outdoor_exhaust_m3_h)
        edges.extend((x.source_zone,x.target_zone,x.flow_m3_h)for x in case.directed_airflow.transfers)
    for link in case.air_links:
        if link.flow_m3_h:
            edges.extend([(link.zone_a,link.zone_b,link.flow_m3_h),(link.zone_b,link.zone_a,link.flow_m3_h)])
    for a,b,q in edges:incoming[b][a]=incoming[b].get(a,0.)+q
    return incoming,supply,exhaust,edges


def connected_rooms(roots, edges):
    """Include both ends of each water transfer, even for one-way flows."""
    connected = set(roots)
    while True:
        neighbors = {z for a, b, _ in edges if a in connected or b in connected for z in (a, b)}
        if neighbors <= connected:
            return connected
        connected.update(neighbors)


def validate(profile,case,services):
    if any(z.active_ahu_supply is not None and z.active_ahu_supply.duct_pressure_airflow is not None for z in case.zones):
        raise ValueError('Nevyvážené potrubní porty potřebují vlastní společnou roční vodní a zdrojovou větev; dosavadní vyvážená bilance nesmí přepočítat jejich tlak s nulovými známými průtoky. Samostatný krok poskytuje leaky_duct_room_water.')
    spec=profile.moisture_network
    if spec is None:raise ValueError('Interzone air transfer requires its explicit source-owned moisture network.')
    pressure=any(z.pressure_infiltration is not None for z in case.zones)
    if pressure!=(spec.pressure_flow is not None):
        raise ValueError('Pressure-derived moisture flow needs the explicit current-native mass-flow conversion, belonging to an actual installed pressure envelope.')
    active={z.zone_id:z for z in profile.zones};passive={z.zone_id:z for z in spec.passive_zones}
    native={z.id:z for z in case.zones};meta=services.get('zones',{})
    if set(active)&set(passive)or set(active)|set(passive)!=set(native):
        raise ValueError('Active AHU and passive moisture sources must cover every native room exactly once; no fictitious AHU fills a missing room.')
    all_rooms={**active,**passive}
    if any(graph(case)[3])and len({z.site_altitude_m for z in all_rooms.values()})!=1:
        raise ValueError('This volumetric interzone water network needs one common site density; different site-density streams require mass-flow conversion.')
    for zid,z in native.items():
        if z.pressure_infiltration is not None:
            env=z.pressure_infiltration.envelope;p=all_rooms[zid]
            altitude=env.altitude_density.altitude_m if env.altitude_density is not None else 0.
            if not math.isclose(env.air_volume_m3,p.air_volume_m3,rel_tol=1e-12,abs_tol=1e-12)or altitude!=p.site_altitude_m:
                raise ValueError('Pressure leakage and moisture storage must use the same source room volume and site altitude.')
    for zid,p in passive.items():
        z=native[zid]
        if not math.isclose(p.air_volume_m3,meta.get(zid,{}).get('volume_m3',-1),rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('Passive moisture source has a different actual room volume.')
        if any(getattr(z,k)is not None for k in ('ventilation_heat_recovery','reference_ventilation_recovery',
                'ventilation_supply_profile','passive_balanced_heat_recovery','active_ahu_supply')):
            raise ValueError('A passive moisture room cannot silently inherit an active/passive recovered supply with unknown moisture treatment.')
        for k,h in enumerate(z.hours[WARMUP:]):
            if h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h or not math.isclose(h.airflow_m3_h,p.unrecovered_flow_m3_h[k],rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('Passive room humidity must use the actual unrecovered native outdoor flow, not a guessed air change.')
    graph(case)
    return active,passive,native


def _passive_hour(c,p,h,tair,prev,k,extra,adjacent,residual_control=None):
    boundary=moisture.ZoneHour(zone_id=p.zone_id,hour=k+1,source_basis=p.source_basis,
        air_volume_m3=p.air_volume_m3,site_altitude_m=p.site_altitude_m,air_temperature_c=tair,
        previous_humidity_ratio_kg_kg=prev,minimum_relative_humidity_percent=p.minimum_zone_rh_percent[k],
        maximum_relative_humidity_percent=p.maximum_zone_rh_percent[k],
        outdoor=moisture.OutdoorAir(temperature_c=h.temperature_c,
            relative_humidity_percent=c.outdoor_relative_humidity_percent[k],source_basis=c.humidity_climate_basis),
        mechanical_flow_m3_h=0.,infiltration_and_other_outdoor_flow_m3_h=extra[k],adjacent_air=adjacent,
        internal_water_kg_h=p.internal_water_kg_h[k],material_absorption=(residual_control.material if residual_control else
            moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.)))
    return moisture.zone_actual(moisture.ActualZoneHour(boundary=boundary,treatment='unconditioned'),residual_control=residual_control)


def pressure_streams(case,rooms,thermal):
    """Recompute the native leak solver at current achieved room-air T.

    Convert its incoming mass into the ISO water-equation reference volume,
    not the outdoor volume or a guessed ACH. Sensible pressure conductance
    remains separately owned by the native thermal model.
    """
    from . import penb_pressure_airflow as pressure
    result={};flows={z:[0.]*YEAR for z in rooms}
    for z in case.zones:
        model=z.pressure_infiltration
        if model is None:continue
        solve=pressure.solver(model.envelope);rho=moisture._density(rooms[z.id].site_altitude_m,288.)
        rows=[];cache={}
        for k,h in enumerate(z.hours[WARMUP:]):
            tair=thermal['hourly'][k]['zones'][z.id]['air_temperature_c'];wind=h.wind_speed_m_s*model.wind_speed_multiplier
            key=(h.temperature_c,tair,wind)
            if key not in cache:cache[key]=solve(pressure.Hour(outdoor_c=h.temperature_c,indoor_c=tair,
                site_wind_m_s=wind,other_supply_reference_m3_h=0.,other_extract_reference_m3_h=0.))
            r=cache[key];volume=r['infiltration_mass_kg_h']/rho;flows[z.id][k]=volume
            rows.append(dict(hour_of_year=k+1,current_air_temperature_c=tair,
                infiltration_mass_kg_h=r['infiltration_mass_kg_h'],exfiltration_mass_kg_h=r['exfiltration_mass_kg_h'],
                mass_balance_error_kg_h=r['mass_balance_error_kg_h'],outdoor_volume_m3_h=r['infiltration_m3_h'],
                water_equivalent_volume_m3_h=volume,ISO_water_density_kg_m3=rho,
                separately_owned_native_sensible_Hve_w_k=r['infiltration_heat_transfer_w_k']))
        result[z.id]=dict(source_basis=_raw(model),hourly=rows,
            maximum_mass_balance_error_kg_h=max(r['mass_balance_error_kg_h']for r in rows),
            current_achieved_temperature_used=True,water_mass_preserved=True,sensible_flow_added_twice=False)
    return flows,result


def calculate(c,*,case,thermal,services,role,profile_sha,effective_sha,local_humidity=None):
    from . import penb_active_ahu_annual as annual
    active,passive,native=validate(c,case,services);all_rooms={**active,**passive}
    incoming,outside_in,outside_out,edges=graph(case)
    prev={z:p.initial_humidity_ratio_kg_kg for z,p in all_rooms.items()}
    pressure_flow,pressure_audit=pressure_streams(case,all_rooms,thermal)
    background={z:[q+pressure_flow[z][k]for k,q in enumerate(p.unrecovered_flow_m3_h)]for z,p in all_rooms.items()}
    extra={z:[q+outside_in[z]for q in background[z]]for z in all_rooms}
    from . import penb_active_central_ahu as central
    branch_views,fractions=central.views(c,services);central_rows={g.physical_device_id:[]for g in central.groups(c)}
    records={z:[]for z in all_rooms};warmup_last={};audit=[]
    for n in range(YEAR+WARMUP):
        k=(n-WARMUP)%YEAR;following={};actuals={};central_records={}
        controls={z:rows[k] for z,rows in (local_humidity or {}).items()}
        for g in central.groups(c):
            cr,ca,receipt=central.hour(c,g,native=native,thermal=thermal,services=services,extra=extra,
                previous=prev,k=k,n=n,incoming=incoming,branch_views=branch_views,fractions=fractions,local_humidity=controls)
            central_records.update(cr);actuals.update(ca)
            if n>=WARMUP:central_rows[g.physical_device_id].append(receipt)
        for zid,p in all_rooms.items():
            h=native[zid].hours[n];tair=thermal['hourly'][k]['zones'][zid]['air_temperature_c']
            adjacent=[moisture.AdjacentAir(zone_id=donor,flow_m3_h=q,
                previous_hour_humidity_ratio_kg_kg=prev[donor],source_basis=c.moisture_network.source_basis)
                for donor,q in incoming[zid].items()]
            if zid in central_records:
                record=central_records[zid];actual=actuals[zid]
            elif zid in active:
                rho=1.204*(1-.00651*p.site_altitude_m/293.)**4.255
                record,actual=annual._predict_hour(c,p,h,tair,services['zones'][zid]['mechanical_flow_m3_h'],
                    extra[zid],prev[zid],k,rho,role,adjacent_air=adjacent,residual_control=controls.get(zid))
            else:
                actual=_passive_hour(c,p,h,tair,prev[zid],k,extra[zid],adjacent,controls.get(zid))
                record=dict(hour_of_year=k+1,actual_zone=actual)
            following[zid]=actual['actual_humidity_ratio_kg_kg'];actuals[zid]=actual
            if n>=WARMUP:records[zid].append(record)
        # All rooms used the same frozen preceding dictionary. Even a
        # topologically first sensible donor is not a current-hour water donor.
        if n==WARMUP-1:warmup_last=dict(following)
        if n>=WARMUP:
            rho=next(iter(actuals.values()))['density_kg_m3']
            lag=rho*math.fsum(q*(prev[a]-following[a])for a,b,q in edges)
            recirculation_lag=math.fsum(a.get('recirculation_water',{}).get('previous_return_boundary_water_kg_h',0.)for a in actuals.values())
            if any(g.recirculation is not None for g in central.groups(c)):lag+=recirculation_lag
            external=math.fsum(a['density_kg_m3']*((
                (a['recirculation_water']['actual_fresh_flow_m3_h']if 'recirculation_water'in a else services['zones'][z]['mechanical_flow_m3_h'][k]if z in active else 0.)+background[z][k]+outside_in[z])*a['outdoor_humidity_ratio_kg_kg']-(
                (a['recirculation_water']['actual_fresh_flow_m3_h']if 'recirculation_water'in a else services['zones'][z]['mechanical_flow_m3_h'][k]if z in active else 0.)+background[z][k]+outside_out[z])*following[z])
                for z,p in all_rooms.items()for a in [actuals[z]])
            storage=math.fsum(a['storage_change_water_kg']for a in actuals.values())
            generated=math.fsum(p.internal_water_kg_h[k]for p in all_rooms.values())
            system=math.fsum(a['actual_system_added_water_kg_h']-a['actual_system_removed_water_kg_h']for a in actuals.values())
            adsorption=math.fsum(row.material.water_kg_h for row in controls.values())
            error=storage-external-generated-system-lag+adsorption
            if abs(error)>1e-8:raise ArithmeticError('Unclosed source-owned global water ledger including the explicit previous-donor reservoir.')
            audit.append(dict(hour_of_year=k+1,storage_change_water_kg=storage,external_air_water_kg=external,
                generated_water_kg=generated,system_water_kg=system,lagged_donor_boundary_water_kg=lag,balance_residual_kg=error,
                **(dict(material_adsorption_kg=adsorption) if controls else {})))
            if any(g.recirculation is not None for g in central.groups(c)):
                audit[-1]['previous_return_recirculation_boundary_water_kg']=recirculation_lag
        prev=following
    results={};supplies={};requirements=[]
    for zid,z in active.items():
        # Native thermal background excludes the separately modeled directed
        # outdoor stream: don't add it to BoundActiveSupply a second time.
        group=central.inventory(c).get(zid)
        fresh=([r['actual_fresh_flow_m3_h']for r in records[zid]] if group is not None and group.recirculation is not None
            else services['zones'][zid]['mechanical_flow_m3_h'])
        annual._finish_zone(c,z,native[zid],fresh,z.unrecovered_flow_m3_h,
            records[zid],prev[zid],warmup_last[zid],profile_sha,role,results,supplies,requirements)
        supplies[zid].moisture_network_sha256=topology_sha(case)
        if group is not None and group.recirculation is not None:
            supplies[zid].recirculated_flow_m3_h=[r['actual_recirculated_flow_m3_h']for r in records[zid]]
            supplies[zid].recirculation_basis=group.recirculation.source_basis
            supplies[zid].recirculation_device_id=group.physical_device_id
            unmet=[k+1 for k,r in enumerate(records[zid])if r['actual_fresh_flow_m3_h']+1e-10<services['zones'][zid]['mechanical_flow_m3_h'][k]]
            if unmet:requirements.append(dict(zone_id=zid,requirement='outdoor_ventilation_requirement_not_met',scope='calculation',hours=unmet))
    passive_results={}
    for zid,p in passive.items():
        unmet=[r['hour_of_year']for r in records[zid]if r['actual_zone']['below_minimum']or r['actual_zone']['above_maximum']]
        unresolved=sorted({x for r in records[zid]for x in r['actual_zone']['unresolved_requirements']})
        if unmet:unresolved.append('passive_room_moisture_targets_not_attained_without_installed_device')
        passive_results[zid]=dict(hourly=records[zid],moisture_steps=YEAR+WARMUP,
            initial_humidity_ratio=p.initial_humidity_ratio_kg_kg,post_warmup_humidity_ratio=warmup_last[zid],
            final_humidity_ratio=prev[zid],unmet_hours=unmet,requirements=unresolved)
        requirements.extend(dict(zone_id=zid,requirement=x,scope='calculation')for x in unresolved)
    result=annual._result(c,effective_sha,profile_sha,thermal,role,results,supplies,requirements)
    result.update(passive_moisture_zones=passive_results,moisture_network_audit=dict(method=METHOD,
        implementation_sha256=IMPLEMENTATION_SHA256,
        topology_sha256=topology_sha(case),source_basis=_raw(c.moisture_network.source_basis),
        hourly=audit,maximum_global_balance_residual_kg=max(abs(r['balance_residual_kg'])for r in audit),
        adjacent_donor='previous_hour_actual_water_content',all_previous_states_frozen=True,
        delayed_donor_reservoir_included=True,instantaneous_physical_interzone_cancellation_claimed=False,
        pressure_airflow=pressure_audit,
        pressure_mass_flow_explicitly_converted=bool(pressure_audit),
        shared_duct_or_recirculation_not_inferred=True,whole_PENB_accepted=False))
    if central_rows:
        result['central_device_audit']=dict(method=central.METHOD,groups=central_rows,
            one_shared_physical_budget_per_device=True,room_water_storage_not_merged=True,
            recirculation_or_duct_losses_inferred=False,whole_PENB_accepted=False)
        if any(g.recirculation is not None for g in central.groups(c)):
            result['central_device_audit'].update(method='source-owned-central-outdoor-or-recirculated-device-groups-v2',
                methods_by_physical_device_id={g.physical_device_id:g.method for g in central.groups(c)},
                explicitly_sourced_recirculation_used=True)
            from . import penb_active_recirculation_main,penb_recirculation_design,penb_recirculation_water,penb_ahu_recirculation
            result['recirculation_implementation_sha256']=hashlib.sha256(b''.join(Path(m.__file__).read_bytes()for m in
                [penb_active_recirculation_main,penb_recirculation_design,penb_recirculation_water,penb_ahu_recirculation])).hexdigest()
    result['all_requested_states_met']=result['all_requested_states_met']and not any(r['unmet_hours']for r in passive_results.values())
    return result
