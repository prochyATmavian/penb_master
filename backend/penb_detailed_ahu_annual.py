"""Source-owned9504-step detailed AHU producer and genuine native room ports.

The source book is unit-owned; room state is not a duplicate AHU/nameplate.
All baseline/natural outdoor streams remain independently represented.
This producer still needs the ordinary outer native/service fixed point.
"""
import calendar,hashlib,math
from pathlib import Path
from copy import deepcopy
from . import epb_building
from . import penb_detailed_ahu_models as models
from . import penb_detailed_ahu_core as core
from . import penb_humidity_path as moisture
from . import penb_pressure_airflow as pressure
from . import penb_duct_native as duct_native
from .penb_active_ahu_models import BoundActiveSupply,YEAR,WARMUP,digest,climate_signature,background_airflow
from .penb_active_moisture_network import topology_sha

FILES=['penb_vzt_reference_partition.py','penb_steam_room_loss.py','penb_rotary_preheat_control.py','penb_m5_prescribed_energy.py','penb_detailed_ahu_models.py','penb_ahu_flow_control.py','penb_ahu_envelope_leakage.py','penb_ahu_generation_loss.py','penb_ahu_fan_products.py','penb_ground_air_preheat.py','penb_detailed_heat_recovery.py','penb_other_heat_recovery.py','penb_other_control_curve.py','penb_rotary_heat_recovery.py','penb_liquid_loop_recovery.py','penb_ahu_temperature_control.py','penb_ahu_frost_preheat.py','penb_steam_carrier.py','penb_detailed_ahu_core.py','penb_detailed_ahu_annual.py','penb_active_ahu_models.py','penb_room_water_balance.py',
    'penb_unit_treatment.py','penb_recovery_flow_correction.py','penb_supply_fan_position.py','penb_extract_adiabatic.py','penb_m5_coil_boundary.py','penb_coil_source_models.py','penb_active_ahu_annual.py','penb_humidity_path.py',
    'penb_steam_humidity.py','penb_active_recirculation_main.py','penb_duct_leakage_flow.py','penb_duct_native.py',
    'penb_pressure_airflow.py','penb_ventilation_fans.py','penb_czech.py']
FILES.append('penb_prescribed_recirculation.py')
IMPLEMENTATION_SHA256=hashlib.sha256(b''.join((Path(__file__).parent/f).read_bytes()for f in FILES)).hexdigest()


def natural_flow(room, service, k):
    typical = 0. if service['mechanical_ventilation'] else service['outdoor_flow_m3_h'][k]
    extra = room.additional_balanced_natural_ventilation
    return typical+(extra.flow_m3_h[k] if extra else 0.)


def reference_heating_review(profile, unit_rows, rho):
    """Check the selected design's sensible heating transfer at its recovery core."""
    review={}
    for device in profile.devices:
        design=device.reference_recovery_design
        if design is None:
            continue
        available=[]
        recovered=[]
        for hour in unit_rows[device.physical_device_id]:
            recovery=hour.get('heat_recovery')
            capacity=rho*hour['actual_unit_supply_m3_h']*moisture.AHU_AIR_CAPACITY_KWH_KG_K
            if recovery is None or not capacity or not hour['actual_unit_extract_m3_h']:
                continue
            transfer=recovery['signed_recovered_sensible_heat_kwh']
            if device.recovery_flow_correction is not None and device.recovery_flow_correction.recirculation is not None:
                quantity=recovery['prescribed_energy77']
                capacity*=quantity['actual_outdoor_factor38']
                transfer=quantity['signed_recovered_sensible_heat_kwh']
                if not capacity:continue
            upstream=recovery['selected_upstream_temperature_c']-transfer/capacity
            available.append(capacity*max(0.,recovery['extract_before_recovery_temperature_c']-upstream))
            recovered.append(max(0.,transfer))
        potential=math.fsum(available)
        useful=math.fsum(recovered)
        effective=useful/potential if potential>1e-9 else None
        expected=design.annual_heating_efficiency
        review[device.physical_device_id]=dict(source_basis=design.source_basis.model_dump(mode='json'),
            declared_annual_heating_efficiency=expected, effective_positive_sensible_fraction=effective,
            positive_sensible_opportunity_kwh=potential,positive_sensible_transfer_kwh=useful,
            applied_to_existing_hourly_result_only=True,coefficient_applied_a_second_time=False,
            matches_declared_heating_fraction=(expected is None or (useful<=1e-9 if effective is None
                else math.isclose(effective,expected,rel_tol=0.,abs_tol=1e-4))))
    return review


def validate_origin(profile,case,services):
    rooms={z.zone_id:z for z in profile.zones};native={z.id:z for z in case.zones};meta=services.get('zones',{})
    if set(rooms)!=set(native)or set(meta)!=set(native):raise ValueError('Podrobná vzduchová/vodní síť musí přesně pokrýt všechny skutečné místnosti.')
    if case.directed_airflow is not None or any(x.flow_m3_h for x in case.air_links):raise ValueError('Tato zdrojová tlaková síť nepředstírá neznámé mezimístnostní tlakové cesty.')
    for zid,z in rooms.items():
        n=native[zid];m=meta[zid]
        if n.pressure_infiltration is None:raise ValueError('Každá skutečná místnost potřebuje vlastní doložený nativní tlakový okraj.')
        env=n.pressure_infiltration.envelope
        altitude=env.altitude_density.altitude_m if env.altitude_density is not None else 0.
        if z.site_altitude_m!=altitude or not math.isclose(pressure.reference_density(env),moisture._density(z.site_altitude_m,293.),rel_tol=0.,abs_tol=1e-12):
            raise ValueError('Skutečný pokojový a tlakový objemový okraj nemají shodnou zdrojovou hustotu a výšku.')
        if not math.isclose(z.air_volume_m3,env.air_volume_m3,rel_tol=1e-12,abs_tol=1e-12)or not math.isclose(z.air_volume_m3,m.get('volume_m3',-1),rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('Zdrojová vodní akumulace, tlak a skutečná provozní místnost nemají stejný objem.')
        if len(m.get('mechanical_flow_m3_h',[]))!=YEAR or len(m.get('outdoor_flow_m3_h',[]))!=YEAR:
            raise ValueError('Skutečné normové větrací požadavky potřebují vlastní8760hodinové řady.')
        if type(m.get('mechanical_ventilation'))is not bool:raise ValueError('Příjem netěsnosti není automaticky navržené nucené větrání.')
        for key in ('mechanical_flow_m3_h','outdoor_flow_m3_h'):
            if any(type(q)not in (int,float)or not math.isfinite(q)or q<0 for q in m[key]):raise ValueError('Normové požadované venkovní průtoky musí být nezáporná konečná čísla.')
        if m['mechanical_ventilation']:
            if m['mechanical_flow_m3_h']!=m['outdoor_flow_m3_h']:raise ValueError('Vybraná podrobná jednotka potřebuje původní plně venkovní normový mechanický požadavek bez skryté recirkulace.')
        elif any(m['mechanical_flow_m3_h']):raise ValueError('Pasivní místnost nesmí skrývat nenulový navržený mechanický požadavek.')
        terminals=[t for d in profile.devices for t in d.network.terminals if t.served_thermal_zone_id==zid]
        terminal_flows=(math.fsum(t.requested_supply_flow_m3_h[k] for t in terminals) for k in range(YEAR))
        prescribed=[d for d in profile.devices if d.recovery_flow_correction is not None and d.recovery_flow_correction.recirculation is not None]
        if prescribed and not any(d.recirculation is not None for d in profile.devices):
            values=[];prescribed_ids={d.physical_device_id for d in prescribed}
            for d in profile.devices:
                if d.physical_device_id not in prescribed_ids:
                    values.extend(t.requested_supply_flow_m3_h for t in d.network.terminals if t.served_thermal_zone_id==zid)
                    continue
                for branch in d.recovery_flow_correction.recirculation.branches:
                    recipients={t.served_thermal_zone_id for t in d.network.terminals if t.ventilation_zone_id==branch.ventilation_zone_id}
                    if len(recipients)!=1:raise ValueError('Předpis35 potřebuje jednoznačný tepelný příjem požadavku každé větrací zóny.')
                    if zid in recipients:values.append(branch.required_outdoor_m3_h)
            required=[math.fsum(models.at(v,k)for v in values)for k in range(YEAR)]
            if any(not math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-10)for a,b in zip(required,m['mechanical_flow_m3_h'])):
                raise ValueError('Venkovní požadavky35 nejsou shodné s původním M5-5 zadáním stejné role a místnosti.')
        elif any(d.recirculation is not None for d in profile.devices):
            if any(total+1e-10<q or (not m['mechanical_ventilation'] and total)
                    for total,q in zip(terminal_flows,m['mechanical_flow_m3_h'],strict=True)):
                raise ValueError('Celkový požadavek terminálů s recirkulací musí pokrýt požadavek venkovního přívodu skutečné větrané zóny.')
        elif any(not math.isclose(total,q,rel_tol=1e-12,abs_tol=1e-12)
                for total,q in zip(terminal_flows,m['mechanical_flow_m3_h'],strict=True)):
            raise ValueError('Součet původních terminálových požadavků všech jednotek musí přesně odpovídat navrženému mechanickému větrání místnosti; únik nenahrazuje projektový terminál.')
        inf=m.get('infiltration_flow_m3_h')
        if isinstance(inf,bool)or not isinstance(inf,(int,float))or not math.isfinite(inf)or inf<0:raise ValueError('Samostatné nepokryté venkovní pozadí potřebuje svůj zdrojový průtok.')
        for k,bg in enumerate(z.balanced_outdoor_background_m3_h):
            expected=inf+natural_flow(z,m,k)
            if not math.isclose(bg,expected,rel_tol=1e-12,abs_tol=1e-12):raise ValueError('Podrobná jednotka nesmí vynechat nebo přidat nezávislé původní přirozené větrání/infiltraci.')
    for d in profile.devices:
        if d.normative_generation_loss is not None and d.normative_generation_loss.location=='COND'and native[d.normative_generation_loss.recipient_thermal_zone_id].unconditioned:
            raise ValueError('Rovnice85a/86a nesmí vydávat nevytápěný prostor za příjemce COND.')
    designed={t.served_thermal_zone_id for d in profile.devices for t in d.network.terminals}
    if any(zid not in designed and m['mechanical_ventilation']and any(m['mechanical_flow_m3_h'])for zid,m in meta.items()):
        raise ValueError('Původní skutečné nucené větrání nemá žádnou zdrojově deklarovanou fyzickou jednotku/terminál.')


def normalize_base(case,profile,services):
    """Numerical initial guess, preserving required flows and true background."""
    validate_origin(profile,case,services);raw=case.model_dump(mode='json');rooms={z.zone_id:z for z in profile.zones}
    for z in raw['zones']:
        p=rooms[z['id']]
        if z.get('ground_source_packages') is not None:
            z.pop('active_ahu_supply', None)
            from .penb_active_ahu_models import ground_airflow_seed
            z['active_ground_airflow_seed'] = ground_airflow_seed(profile, [
                float(mechanical+background) for mechanical,background in zip(
                    services['zones'][z['id']]['mechanical_flow_m3_h'],p.balanced_outdoor_background_m3_h)])
            continue
        for key in ('ventilation_heat_recovery','reference_ventilation_recovery','ventilation_supply_profile','passive_balanced_heat_recovery','active_ahu_supply'):z[key]=None
        for n,h in enumerate(z['hours']):
            k=(n-WARMUP)%YEAR
            h['airflow_m3_h']=services['zones'][z['id']]['mechanical_flow_m3_h'][k]+p.balanced_outdoor_background_m3_h[k]
            h['mechanical_airflow_m3_h']=h['reference_ventilation_airflow_m3_h']=0.
    return epb_building.Building.model_validate(raw)


def _validate_current(c,case,thermal,services,role,prepared,origin_sha,reporting_thermal_cuts=None):
    validate_origin(c,case,services)
    if c.role!=role:raise ValueError('Podrobná zdrojová VZT patří jiné serverově zvolené roli.')
    actual=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if reporting_thermal_cuts is not None and role!='actual':
        raise ValueError('Podrobný přepočet předchlazení vyžaduje hodnocenou jednotku VZT.')
    from . import penb_boundary_intervention
    expected=penb_boundary_intervention.result_input(case,thermal,reporting_thermal_cuts)
    if c.physical_input_sha256!=actual or thermal.get('input_sha256')!=expected:raise ValueError('Podrobná VZT potřebuje přesný současný tepelný vstup a výsledek.')
    engine,sha=epb_building.result_implementation(case)
    if thermal.get('engine')!=engine or thermal.get('implementation_sha256')!=sha:raise ValueError('Tepelné pole musí pocházet ze současného nativního řešiče.')
    if c.services_sha256!=digest(services):raise ValueError('Skutečné provozní zdrojové operandy byly změněné.')
    if thermal.get('hours_calculated')!=YEAR or thermal.get('warmup_hours')!=WARMUP or len(thermal.get('hourly',[]))!=YEAR:raise ValueError('Podrobná VZT potřebuje8760 nativních hodin a744hodinový opakovaný rozběh.')
    expected=[(m,h)for m in range(1,13)for _ in range(calendar.monthrange(2001,m)[1])for h in range(1,25)]
    first=case.zones[0]
    for z in case.zones:
        p=prepared.rooms[z.id]
        if len(z.hours)!=YEAR+WARMUP or [(h.month,h.hour_ending)for h in z.hours[WARMUP:]]!=expected:
            raise ValueError('Chybí přesný místní8760hodinový kalendář bez letního času.')
        if any(a.model_dump(mode='python')!=b.model_dump(mode='python')for a,b in zip(z.hours[:WARMUP],z.hours[-WARMUP:])):
            raise ValueError('Rozběh musí opakovat posledních744 skutečných hodin stejného vstupu.')
        original_ventilation = z.active_ground_airflow_seed is None
        for k,(h,other)in enumerate(zip(z.hours[WARMUP:],first.hours[WARMUP:])):
            if h.temperature_c!=other.temperature_c or h.wind_speed_m_s!=other.wind_speed_m_s:raise ValueError('Jedna společná lokalita musí mít společné současné počasí, nikoli jiné klima pro různé jednotky.')
            if original_ventilation and (h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h):raise ValueError('Vedle nového skutečného vzduchového portu nesmí zůstat druhá mechanická/referenční větev.')
            if original_ventilation and any(getattr(z,key)is not None for key in ('ventilation_heat_recovery','reference_ventilation_recovery','ventilation_supply_profile','passive_balanced_heat_recovery')):
                raise ValueError('Původní pasivní/referenční násobitel musí být před novou jednotkou zdrojově normalizován.')
            port=z.active_ahu_supply
            if port is None:flow=services['zones'][z.id]['mechanical_flow_m3_h'][k]
            else:
                d=port.duct_pressure_airflow
                if (d is None or d.hourly_flow_recipe_sha256!=prepared.flow_recipe_sha or port.source_profile_sha256!=origin_sha
                        or d.actual_room_supply_reference_m3_h[k]!=prepared.supply[z.id][k]or d.actual_room_extract_reference_m3_h[k]!=prepared.extract[z.id][k]):
                    raise ValueError('Nejnovější skutečný nativní přívod/odvod nepatří vlastnímu podrobnému zdrojovému receptu.')
                flow=prepared.supply[z.id][k]
            if not math.isclose(background_airflow(z,h,k+WARMUP),flow+p.balanced_outdoor_background_m3_h[k],rel_tol=1e-12,abs_tol=1e-12):raise ValueError('Nativní přívod mění skutečný proud nebo nezávislé venkovní pozadí.')
            row=thermal['hourly'][k].get('zones',{}).get(z.id,{})
            if not isinstance(row.get('air_temperature_c'),(int,float))or not math.isfinite(row['air_temperature_c']):raise ValueError('Skutečné pole ztratilo současnou teplotu místnosti.')


def calculate(value,*,case,thermal,services,role,source_origin_profile_sha256=None,reporting_thermal_cuts=None,local_humidity=None):
    c=models.AnnualDetailedAHU.model_validate_json(value.model_dump_json())if isinstance(value,models.AnnualDetailedAHU)else models.AnnualDetailedAHU.model_validate(value)
    effective_sha=digest(c.model_dump(mode='json'));origin_sha=source_origin_profile_sha256 or effective_sha
    if len(origin_sha)!=64 or any(v not in '0123456789abcdef'for v in origin_sha):raise ValueError('Původní zdrojový otisk musí být platný SHA256.')
    validate_origin(c,case,services)
    if c.role!=role:raise ValueError('Podrobná zdrojová VZT patří jiné serverově zvolené roli.')
    prepared=core.Prepared(c,case)
    _validate_current(c,case,thermal,services,role,prepared,origin_sha,reporting_thermal_cuts)
    previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in c.zones};records={z.zone_id:[]for z in c.zones}
    unit_rows={d.physical_device_id:[]for d in c.devices};water=[];post_warmup={};unmet_fresh={z.zone_id:[]for z in c.zones}
    for n in range(YEAR+WARMUP):
        k=(n-WARMUP)%YEAR;weather=case.zones[0].hours[n]
        temperatures={z.zone_id:thermal['hourly'][k]['zones'][z.zone_id]['air_temperature_c']for z in c.zones}
        result=core.hour(prepared,k=k,temperatures=temperatures,previous=previous,weather=weather,
            local_humidity={zid:hours[k] for zid,hours in (local_humidity or {}).items()})
        following={z:a['actual_humidity_ratio_kg_kg']for z,a in result['rooms'].items()}
        if n==WARMUP-1:post_warmup=dict(following)
        if n>=WARMUP:
            water.append(dict(hour_of_year=k+1,**result['water']))
            for ident,u in result['units'].items():
                u['humidity_control']=result['humidity_controls'].get(ident);u['air_distribution']=result['device_air_books'][ident]
                unit_rows[ident].append(u)
            for zid,a in result['rooms'].items():
                owned=[u for ident,u in result['units'].items()if prepared.units[ident].equipment_owner_room_id==zid]
                incoming = {}
                for ident,unit in result['units'].items():
                    flow = prepared.room_unit_supply(ident,k,zid)
                    if flow:
                        recovery = unit.get('heat_recovery') or {}
                        incoming[ident] = dict(flow_m3_h=flow,
                            numeric_supply_temperature_c=unit['numeric_supply_temperature_c'],
                            served_heating_kwh=unit['served_heating_kwh'],served_cooling_kwh=unit['served_cooling_kwh'],
                            generated_humidifier_water_kg=unit['generated_humidifier_water_kg'],
                            frost_preheater_kwh=recovery.get('frost_preheater_electricity90_kwh',0.))
                fields=['requested_heating_kwh','served_heating_kwh','requested_cooling_kwh','served_cooling_kwh','steam_electricity_kwh',
                    'humidifier_pump_electricity_kwh','auxiliary_ventilation_electricity_kwh','coil_unallocated_reheat_kwh']
                row={key:math.fsum(u.get(key,0.)for u in owned)for key in fields}
                row.update(hour_of_year=k+1,month=weather.month,hour_ending=weather.hour_ending,operation='active'if prepared.supply[zid][k]else 'no_supply_stream',
                    supply_temperature_c=a['actual_supply_temperature_c'],supply_humidity_ratio_kg_kg=a['actual_supply_humidity_ratio_kg_kg'],
                    coil_useful_heat_by_service_kwh={s:math.fsum(u['coil_useful_heat_by_service_kwh'][s]for u in owned)for s in ('heating','humidity')},
                    coil_cooling_by_service_kwh={s:math.fsum(u['coil_cooling_by_service_kwh'][s]for u in owned)for s in ('cooling','humidity')},
                    unmet_heating_kwh=math.fsum(max(u.get('requested_heating_kwh',0.)-u['served_heating_kwh'],0.)for u in owned),
                    unmet_cooling_kwh=math.fsum(u.get('cooling_request_details',{}).get('unmet_cooling_kwh',0.)for u in owned),
                    unmet_humidification_water_kg=math.fsum(u['unmet_humidification_water_kg']for u in owned),
                    actual_zone=a,purpose_allocation_accepted=all(u.get('purpose_allocation_accepted',True)for u in owned),
                    incoming_device_air_treatment=incoming,
                    natural_background_flow_m3_h=natural_flow(prepared.rooms[zid],services['zones'][zid],k),
                    energy_owner_device_ids=[u['physical_device_id']for u in owned],coil_energy_is_pre_distribution_source_allocation_not_added_room_heat=True,
                    actual_fresh_flow_m3_h=a['actual_fresh_flow_m3_h'],actual_extract_flow_m3_h=prepared.extract[zid][k],
                    **({key:a[key] for key in ('actual_total_supply_flow_m3_h','actual_recirculated_flow_m3_h')}
                        if 'actual_recirculated_flow_m3_h' in a else {}),
                    **(dict(additional_room_convective_gain_w=prepared.rooms[zid].additional_room_convective_gain_w[k]+a['normative_unit_recoverable_convective_heat_w'],
                        unit_generation_feedback_coefficient_w_k=a['unit_generation_feedback_coefficient_w_k'],
                        unit_generation_reference_room_temperature_c=a['unit_generation_reference_room_temperature_c'])
                        if 'normative_unit_recoverable_convective_heat_w'in a else {}))
                records[zid].append(row)
                if a.get('prescribed_fresh_air_equivalent_M5_m3_h',a['physical_fresh_air_equivalent_M5_m3_h'])+1e-9<services['zones'][zid]['outdoor_flow_m3_h'][k]:unmet_fresh[zid].append(k+1)
        previous=following
    zones={};supplies={};requirements=[];fan_book={z.zone_id:[0.]*YEAR for z in c.zones}
    for ident,rows in unit_rows.items():
        owner=prepared.units[ident].equipment_owner_room_id
        for k,u in enumerate(rows):fan_book[owner][k]+=u['total_fan_electricity_kwh']
        for reason in sorted({r for u in rows for r in u['requirements']}):
            requirements.append(dict(physical_device_id=ident,requirement=reason,scope='calculation',hours=[u['hour_of_year']for u in rows if reason in u['requirements']]))
    for z in c.zones:
        rows=records[z.zone_id];fields=['requested_heating_kwh','served_heating_kwh','requested_cooling_kwh','served_cooling_kwh','steam_electricity_kwh',
            'humidifier_pump_electricity_kwh','auxiliary_ventilation_electricity_kwh','coil_unallocated_reheat_kwh','unmet_heating_kwh','unmet_cooling_kwh','unmet_humidification_water_kg']
        totals={key:math.fsum(h[key]for h in rows)for key in fields}
        for key,uses in [('coil_useful_heat_by_service_kwh',('heating','humidity')),('coil_cooling_by_service_kwh',('cooling','humidity'))]:totals[key]={u:math.fsum(h[key][u]for h in rows)for u in uses}
        totals['maximum_water_balance_residual_kg']=max(abs(h['actual_zone']['water_balance_residual_kg'])for h in rows)
        unmet=[h['hour_of_year']for h in rows if h['unmet_heating_kwh']>1e-8 or h['unmet_cooling_kwh']>1e-8 or h['unmet_humidification_water_kg']>1e-8 or h['actual_zone']['below_minimum']or h['actual_zone']['above_maximum']]
        unresolved=sorted({r for h in rows for r in h['actual_zone']['unresolved_requirements']})
        if unmet:unresolved.append('capacity_or_humidity_target_not_met')
        if unmet_fresh[z.zone_id]:unresolved.append('source_required_outdoor_ventilation_not_attained')
        if totals['coil_unallocated_reheat_kwh']>1e-8:unresolved.append('dehumidification_reheat_end_use_source_required')
        requirements.extend(dict(zone_id=z.zone_id,requirement=r,scope='calculation')for r in unresolved)
        zones[z.zone_id]=dict(hourly=rows,annual=totals,warmup_hours=WARMUP,moisture_steps=YEAR+WARMUP,
            initial_humidity_ratio=z.initial_humidity_ratio_kg_kg,post_warmup_humidity_ratio=post_warmup[z.zone_id],
            final_humidity_ratio=previous[z.zone_id],unmet_hours=unmet,unmet_outdoor_flow_hours=unmet_fresh[z.zone_id],requirements=unresolved,
            room_state_does_not_duplicate_physical_device=True,physical_unit_energy_owner_ids=[d.physical_device_id for d in c.devices if d.equipment_owner_room_id==z.zone_id])
        if z.zone_id in prepared.connected:
            climate_sha=climate_signature(prepared.native[z.zone_id].hours[WARMUP:])
            d=duct_native.Bound(method=duct_native.METHOD,source_basis=c.source_basis,role=role,zone_id=z.zone_id,
                physical_network_id=c.system_id,climate_sha256=climate_sha,source_profile_sha256=origin_sha,
                hourly_flow_recipe_sha256=prepared.flow_recipe_sha,source_flow_boundary='M5_Table27_common_reference_volume_and_density',
                site_altitude_m=z.site_altitude_m,reference_density_kg_m3=prepared.rho,
                actual_room_supply_reference_m3_h=prepared.supply[z.zone_id],actual_room_extract_reference_m3_h=prepared.extract[z.zone_id])
            arrivals = [row['incoming_device_air_treatment'] for row in rows]
            devices = sorted({ident for hour in arrivals for ident in hour})
            individual = {ident:dict(
                flow_m3_h=[hour[ident]['flow_m3_h'] if ident in hour else 0. for hour in arrivals],
                temperature_c=[hour[ident]['numeric_supply_temperature_c'] if ident in hour else 0. for hour in arrivals])
                for ident in devices}
            supplies[z.zone_id]=BoundActiveSupply(method='freshly-calculated-active-AHU-signed-supply-v1',source_basis=z.source_basis,
                thermal_iteration_basis=z.initialization_basis,role=role,zone_id=z.zone_id,climate_sha256=climate_sha,
                source_profile_sha256=origin_sha,upstream_result_sha256=digest(zones[z.zone_id]),calendar=c.calendar,warmup=c.warmup,
                supply_temperature_c=[h['supply_temperature_c']for h in rows],eligible_flow_m3_h=prepared.supply[z.zone_id],
                unrecovered_flow_m3_h=z.balanced_outdoor_background_m3_h,additional_room_convective_gain_w=[h.get('additional_room_convective_gain_w',z.additional_room_convective_gain_w[k])for k,h in enumerate(rows)],
                fan_energy_accounting='existing_ventilation_ledger_once',active_treatment=True,
                moisture_network_sha256=topology_sha(case),duct_pressure_airflow=d,device_supply=individual,
                **(dict(convective_heat_feedback=dict(method='source-derived-signed-unit-M2-own-temperature-affine-feedback-v1',source_basis=c.source_basis,
                    coefficient_w_k=[h['unit_generation_feedback_coefficient_w_k']for h in rows],
                    reference_room_temperature_c=[h['unit_generation_reference_room_temperature_c']for h in rows]))
                    if any(z.zone_id in unit.normative_generation_loss.room_ids()for unit in c.devices if unit.normative_generation_loss is not None)else {}))
    return dict(method=models.METHOD,implementation_sha256=IMPLEMENTATION_SHA256,role=role,system_id=c.system_id,
        physical_input_sha256=c.physical_input_sha256,services_sha256=c.services_sha256,period_id=c.period_id,source_profile_sha256=origin_sha,
        effective_profile_sha256=effective_sha,thermal_hourly_sha256=digest(thermal['hourly']),calendar=c.calendar,hours=YEAR,warmup_hours=WARMUP,
        zones=zones,bound_supply_by_zone=supplies,requirements=requirements,all_requested_states_met=not requirements,
        thermal_and_carrier_ports_complete=not requirements,detailed_device_records=unit_rows,
        **(dict(detailed_reference_recovery_audit=reference_heating_review(c,unit_rows,prepared.rho))
            if any(d.reference_recovery_design is not None for d in c.devices) else {}),
        fan_electricity_by_zone_kwh=fan_book,fan_electricity_owner='one_physical_device_supply_extract_budget_before_room_allocation',
        moisture_network_audit=dict(hourly=water,maximum_global_balance_residual_kg=max(abs(h['global_balance_residual_kg'])for h in water),
            source_declared_balanced_background_retained=True,passive_rooms_not_installed_AHUs=True,all_previous_states_frozen=True),
        connected_native_room_ids=sorted(prepared.connected),flow_recipe_sha256=prepared.flow_recipe_sha,
        thermal_coupling='caller_must_iterate_actual_native_temperature_and_these_attained_supply_ports',
        heating_cooling_carrier_energy_calculated=False,full_PENB_accepted=False,can_issue=False)
