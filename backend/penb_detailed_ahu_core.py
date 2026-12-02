"""One actual detailed AHU hour across genuine rooms and source devices.

Networks can overlap through real rooms. Their dry masses are added before
pressure is solved; each device is predicted once at its own complete flow.
Explicit balanced outdoor background keeps its ISO reference convention.
The source-declared humidity sequence acts on the remaining actual room
need after all units' temperature-control baselines; no priority is guessed.
"""
import math
from copy import deepcopy
from . import penb_humidity_path as moisture
from . import penb_duct_leakage_flow as ducts
from . import penb_pressure_airflow as pressure
from . import penb_unit_treatment as treatment
from . import penb_room_water_balance as room_water
from . import penb_detailed_ahu_models as models
from . import penb_ahu_flow_control as flow_control
from . import penb_ahu_envelope_leakage as casing
from . import penb_ahu_generation_loss as generation_loss
from . import penb_ahu_fan_products as fan_products
from . import penb_ground_air_preheat as ground_preheat
from . import penb_detailed_heat_recovery as recovery
from . import penb_rotary_heat_recovery as rotary
from . import penb_other_heat_recovery as other_recovery
from . import penb_liquid_loop_recovery as liquid_loop
from . import penb_ahu_temperature_control as temperature_control
from . import penb_supply_fan_position as supply_fan_position
from . import penb_recovery_flow_correction as recovery_correction
from . import penb_m5_prescribed_energy as prescribed
from .penb_active_ahu_models import digest
from .penb_ventilation_fans import per_fan_power_w
from . import penb_steam_room_loss as steam_room_loss


class Prepared:
    def __init__(self,profile,case):
        self.profile=profile;self.rooms={z.zone_id:z for z in profile.zones};self.units={d.physical_device_id:d for d in profile.devices}
        self.native={z.id:z for z in case.zones};alt=profile.zones[0].site_altitude_m
        self.rho=moisture._density(alt,293.);self.iso_rho=moisture._density(alt,288.)
        self.pressure={zid:pressure.solver(z.pressure_infiltration.envelope)for zid,z in self.native.items()}
        self.pressure_cache={zid:{}for zid in self.rooms};self.books={};self.operating_controls={};self.casings={}
        recipe=[d.network.model_dump(mode='json')for d in profile.devices]
        if any(d.external_casing_leakage is not None for d in profile.devices):recipe.append({d.physical_device_id:d.external_casing_leakage.model_dump(mode='json')for d in profile.devices if d.external_casing_leakage is not None})
        if any(d.normative_generation_loss is not None for d in profile.devices):recipe.append({d.physical_device_id:d.normative_generation_loss.model_dump(mode='json')for d in profile.devices if d.normative_generation_loss is not None})
        self.flow_recipe_sha=digest(recipe)
        self.supply={z:[0.]*8760 for z in self.rooms};self.extract={z:[0.]*8760 for z in self.rooms}
        self.connected=set();self.designed=set()
        for d in profile.devices:
            network=d.network;cache={};year=[]
            if network.operating_flow_control is not None:self.operating_controls[d.physical_device_id]=[]
            self.connected.update(network.room_ids());self.designed.update(t.served_thermal_zone_id for t in network.terminals)
            if d.steam_generation is not None and d.steam_generation.room_loss is not None:
                self.connected.add(d.steam_generation.room_loss.recipient_thermal_zone_id)
            for k in range(8760):
                signature=(network.actual_supply_duct_inlet_m3_h[k],network.actual_extract_duct_outlet_m3_h[k],tuple(
                    (t.requested_supply_flow_m3_h[k],t.requested_extract_M5_signed_m3_h[k],models.at(t.supply_leakage_factor,k),models.at(t.extract_leakage_factor,k),
                     tuple(models.at(p.leakage_factor_part,k)for p in t.supply_leak_locations),tuple(models.at(p.leakage_factor_part,k)for p in t.extract_leak_locations))for t in network.terminals))
                distributions=[network.zero_request_supply_branch_distribution,network.zero_request_extract_branch_distribution]
                if any(p is not None for p in distributions):
                    signature+=(tuple(None if p is None else tuple((ident,models.at(v,k))for ident,v in sorted(p.shares_by_physical_terminal_id.items()))for p in distributions),)
                if signature not in cache:
                    book=ducts.calculate(models.flow_request(d,role=profile.role,k=k,altitude=alt));book.pop('input')
                    cache[signature]=book
                book=cache[signature];year.append(book)
                if network.operating_flow_control is not None:
                    self.operating_controls[d.physical_device_id].append(flow_control.interval(network.operating_flow_control,hour=k,
                        requested_supply_m3_h=book['requested_supply_duct_inlet_m3_h'],requested_extract_m3_h=book['requested_extract_duct_outlet_m3_h']))
                for zid,row in book['rooms'].items():
                    self.supply[zid][k]+=math.fsum([row['terminal_supply_m3_h'],row['supply_leak_into_room_m3_h']])
                    self.extract[zid][k]+=math.fsum([row['terminal_extract_m3_h'],row['extract_leak_from_room_m3_h']])
            self.books[d.physical_device_id]=year
            if d.normative_generation_loss is not None:self.connected.update(d.normative_generation_loss.room_ids())
            if d.external_casing_leakage is not None:
                source=d.external_casing_leakage;cache={};rows=[];self.connected.update(source.room_ids())
                for k in range(8760):
                    key=(network.actual_supply_duct_inlet_m3_h[k],network.actual_extract_duct_outlet_m3_h[k],
                        casing.at(source.supply_casing_correction,k),casing.at(source.extract_casing_correction,k),
                        tuple(casing.at(p.fraction_of_actual_casing_leak,k)for p in [*source.supply_paths,*source.extract_paths]))
                    if key not in cache:cache[key]=casing.hour(source,k=k,distribution_supply_m3_h=key[0],distribution_extract_m3_h=key[1])
                    book=cache[key];rows.append(book)
                    for side,values in [('supply',self.supply),('extract',self.extract)]:
                        for path in book[side+'_paths']:
                            if path['thermal_zone_id']is not None:values[path['thermal_zone_id']][k]+=path['actual_reference_flow_m3_h']
                self.casings[d.physical_device_id]=rows
        self.connected.update(z.zone_id for z in profile.zones if any(z.additional_room_convective_gain_w))
        self.ground_climates={d.physical_device_id:ground_preheat.climate(d.ground_air_preheater,case.zones[0].hours[744:])for d in profile.devices if d.ground_air_preheater is not None}

    def room_unit_supply(self,device,k,zid):
        row=self.books[device][k]['rooms'].get(zid)
        q=0. if row is None else math.fsum([row['terminal_supply_m3_h'],row['supply_leak_into_room_m3_h']])
        if device in self.casings:q+=math.fsum(p['actual_reference_flow_m3_h']for p in self.casings[device][k]['supply_paths']if p['thermal_zone_id']==zid)
        return q

    def unit_flow(self,device,k,side):
        if device in self.casings:return self.casings[device][k][side+'_fan_reference_m3_h']
        unit=self.units[device];n=unit.network
        q=n.actual_supply_duct_inlet_m3_h[k]if side=='supply'else n.actual_extract_duct_outlet_m3_h[k]
        if unit.normative_generation_loss is not None:q*=models.at(getattr(unit.normative_generation_loss,side+'_casing_correction'),k)
        if unit.recovery_flow_correction is not None:q*=recovery_correction.factors(unit.recovery_flow_correction,k)[side+'_multiplier'+('25'if side=='supply'else '26')]
        return q

    def pressures(self,k,temperatures,weather):
        result={}
        for zid,z in self.rooms.items():
            native=self.native[zid];wind=weather.wind_speed_m_s*native.pressure_infiltration.wind_speed_multiplier
            key=(weather.temperature_c,temperatures[zid],wind,self.supply[zid][k],self.extract[zid][k])
            if key not in self.pressure_cache[zid]:
                self.pressure_cache[zid][key]=self.pressure[zid](pressure.Hour(outdoor_c=weather.temperature_c,indoor_c=temperatures[zid],
                    site_wind_m_s=wind,other_supply_reference_m3_h=self.supply[zid][k],other_extract_reference_m3_h=self.extract[zid][k]))
            result[zid]=self.pressure_cache[zid][key]
        return result


def _recovery_return(prepared,d,k,weather,xe,temperatures,previous):
    """Actual same ducts/casing return; no virtual room or year profile."""
    book=prepared.books[d.physical_device_id][k]
    outside=book.get('outside_extract_total_intake_m3_h',book['outside_extract_duct_intake_m3_h'])
    temperatures_q=[];water_q=[]
    for zid,row in book['rooms'].items():
        q=row['terminal_extract_m3_h']+row['extract_leak_from_room_m3_h']
        temperatures_q.append(q*temperatures[zid]);water_q.append(q*previous[zid])
    if d.physical_device_id in prepared.casings:
        for path in prepared.casings[d.physical_device_id][k]['extract_paths']:
            q=path['actual_reference_flow_m3_h'];zid=path['thermal_zone_id']
            if zid is None:outside+=q
            else:temperatures_q.append(q*temperatures[zid]);water_q.append(q*previous[zid])
    q=(d.network.actual_extract_duct_outlet_m3_h[k]if d.normative_generation_loss is not None or d.recovery_flow_correction is not None else prepared.unit_flow(d.physical_device_id,k,'extract'))
    return (math.fsum([*temperatures_q,outside*weather.temperature_c])/q,
        math.fsum([*water_q,outside*xe])/q)if q else (None,None)


def _recirculation_mix(prepared,d,k,weather,xe,temperatures,previous,*,supply,extract,upstream_target,
        fresh_temperature_c=None,fresh_x=None,extract_fan_kwh=0.,supply_fan_kwh=0.,fan_position=None,ground=None):
    returned=d.recirculation.return_reference_flow_m3_h[k]
    outdoor=supply-returned
    exhausted=extract-returned
    return_t,return_x=_recovery_return(prepared,d,k,weather,xe,temperatures,previous)
    outdoor_t=weather.temperature_c if fresh_temperature_c is None else fresh_temperature_c
    outdoor_x=xe if fresh_x is None else fresh_x
    return_fan_heat=0.
    if (d.recirculation.branch_components_basis is not None and d.heat_recovery is not None
            and d.recirculation.extract_fan_heat_boundary=='same_actual_extract_fan_before_return_split_heat_distributed_once'):
        return_fan_heat=extract_fan_kwh*d.heat_recovery.extract_upstream_fan_air_heat_fraction*returned/extract if extract else 0.
        if returned:return_t+=return_fan_heat/(prepared.rho*returned*moisture.AHU_AIR_CAPACITY_KWH_KG_K)
    recovered=None
    if d.has_recirculating_recovery():
        # The diverted return keeps its original state on the separate branch.
        exchanger = d.heat_recovery
        is_rotary = isinstance(exchanger, rotary.Source)
        rotary_preheat = is_rotary and exchanger.frost_protection.preheater is not None
        controlled = (exchanger.heat_recovery_control in ('controlled_bypass','controlled_liquid_loop')
            or d.has_recirculating_rotor_speed_control() or rotary_preheat)
        core_target = upstream_target
        if controlled and returned:
            # The controller targets the mixture; the exchanger acts on fresh air.
            core_target += returned / outdoor * (upstream_target - return_t)
        producer, extra = recovery.hour, {}
        if is_rotary:
            producer, extra = rotary.hour, dict(outdoor_x=xe)
        elif isinstance(exchanger, liquid_loop.Source):
            producer = liquid_loop.hour
        elif isinstance(exchanger, other_recovery.Source):
            producer = other_recovery.hour
        composed=d.recirculation.branch_components_basis is not None
        if composed:
            # ETA core receives its original pre-fan state: the producer adds
            # only the exhausted share of the same fan, not the returned share.
            fan_rise=extract_fan_kwh*exchanger.extract_upstream_fan_air_heat_fraction/(prepared.rho*extract*moisture.AHU_AIR_CAPACITY_KWH_KG_K)if extract else 0.
            producer_return=return_t-fan_rise
            if d.extract_adiabatic_cooling is not None:extra['extract_adiabatic_cooling']=d.extract_adiabatic_cooling
            if fan_position is not None and fan_position['upstream32_heat_kwh']:
                extra['upstream_supply_fan_air_heat_kwh']=fan_position['upstream32_heat_kwh']
            if ground is not None and exchanger.frost_protection.preheater is not None:
                extra['_ground_preheater_before_fan_temperature_c']=ground['selected_upstream_temperature_c']
        else:producer_return=return_t
        required_hr = core_target
        frost_request = None
        if rotary_preheat and outdoor and exhausted:
            # At the rotor cut the inlet is entirely fresh air. Compute full
            # capability before frost preheat without booking energy or water.
            full_efficiency = 0.
            if models.at(exchanger.rotor_operation_fraction,k):
                factors = recovery.operating_corrections(exchanger,supply_m3_h=outdoor,extract_m3_h=exhausted)
                rpm = exchanger.maximum_rotor_speed_rpm
                full_efficiency = (exchanger.nominal_temperature_effectiveness * factors['flow_ratio_correction41']
                    * factors['velocity_correction42'] * rotary.rotation_factor(exchanger.constants,rpm,rpm))
            frost_request = rotary.preheat_control.required34_all_outdoor(before_ODApreh_c=outdoor_t,
                extract_HR_inlet_c=return_t,full_effectiveness=full_efficiency,required_AHU_supply_c=core_target)
            required_hr = frost_request['required_HR_supply_temperature_c']
            extra['_owned_D2_full_capability'] = (frost_request['equation'] != '34e'
                and required_hr == frost_request['full_post_correction_capability_temperature_c'])
        recovered=producer(exchanger,k=k,outdoor_c=outdoor_t,before_temperature_c=outdoor_t,
            before_x=outdoor_x,return_temperature_c=producer_return,return_x=return_x,supply_m3_h=outdoor,extract_m3_h=exhausted,
            extract_fan_electricity_kwh=extract_fan_kwh*exhausted/extract if extract else 0.,rho_kg_m3=prepared.rho,
            cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K,required_upstream_c=required_hr,**extra)
        recovered.update(actual_core_supply_m3_h=outdoor,actual_core_extract_m3_h=exhausted)
        if controlled:
            recovered['required_core_supply_temperature_c'] = core_target
        if rotary_preheat:
            recovered['rotary_indirect_preheat_request34'] = dict(
                **(dict(required34=frost_request,request_boundary='printed34_on_fresh_branch_before_recirculation_mix')
                    if frost_request is not None else dict(no_two_sided_recovery_request=True)),
                full_capability_probe_is_not_second_water_or_energy=True,
                no_external_NOCTRL_temperature_request_invented=False)
        if d.heat_recovery_fan_pressure_allocation is not None:
            # Ownership receipt only: the two physical fan inputs stay in72.
            # The caller owns the complete existing fan72 ledger, even
            # without an optional explicit position receipt for DOWN_HR.
            recovered['fan_pressure_allocation89']=liquid_loop.fan_allocation(d.heat_recovery_fan_pressure_allocation,
                existing_fan_electricity_kwh=supply_fan_kwh+extract_fan_kwh)
        outdoor_t=recovered['selected_upstream_temperature_c']
        outdoor_x=recovered['selected_upstream_humidity_ratio_kg_kg']
    mixed_t,mixed_x=outdoor_t,outdoor_x
    if returned:
        fraction=returned/supply
        mixed_t+=fraction*(return_t-mixed_t)
        mixed_x+=fraction*(return_x-mixed_x)
    return dict(outdoor_intake_m3_h=outdoor,recirculated_m3_h=returned,exhaust_m3_h=exhausted,
        outdoor_supply_fraction=outdoor/supply if supply else 0.,
        mixed_temperature_c=mixed_t,mixed_humidity_ratio_kg_kg=mixed_x,
        return_temperature_c=return_t,return_humidity_ratio_kg_kg=return_x,
        **(dict(actual_return_branch_fan_heat_kwh=return_fan_heat,
            fresh_branch_before_recovery_temperature_c=weather.temperature_c if fresh_temperature_c is None else fresh_temperature_c,
            fresh_branch_before_recovery_humidity_ratio_kg_kg=xe if fresh_x is None else fresh_x)
            if d.recirculation.branch_components_basis is not None else {}),
        supply_volume_balance_error_m3_h=math.fsum([outdoor,returned,-supply]),
        extract_volume_balance_error_m3_h=math.fsum([exhausted,returned,-extract])),recovered


def _unit(prepared,d,k,weather,xe,low,high,temperatures=None,previous=None):
    p=prepared.profile;q=prepared.unit_flow(d.physical_device_id,k,'supply')
    eta=prepared.unit_flow(d.physical_device_id,k,'extract');product_states=None
    composed=d.recirculation is not None and d.recirculation.branch_components_basis is not None
    upper=d.supply_fan_position is not None and d.supply_fan_position.SUP_FAN_LOC=='UP_HR'
    fan_flow=q-d.recirculation.return_reference_flow_m3_h[k]if composed and upper else q
    if d.fan_operating_control is None:
        supply_fan=per_fan_power_w(fan_flow,d.supply_fan.nominal_flow_m3_h,d.supply_fan.per_fan_specific_power_ws_m3,reference=p.role!='actual')/1000
        extract_fan=per_fan_power_w(eta,d.extract_fan.nominal_flow_m3_h,d.extract_fan.per_fan_specific_power_ws_m3,reference=p.role!='actual')/1000
    else:
        control=d.fan_operating_control
        maximum=(fan_products.maximum_terminal_part_load(d.network,k,control.terminal_design_maximum_supply_by_ventilation_zone_m3_h)
            if control.fan_control=='MIN_PRES'else None)
        product_states={side:fan_products.hour(fan.product_performance,control,actual_unit_flow_m3_h=flow,maximum_terminal_part_load=maximum)
            for side,fan,flow in [('SUP',d.supply_fan,fan_flow),('ETA',d.extract_fan,eta)]}
        supply_fan=product_states['SUP']['electricity_kwh'];extract_fan=product_states['ETA']['electricity_kwh']
    rise=supply_fan*d.supply_fan_air_heat_fraction/(prepared.rho*q*moisture.AHU_AIR_CAPACITY_KWH_KG_K)if q else 0.
    fan_position=None
    if d.supply_fan_position is not None:
        fan_position=supply_fan_position.allocation(d.supply_fan_position,electricity_kwh=supply_fan,
            air_heat_fraction=d.supply_fan_air_heat_fraction,flow_m3_h=fan_flow,rho_kg_m3=prepared.rho,cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K)
        rise=fan_position['downstream70_temperature_rise_k']
    controller=None
    if d.supply_temperature_control is not None:
        controller=temperature_control.requirement(d.supply_temperature_control,k=k,outdoor_c=weather.temperature_c,fan_rise_k=rise)
        if fan_position is not None:
            controller.update(fan_rise_operand_is_downstream_compensation_only=True,
                actual_total_same_supply_fan_temperature_rise_k=fan_position['upstream32_temperature_rise_k']+fan_position['downstream70_temperature_rise_k'],
                upstream32_heat_not_compensated_again_in_final70=True)
        target=controller['required_final_supply_temperature_c']
    else:target=d.supply_target_temperature_c[k]
    upstream_target=target-rise if target is not None else weather.temperature_c
    ground=None;before_t=weather.temperature_c;before_x=xe
    recirculation=None;recovered=None;correction=None
    if composed:
        returned=d.recirculation.return_reference_flow_m3_h[k];fresh=q-returned
        rt,_=_recovery_return(prepared,d,k,weather,xe,temperatures,previous)
        if d.heat_recovery is not None and eta:
            rt+=extract_fan*d.heat_recovery.extract_upstream_fan_air_heat_fraction/(prepared.rho*eta*moisture.AHU_AIR_CAPACITY_KWH_KG_K)
        fresh_target=upstream_target+returned/fresh*(upstream_target-rt)if returned else upstream_target
        if d.ground_air_preheater is not None:
            ground_source=d.ground_air_preheater.model_copy(update=dict(ground_preheat_control='NO_CTRL'))if upper and d.ground_air_preheater.ground_preheat_control=='BYPASS'else d.ground_air_preheater
            ground=ground_preheat.hour(ground_source,prepared.ground_climates[d.physical_device_id],k=k,
                outdoor_c=weather.temperature_c,outdoor_x=xe,actual_whole_unit_flow_m3_h=fresh,rho_kg_m3=prepared.rho,
                cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K,required_upstream_temperature_c=fresh_target)
            ground['actual_fresh_branch_flow_m3_h']=fresh
            before_t=ground['selected_upstream_temperature_c'];before_x=ground['selected_upstream_humidity_ratio_kg_kg']
        if upper:
            before_t,before_x,ground=supply_fan_position.after_ground(d.supply_fan_position,fan_position,ground=ground,
                ground_source=d.ground_air_preheater,outdoor_c=weather.temperature_c,outdoor_x=xe,required_upstream_c=fresh_target,
                rho_kg_m3=prepared.rho,flow_m3_h=fresh,cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K)
    if d.recirculation is not None:
        recirculation,recovered=_recirculation_mix(prepared,d,k,weather,xe,temperatures,previous,
            supply=q,extract=eta,upstream_target=upstream_target,
            fresh_temperature_c=before_t if composed else None,fresh_x=before_x if composed else None,
            extract_fan_kwh=extract_fan if composed else 0.,supply_fan_kwh=supply_fan if composed else 0.,fan_position=fan_position,ground=ground)
        before_t=recirculation['mixed_temperature_c'];before_x=recirculation['mixed_humidity_ratio_kg_kg']
    if d.ground_air_preheater is not None and not composed:
        ground_source=d.ground_air_preheater.model_copy(update=dict(ground_preheat_control='NO_CTRL'))if upper and d.ground_air_preheater.ground_preheat_control=='BYPASS'else d.ground_air_preheater
        ground=ground_preheat.hour(ground_source,prepared.ground_climates[d.physical_device_id],k=k,
            outdoor_c=weather.temperature_c,outdoor_x=xe,actual_whole_unit_flow_m3_h=q,rho_kg_m3=prepared.rho,
            cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K,required_upstream_temperature_c=upstream_target)
        before_t=ground['selected_upstream_temperature_c'];before_x=ground['selected_upstream_humidity_ratio_kg_kg']
    if upper and not composed:
        before_t,before_x,ground=supply_fan_position.after_ground(d.supply_fan_position,fan_position,ground=ground,
            ground_source=d.ground_air_preheater,outdoor_c=weather.temperature_c,outdoor_x=xe,required_upstream_c=upstream_target,
            rho_kg_m3=prepared.rho,flow_m3_h=q,cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K)
    if d.heat_recovery is not None and recirculation is None:
        quantity_before_t=before_t;quantity_before_x=before_x
        ground_frost=d.heat_recovery.frost_protection.preheater is not None and recovery.frost_preheat.uses_ground_inlet(d.heat_recovery.frost_protection.preheater)
        tr,xr=_recovery_return(prepared,d,k,weather,xe,temperatures,previous)
        producer=other_recovery.hour if isinstance(d.heat_recovery,other_recovery.Source)else rotary.hour if isinstance(d.heat_recovery,rotary.Source)else liquid_loop.hour if isinstance(d.heat_recovery,liquid_loop.Source)else recovery.hour
        operands=dict(**(dict(_minimum_outdoor_factor35=recovery_correction.factors(d.recovery_flow_correction,k)['minimum_outdoor_factor35c'])if d.recovery_flow_correction is not None else {}),
            **(dict(outdoor_x=xe)if isinstance(d.heat_recovery,rotary.Source)else {}),k=k,outdoor_c=weather.temperature_c,before_temperature_c=before_t,before_x=before_x,
            return_temperature_c=tr,return_x=xr,supply_m3_h=q,extract_m3_h=eta,extract_fan_electricity_kwh=extract_fan,
            rho_kg_m3=prepared.rho,cp_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K,required_upstream_c=upstream_target,
            **(dict(extract_adiabatic_cooling=d.extract_adiabatic_cooling)if d.extract_adiabatic_cooling is not None else {}),
            **(dict(_ground_preheater_before_fan_temperature_c=ground['selected_upstream_temperature_c'])if ground_frost else {}),
            **(dict(upstream_supply_fan_air_heat_kwh=fan_position['upstream32_heat_kwh'])if upper else {}))
        requested34=None;raw_request=None
        owned_rca=d.recovery_flow_correction is not None and d.recovery_flow_correction.recirculation is not None
        minimum35=recovery_correction.factors(d.recovery_flow_correction,k)['minimum_outdoor_factor35c']if owned_rca else None
        zero_rca_core=owned_rca and minimum35==0.
        controlled=d.recovery_flow_correction is not None and d.heat_recovery.heat_recovery_control!='NO_CTRL'and bool(q and eta)and not zero_rca_core
        rotary_frost=isinstance(d.heat_recovery,rotary.Source)and d.heat_recovery.frost_protection.preheater is not None
        other_frost=isinstance(d.heat_recovery,other_recovery.Source) and d.heat_recovery.frost_control_boundary is not None
        if zero_rca_core:
            recovered=recovery_correction.rca.inactive_core(producer,d.heat_recovery,operands)
        elif controlled:
            # A thermal capability context only, before actual modulation.
            # Its moisture and88/90/77 books are not consumed a second time.
            update=dict(heat_recovery_control='NO_CTRL',controlled39_temperature_symbols=None)
            if hasattr(d.heat_recovery,'nominal_moisture_effectiveness'):update['nominal_moisture_effectiveness']=0.
            probe_source=d.heat_recovery.model_copy(update=update)
            probe=(recovery.hour(probe_source,**operands,_check_supply_moisture_phase=False)
                if isinstance(d.heat_recovery,other_recovery.Source)else producer(probe_source,**operands))
            requested34=recovery_correction.required_HR34(d.recovery_flow_correction,k=k,before_recovery_c=before_t,
                extract_HR_inlet_c=probe['extract_before_recovery_temperature_c'],
                full_temperature_effectiveness=probe['actual_temperature_effectiveness'],required_AHU_supply_c=upstream_target if target is not None else None)
            raw_request=recovery_correction.raw_core_request36b(d.recovery_flow_correction,k=k,
                post34_c=requested34['required_HR_supply_temperature_c'],post34_derivative_by_return=requested34['required_HR_derivative_by_return'],
                extract_HR_inlet_c=probe['extract_before_recovery_temperature_c'])
            if rotary_frost:
                operands['_owned_D2_full_capability']=(
                    requested34['equation']!='34e'
                    and requested34['required_HR_supply_temperature_c']==requested34['full_post_correction_capability_temperature_c'])
            recovered=producer(d.heat_recovery,**dict(operands,required_upstream_c=raw_request['raw_core39_temperature_request_c'],_include_temperature_partials=True))
        elif (rotary_frost or other_frost) and q and eta:
            probe_source=d.heat_recovery.model_copy(update=dict(heat_recovery_control='NO_CTRL',nominal_moisture_effectiveness=0.))
            probe=(recovery.hour(probe_source,**operands,_check_supply_moisture_phase=False)
                if other_frost else producer(probe_source,**operands))
            if d.recovery_flow_correction is not None:
                requested34=recovery_correction.required_HR34(d.recovery_flow_correction,k=k,before_recovery_c=before_t,
                    extract_HR_inlet_c=probe['extract_before_recovery_temperature_c'],
                    full_temperature_effectiveness=probe['actual_temperature_effectiveness'],required_AHU_supply_c=upstream_target if target is not None else None)
            else:
                requested34=rotary.preheat_control.required34_all_outdoor(before_ODApreh_c=before_t,
                    extract_HR_inlet_c=probe['extract_before_recovery_temperature_c'],
                    full_effectiveness=probe['actual_temperature_effectiveness'],required_AHU_supply_c=upstream_target if target is not None else None)
                if other_frost:requested34['method']='printed34_all_outdoor_before_OTHER_modulation'
            raw_request=dict(raw_core39_temperature_request_c=requested34['required_HR_supply_temperature_c'],
                raw_core39_request_derivative_by_return=requested34['required_HR_derivative_by_return'])
            if rotary_frost and d.recovery_flow_correction is None:
                operands['_owned_D2_full_capability']=(
                    requested34['equation']!='34e'
                    and requested34['required_HR_supply_temperature_c']==requested34['full_post_correction_capability_temperature_c'])
            recovered=producer(d.heat_recovery,**dict(operands,required_upstream_c=raw_request['raw_core39_temperature_request_c'],_include_temperature_partials=True))
        else:recovered=producer(d.heat_recovery,**operands)
        if owned_rca and controlled and d.heat_recovery.frost_protection.preheater is not None:
            recovered=recovery_correction.rca.close_frost38(producer,d.heat_recovery,
                dict(operands,required_upstream_c=raw_request['raw_core39_temperature_request_c']),
                minimum=minimum35,upper=recovery_correction.factors(d.recovery_flow_correction,k)['outdoor_factor_after_recovery'],
                request_c=requested34['required_HR_supply_temperature_c'],
                request_derivative=requested34['required_HR_derivative_by_return'])
        if (rotary_frost or other_frost)and not zero_rca_core:
            receipt_key='rotary_indirect_preheat_request34' if rotary_frost else 'OTHER_frost_request34'
            if q and eta:
                parts=recovered['temperature_partials']
                recovered['total_core_temperature_derivative_by_distribution_return']=parts['return_at_fixed_core_request']+parts['core_request_at_fixed_return']*raw_request['raw_core39_request_derivative_by_return']
                recovered[receipt_key]=dict(required34=requested34,actual39_request=raw_request,
                    request_boundary=('owned_post34_inverse36b' if controlled else
                        'printed34_no_RCA_fixed_or_fullspeed' if rotary_frost else 'printed34_direct_core_request'),
                    full_capability_probe_is_not_second_water_or_energy=True,
                    no_external_NOCTRL_temperature_request_invented=target is None)
            else:
                recovered['total_core_temperature_derivative_by_distribution_return']=0.
                recovered[receipt_key]=dict(no_two_sided_recovery_request=True,
                    full_capability_probe_is_not_second_water_or_energy=True,no_external_NOCTRL_temperature_request_invented=target is None)
        if ground_frost and d.recovery_flow_correction is None:
            ground['prescribed_energy76']=prescribed.upstream76_or90(rho=prepared.rho,cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K,
                supply_m3_h=q,actual38=1.,outdoor_c=weather.temperature_c,upstream_c=quantity_before_t,equation='76')
        before_t=recovered['selected_upstream_temperature_c'];before_x=recovered['selected_upstream_humidity_ratio_kg_kg']
        if d.recovery_flow_correction is not None:
            common=dict(k=k,core_supply_c=before_t,core_supply_x=before_x,
                extract_HR_inlet_c=recovered['extract_before_recovery_temperature_c'],extract_distribution_x=xr)
            # With no supply temperature control, the rotary speed can still
            # use its own 34b request, while the mixed outlet follows 36a.
            controlled_mixing=controlled and not ((rotary_frost or other_frost) and target is None)
            if controlled_mixing:
                partials=recovered['temperature_partials']
                derivative=recovered.get('attained36b_total_core_derivative_by_distribution_return',
                    partials['return_at_fixed_core_request']+partials['core_request_at_fixed_return']*raw_request['raw_core39_request_derivative_by_return'])
                correction=recovery_correction.attained_controlled36(d.recovery_flow_correction,**common,
                    actual_core_derivative_by_return=derivative,required_post34_c=requested34['required_HR_supply_temperature_c'],
                    required_post34_derivative_by_return=requested34['required_HR_derivative_by_return'])
                correction.update(required34=requested34,actual39_request=raw_request,
                    full_thermal_capability_probe_only_no_moisture_or_energy_port_used=True)
            elif d.extract_adiabatic_cooling is not None and q and eta and recovered['extract_adiabatic_cooling']['actual_evaporated_water_kg_h']>0:
                correction=recovery_correction.attained_adiabatic50(d.recovery_flow_correction,**common,
                    actual_core_derivative_by_return=recovered['supply_temperature_derivative_by_extract_before_recovery'],
                    required_AHU_supply_c=upstream_target if target is not None else None)
                correction['unserved_free_cooling50_sensible_kwh']=prepared.rho*q*moisture.AHU_AIR_CAPACITY_KWH_KG_K*correction['unserved_free_cooling50_temperature_k']
            else:
                correction=recovery_correction.state(d.recovery_flow_correction,**common,
                    core_temperature_derivative_by_return=recovered.get('total_core_temperature_derivative_by_distribution_return',recovered['supply_temperature_derivative_by_extract_before_recovery']),two_sided_recovery_active=bool(q and eta))
            if controlled_mixing:
                recovered['total_core_temperature_derivative_by_distribution_return']=derivative
            else:
                recovered.setdefault('total_core_temperature_derivative_by_distribution_return',
                    recovered['supply_temperature_derivative_by_extract_before_recovery'])
            recovered['prescribed_energy77']=prescribed.recovery77(rho=prepared.rho,cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K,
                supply_m3_h=q,actual38=correction['actual_normative_outdoor_factor38'],
                before_temperature_c=quantity_before_t,after_temperature_c=recovered['selected_upstream_temperature_c'],
                before_x=quantity_before_x,after_x=recovered['selected_upstream_humidity_ratio_kg_kg'])
            if owned_rca and isinstance(d.heat_recovery,liquid_loop.Source):
                recovery_correction.rca.finalize_pump88(d.heat_recovery,recovered,
                    supply_m3_h=q,actual38=correction['actual_normative_outdoor_factor38'])
            correction['prescribed_energy79']=prescribed.recirculation79(installed=False,rho=prepared.rho,
                cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K,extract_m3_h=eta,actual38=correction['actual_normative_outdoor_factor38'],
                extract_inlet_c=recovered['extract_before_recovery_temperature_c']if eta else weather.temperature_c,outdoor_c=weather.temperature_c)
            if owned_rca:
                control=d.recovery_flow_correction.recirculation
                correction['requirements'].extend(recovery_correction.rca.requirements(control,k,correction['actual_normative_outdoor_factor38']))
                correction['prescribed_energy79']=prescribed.recirculation79(installed=True,rho=prepared.rho,
                    cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K,extract_m3_h=eta,
                    actual38=correction['actual_normative_outdoor_factor38'],
                    extract_inlet_c=recovered['extract_before_recovery_temperature_c']if eta else weather.temperature_c,outdoor_c=weather.temperature_c)
                correction['prescribed_energy79'].update(air_density_kg_m3=prepared.rho,
                    air_capacity_kwh_kgk=moisture.AHU_AIR_CAPACITY_KWH_KG_K,
                    volume_temperature_difference_m3_k=eta*(1.-correction['actual_normative_outdoor_factor38'])*
                        ((recovered['extract_before_recovery_temperature_c']if eta else weather.temperature_c)-weather.temperature_c))
                correction['intentional_recirculation35']=dict(control=control.control,role=control.role,
                    minimum35=minimum35,minimum_equation='35b'if control.control=='FIX'else '35a',
                    zero_core_bypassed=zero_rca_core,second_physical_return_network_added=False)
                if zero_rca_core and upper and q:
                    # All air is returned: the already purchased UP fan heat
                    # cannot disappear with the now-zero fresh-core branch.
                    correction['selected_upstream_temperature_c']+=fan_position['upstream32_heat_kwh']/(prepared.rho*q*moisture.AHU_AIR_CAPACITY_KWH_KG_K)
                    correction['zero_core_same_UP_fan_heat_to_return_mixture_kwh']=fan_position['upstream32_heat_kwh']
            if ground is not None:
                ground['prescribed_energy76']=prescribed.upstream76_or90(rho=prepared.rho,cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K,
                    supply_m3_h=q,actual38=correction['actual_normative_outdoor_factor38'],outdoor_c=weather.temperature_c,
                    upstream_c=quantity_before_t,equation='76')
            correction['flows']=recovery_correction.flows(d.recovery_flow_correction,k=k,
                supply_distribution_m3_h=d.network.actual_supply_duct_inlet_m3_h[k],extract_distribution_m3_h=d.network.actual_extract_duct_outlet_m3_h[k],
                supply_AHU_casing_correction=models.at(d.normative_generation_loss.supply_casing_correction,k)if d.normative_generation_loss is not None else 1.,
                extract_AHU_casing_correction=models.at(d.normative_generation_loss.extract_casing_correction,k)if d.normative_generation_loss is not None else 1.)
            before_t=correction['selected_upstream_temperature_c'];before_x=correction['selected_upstream_humidity_ratio_kg_kg']
            correction['standardized_internal_mixing_sensible_kwh']=prepared.rho*q*moisture.AHU_AIR_CAPACITY_KWH_KG_K*(before_t-recovered['selected_upstream_temperature_c'])
            correction['mixing_cut_not_added_as_second_M2_gain_or_M3_purchase']=True
        if d.heat_recovery_fan_pressure_allocation is not None:
            recovered['fan_pressure_allocation89']=liquid_loop.fan_allocation(d.heat_recovery_fan_pressure_allocation,existing_fan_electricity_kwh=supply_fan+extract_fan)
    r=treatment.Request(method=treatment.METHOD,source_basis=d.source_basis,physical_device_id=d.physical_device_id,
        equipment_owner_room_id=d.equipment_owner_room_id,role=p.role,hour_of_year=k+1,site_altitude_m=p.zones[0].site_altitude_m,
        actual_unit_supply_flow_m3_h=q,actual_flow_basis=d.network.actual_operating_flow_basis,
        actual_before_coils=moisture.AirState(temperature_c=before_t,humidity_ratio_kg_kg=before_x),
        upstream_state_basis=d.recovery_flow_correction.source_basis if correction is not None and
            (d.recovery_flow_correction.controlled_temperature_interpretation is not None or d.recovery_flow_correction.adiabatic50_interpretation is not None)else
            d.heat_recovery.source_basis if recovered is not None else d.recirculation.source_basis if recirculation is not None
            else d.supply_fan_position.source_basis if upper else d.ground_air_preheater.source_basis if ground is not None else p.humidity_climate_basis,
        required_minimum_supply_humidity_ratio_kg_kg=low,required_maximum_supply_humidity_ratio_kg_kg=high,humidity_request_basis=d.humidity_control_basis,
        required_final_supply_temperature_c=target if target is not None or d.humidity_without_temperature_control()or d.internal_humidity_temperature_control()else before_t+rise,
        temperature_control_basis=d.temperature_control_basis if controller is None else d.supply_temperature_control.source_basis,
        cooling_coil=d.cooling_coil,heating_coil=d.heating_coil,heating_coil_position=d.heating_coil_position,heating_coil_position_basis=d.heating_coil_position_basis,
        humidifier=d.humidifier,steam_generation=d.steam_generation,adiabatic_reheat_service=d.adiabatic_reheat_service,
        adiabatic_reheat_allocation_basis=d.adiabatic_reheat_allocation_basis,dehumidification_reheat_service=d.dehumidification_reheat_service,
        dehumidification_reheat_allocation_basis=d.dehumidification_reheat_allocation_basis,
        actual_supply_fan_temperature_rise_k=rise,fan_heat_basis=d.fan_heat_basis)
    result=treatment._evaluate_validated(r)
    if fan_position is not None:
        result['supply_fan_position']=fan_position;result['requirements'].extend(fan_position.get('requirements',[]))
    if correction is not None:
        result['recovery_flow_correction']=correction;result['requirements'].extend(correction['requirements'])
    if controller is not None:
        controller['actual_attained_supply_temperature_c']=result['actual_supply_temperature_c']
        result['supply_temperature_control']=controller
    if product_states is not None:result['fan_product_operating_states']=product_states
    if ground is not None:
        result['ground_air_preheater']=ground;result['requirements'].extend(ground['requirements'])
    if recovered is not None:
        result['heat_recovery']=recovered;result['requirements'].extend(recovered['requirements'])
    if recirculation is not None:
        result['ducted_recirculation']=recirculation
        if q and before_x>moisture.humidity_ratio(before_t,100.,101325.)+1e-12:
            result['requirements'].append('recirculation_mixture_condensation_method_required')
    result['requirements'].extend(prepared.books[d.physical_device_id][k]['requirements'])
    if d.physical_device_id in prepared.operating_controls:
        result['operating_distribution_flow_control']=prepared.operating_controls[d.physical_device_id][k]
    result.update(physical_device_id=d.physical_device_id,hour_of_year=k+1,supply_fan_electricity_kwh=supply_fan,
        extract_fan_electricity_kwh=extract_fan,total_fan_electricity_kwh=supply_fan+extract_fan,
        actual_supply_fan_air_heat_kwh=supply_fan*d.supply_fan_air_heat_fraction,
        auxiliary_ventilation_electricity_kwh=d.auxiliary_ventilation_electricity_kwh[k]+(recovered.get('rotor_auxiliary_electricity88a_kwh',0.)+recovered.get('pump_auxiliary_electricity88b_kwh',0.)+recovered.get('frost_preheater_electricity90_kwh',0.)if recovered is not None else 0.),
        actual_unit_supply_m3_h=q,actual_unit_extract_m3_h=eta,
        **(dict(actual_supply_fan_reference_flow_m3_h=fan_flow)if composed else {}),
        no_flow_supply_state_is_not_attained=not q,
        numeric_supply_temperature_c=result['actual_supply_temperature_c']if q else weather.temperature_c,
        numeric_supply_humidity_ratio_kg_kg=result['actual_supply_humidity_ratio_kg_kg']if q else xe)
    if result.get('cooling_request_details',{}).get('surface_temperature_c')is not None and result['cooling_request_details']['surface_temperature_c']<0:
        raise ValueError('Skutečný chladič by vyžadoval ledovou/fázovou metodu mimo tuto kapalinovou větev.')
    return result


def hour(prepared,*,k,temperatures,previous,weather,local_humidity=None):
    p=prepared.profile;rho=prepared.rho;ri=prepared.iso_rho;rooms=prepared.rooms
    local_humidity=local_humidity or {}
    adsorption={zid:row.material.water_kg_h for zid,row in local_humidity.items()}
    xe=moisture.humidity_ratio(weather.temperature_c,p.outdoor_relative_humidity_percent[k],101325.)
    pressures=prepared.pressures(k,temperatures,weather)
    units={ident:_unit(prepared,d,k,weather,xe,0.,.5,temperatures,previous)for ident,d in prepared.units.items()}
    first = {}
    for zid, control in local_humidity.items():
        if not control.acts_before_supply:
            continue
        z=rooms[zid];pr=pressures[zid];bg=ri*z.balanced_outdoor_background_m3_h[k]
        baseline=math.fsum(rho*prepared.room_unit_supply(ident,k,zid)*u['numeric_supply_humidity_ratio_kg_kg']
            for ident,u in units.items())+(pr['infiltration_mass_kg_h']+bg)*xe
        outgoing=rho*prepared.extract[zid][k]+pr['exfiltration_mass_kg_h']+bg
        first[zid]=control.before_supply(math.fsum([ri*z.air_volume_m3*previous[zid],baseline,
            z.internal_water_kg_h[k],-adsorption[zid]]),ri*z.air_volume_m3+outgoing,temperatures[zid])
    local_humidity = {**local_humidity, **first}
    controls={}
    # Baseline all physical units first, then the explicitly sourced order;
    # uncontrolled other-unit contributions are never silently discarded.
    for ident in p.humidity_dispatch_order:
        d=prepared.units[ident];intervals={}
        for zid in d.air_room_ids():
            own=rho*prepared.room_unit_supply(ident,k,zid)
            if not own:continue
            z=rooms[zid];pr=pressures[zid];bg=ri*z.balanced_outdoor_background_m3_h[k]
            other=math.fsum(rho*prepared.room_unit_supply(other_id,k,zid)*u['numeric_supply_humidity_ratio_kg_kg']for other_id,u in units.items()if other_id!=ident)
            interval=room_water.common_limits(capacity_kg=ri*z.air_volume_m3,previous_x=previous[zid],
                other_incoming_water_kg_h=other+(pr['infiltration_mass_kg_h']+bg)*xe,
                outgoing_dry_mass_kg_h=rho*prepared.extract[zid][k]+pr['exfiltration_mass_kg_h']+bg,
                source_supply_dry_mass_kg_h=own,internal_water_kg_h=z.internal_water_kg_h[k],adsorbed_water_kg_h=adsorption.get(zid,0.),
                temperature_c=temperatures[zid],min_rh=z.minimum_zone_rh_percent[k],max_rh=z.maximum_zone_rh_percent[k],
                local_water_kg_h=first[zid].first_decision[0] if zid in first else 0.)
            intervals[zid]=interval
        chosen=({d.critical_room_id:intervals[d.critical_room_id]}if d.humidity_control=='source_selected_critical_room'and d.critical_room_id in intervals else intervals)
        if d.humidity_control=='source_selected_critical_room'and d.critical_room_id not in intervals:
            if d.network.actual_supply_duct_inlet_m3_h[k]:raise ValueError('Skutečná kritická místnost nemá ovládaný přívod, ačkoli jednotka běží.')
            chosen={}
        low=max((v[0]for v in chosen.values()),default=0.);high=min((v[1]for v in chosen.values()),default=.5)
        if low>high or low>.5 or high<0:raise ValueError('Skutečné společné vlhkostní požadavky konfliktují; nelze zprůměrovat místnosti nebo vymyslet jinou regulaci.')
        units[ident]=_unit(prepared,d,k,weather,xe,low,high,temperatures,previous)
        controls[ident]=dict(source_order_index=p.humidity_dispatch_order.index(ident),room_intervals=intervals,
            selected_room_ids=list(chosen),selected_minimum_x=low,selected_maximum_x=high)
    results={};requirements=[]
    for zid,z in rooms.items():
        pr=pressures[zid];bg=ri*z.balanced_outdoor_background_m3_h[k]
        incoming=math.fsum(rho*prepared.room_unit_supply(ident,k,zid)*u['numeric_supply_humidity_ratio_kg_kg']for ident,u in units.items())+(pr['infiltration_mass_kg_h']+bg)*xe
        outgoing=rho*prepared.extract[zid][k]+pr['exfiltration_mass_kg_h']+bg
        incoming_mass=rho*prepared.supply[zid][k]+pr['infiltration_mass_kg_h']+bg
        mass_error=incoming_mass-outgoing
        if abs(mass_error)>1e-7:raise ArithmeticError('Skutečná souhrnná místnost nemá uzavřený hmotnostní tok.')
        recirculated=[(prepared.room_unit_supply(ident,k,zid), u['ducted_recirculation'])
            for ident,u in units.items() if 'ducted_recirculation' in u]
        returned=math.fsum(q*(1.-r['outdoor_supply_fraction']) for q,r in recirculated)
        untreated_water=math.fsum([incoming_mass*xe, *(rho*q*(r['mixed_humidity_ratio_kg_kg']-xe)
            for q,r in recirculated)])
        prescribed_returns=[(prepared.room_unit_supply(ident,k,zid),u['recovery_flow_correction'])for ident,u in units.items()
            if 'intentional_recirculation35'in u.get('recovery_flow_correction',{})]
        if prescribed_returns:
            untreated_water+=math.fsum(rho*q*(r['selected_upstream_humidity_ratio_kg_kg']-xe)for q,r in prescribed_returns)
        actual=room_water.advance(capacity_kg=ri*z.air_volume_m3,previous_x=previous[zid],incoming_water_kg_h=incoming,
            outgoing_dry_mass_kg_h=outgoing,untreated_incoming_water_kg_h=untreated_water,
            internal_water_kg_h=z.internal_water_kg_h[k],adsorbed_water_kg_h=adsorption.get(zid,0.),temperature_c=temperatures[zid],
            min_rh=z.minimum_zone_rh_percent[k],max_rh=z.maximum_zone_rh_percent[k],residual_control=local_humidity.get(zid))
        supply=prepared.supply[zid][k]
        ts=math.fsum(prepared.room_unit_supply(ident,k,zid)*u['numeric_supply_temperature_c']for ident,u in units.items())/supply if supply else weather.temperature_c
        xs=math.fsum(prepared.room_unit_supply(ident,k,zid)*u['numeric_supply_humidity_ratio_kg_kg']for ident,u in units.items())/supply if supply else xe
        if supply and xs>moisture.humidity_ratio(ts,100.,101325.)+1e-12:
            actual['unresolved_requirements'].append('supply_mixture_condensation_method_required')
        lag=rho*prepared.extract[zid][k]*(previous[zid]-actual['actual_humidity_ratio_kg_kg'])
        treatment_water=[rho*prepared.room_unit_supply(ident,k,zid)*(u['numeric_supply_humidity_ratio_kg_kg']-
            (u['recovery_flow_correction']['selected_upstream_humidity_ratio_kg_kg']if 'intentional_recirculation35'in u.get('recovery_flow_correction',{})else
            u.get('ducted_recirculation',{}).get('mixed_humidity_ratio_kg_kg',xe)))for ident,u in units.items()]
        if (local:=actual.get('local_residual_humidity')) is not None:
            treatment_water.extend((local['added_water_kg'],-local['removed_water_kg']))
        actual.update(zone_id=zid,outdoor_humidity_ratio_kg_kg=xe,density_kg_m3=ri,
            actual_system_added_water_kg_h=math.fsum(max(w,0.)for w in treatment_water),actual_system_removed_water_kg_h=math.fsum(max(-w,0.)for w in treatment_water),
            actual_fresh_flow_m3_h=supply-returned,physical_fresh_air_equivalent_M5_m3_h=incoming_mass/rho-returned,
            **(dict(actual_recirculated_flow_m3_h=returned,actual_total_supply_flow_m3_h=supply) if recirculated else {}),
            previous_return_boundary_water_kg_h=lag,dry_mass_balance_error_kg_h=mass_error,
            native_minus_AHU_sensible_heat_convention_w=supply*(prepared.native[zid].air_capacity_wh_m3k-rho*moisture.AHU_AIR_CAPACITY_KWH_KG_K*1000)*(ts-temperatures[zid]),
            actual_supply_temperature_c=ts,actual_supply_humidity_ratio_kg_kg=xs)
        results[zid]=actual
        if prescribed_returns:
            actual['prescribed_fresh_air_equivalent_M5_m3_h']=incoming_mass/rho-returned-math.fsum(
                q*(1.-r['actual_normative_outdoor_factor38'])for q,r in prescribed_returns)
        requirements.extend(dict(zone_id=zid,requirement=r)for r in actual['unresolved_requirements'])
    external=0.;source_water=0.;module_cut_water=0.;ground_drain=0.;device_air_books={}
    recovered_by_room={zid:0. for zid in rooms};feedback_by_room={zid:0. for zid in rooms}
    for ident,d in prepared.units.items():
        u=units[ident];book=prepared.books[ident][k]
        if d.steam_generation is not None and d.steam_generation.room_loss is not None:
            generation=u.get('steam_generation_receipt')or {}
            water=u['generated_humidifier_water_kg'];energy=u['steam_electricity_kwh']
            if 'raw_generator_input_on_declared_basis_kwh'in generation:
                energy=generation['raw_generator_input_on_declared_basis_kwh']
                if generation['input_energy_basis']=='net_calorific_value'and d.steam_generation.fuel_hhv_lhv_ratio is not None:
                    energy*=d.steam_generation.fuel_hhv_lhv_ratio
            loss=steam_room_loss.hour(d.steam_generation.room_loss,k=k,water_kg=water,
                generator_conservation_input_kwh=energy,EN_vapour_energy_kwh=water*moisture.AHU_EVAPORATION_KWH_KG,
                existing_auxiliary87_kwh=d.auxiliary_ventilation_electricity_kwh[k])
            u['steam_generator_room_loss']=loss
            recovered_by_room[loss['recipient_thermal_zone_id']]+=loss['recipient_convective_heat_w']
        outside_extract=book.get('outside_extract_total_intake_m3_h',book['outside_extract_duct_intake_m3_h'])
        outside_supply=book.get('outside_supply_total_discharge_m3_h',book['outside_supply_duct_leak_m3_h'])
        case=prepared.casings[ident][k]if ident in prepared.casings else None
        casing_water=0.;casing_temperature_sum=0.
        if case is not None:
            outside_extract+=math.fsum(p['actual_reference_flow_m3_h']for p in case['extract_paths']if p['thermal_zone_id']is None)
            outside_supply+=math.fsum(p['actual_reference_flow_m3_h']for p in case['supply_paths']if p['thermal_zone_id']is None)
            # All physical casing intakes join the actual exhaust. Outside
            # intakes are already included by the shared outside term below.
            for path in case['extract_paths']:
                zid=path['thermal_zone_id'];q=path['actual_reference_flow_m3_h']
                if zid is not None:
                    casing_water+=rho*q*previous[zid];casing_temperature_sum+=q*temperatures[zid]
                    if q and previous[zid]>moisture.humidity_ratio(temperatures[zid],100.,101325.)+1e-12:
                        u['requirements'].append('casing_extract_donor_condensation_method_required')
        eta_water=math.fsum(rho*(row['terminal_extract_m3_h']+row['extract_leak_from_room_m3_h'])*previous[zid]for zid,row in book['rooms'].items())
        eta_water+=rho*outside_extract*xe+casing_water
        eta_flow=d.network.actual_extract_duct_outlet_m3_h[k]if d.normative_generation_loss is not None or d.recovery_flow_correction is not None else u['actual_unit_extract_m3_h']
        eta_temperature=(math.fsum((row['terminal_extract_m3_h']+row['extract_leak_from_room_m3_h'])*temperatures[zid]for zid,row in book['rooms'].items())+
            outside_extract*weather.temperature_c+casing_temperature_sum)/eta_flow if eta_flow else None
        eta_x=eta_water/(rho*eta_flow)if eta_flow else None
        if eta_flow and eta_x>moisture.humidity_ratio(eta_temperature,100.,101325.)+1e-12:
            u['requirements'].append('extract_mixture_condensation_method_required')
        if any((row['terminal_extract_m3_h']+row['extract_leak_from_room_m3_h'])and
            previous[zid]>moisture.humidity_ratio(temperatures[zid],100.,101325.)+1e-12 for zid,row in book['rooms'].items()):
            u['requirements'].append('extract_donor_condensation_method_required')
        # Keep printed Eq20 diagnostics separate. This selected actual source
        # must never carry its unclosed literal water downstream.
        if d.network.extract_water_interpretation=='printed_Eq20':
            for terminal in d.network.terminals:
                row=next(x for x in book['terminals']if x['physical_terminal_id']==terminal.physical_terminal_id)
                leaks=[x for x in book['leakage_paths']if x['physical_terminal_id']==terminal.physical_terminal_id and x['side']=='extract']
                if any(x['actual_flow_m3_h']and x['thermal_zone_id']is not None for x in leaks):
                    raise ValueError('Doslovná rovnice20 s jediným vnějším okolím nepokrývá tuto skutečnou vnitřní cestu netěsnosti.')
                branch=math.fsum([row['actual_extract_m3_h'],*(x['actual_flow_m3_h']for x in leaks)])
                literal=previous[terminal.served_thermal_zone_id]+(models.at(terminal.extract_leakage_factor,k)-1)*xe
                real=math.fsum([row['actual_extract_m3_h']*previous[terminal.served_thermal_zone_id],*(x['actual_flow_m3_h']*xe for x in leaks)])
                if abs(rho*(branch*literal-real))>256*math.ulp(max(1.,abs(rho*branch*literal),abs(rho*real))):
                    raise ValueError('Doslovná neuzavřená rovnice20 nemůže tvořit skutečný společný roční vodní tok; doložte platný výklad.')
        # Recovery can redistribute water between air streams. Only the
        # difference from the treated inlet is added by active devices.
        ground=u.get('ground_air_preheater');recovered=u.get('heat_recovery')
        correction=u.get('recovery_flow_correction')
        before_x=(correction['selected_upstream_humidity_ratio_kg_kg']if correction is not None else recovered['selected_upstream_humidity_ratio_kg_kg']if recovered is not None else xe if ground is None else ground['selected_upstream_humidity_ratio_kg_kg'])
        source=rho*u['actual_unit_supply_m3_h']*(u['numeric_supply_humidity_ratio_kg_kg']-before_x)
        if ground is not None:ground_drain+=ground['actual_condensate_drain_kg_h']
        outside=rho*math.fsum([u['actual_unit_supply_m3_h']*xe,
            outside_extract*xe,-outside_supply*u['numeric_supply_humidity_ratio_kg_kg']])-eta_water
        recirculated_water = 0.
        if (recirculation:=u.get('ducted_recirculation')) is not None:
            returned=recirculation['recirculated_m3_h']
            source=rho*u['actual_unit_supply_m3_h']*(u['numeric_supply_humidity_ratio_kg_kg']-recirculation['mixed_humidity_ratio_kg_kg'])
            # At the exterior cut, replace the same volume of outdoor intake
            # and exhaust with a return that stays inside the unit.
            if returned:
                recirculated_water = rho*returned*eta_x
                outside+=rho*returned*(eta_x-xe)
        if recovered is not None:outside+=recovered['water_transfer_kg_h']
        if correction is not None:
            flows=correction['flows'];surplus=flows['supply_HR_standardized_surplus_m3_h']
            cut_oda=rho*surplus*xe;cut_sup=rho*surplus*u['numeric_supply_humidity_ratio_kg_kg']
            mix=rho*u['actual_unit_supply_m3_h']*correction['standardized_internal_water_cut_per_kg_dry_air']
            outside-=cut_oda;module_cut_water+=cut_oda-cut_sup+mix
            correction.update(standardized_supply_outdoor_cut_water_kg_h=cut_oda,standardized_supply_discharge_cut_water_kg_h=cut_sup,
                standardized_internal_mixing_cut_water_kg_h=mix,physical_distribution_previous_return_water_kg_h=eta_water,
                standardized_return_intake_and_discharge_water_kg_h=rho*flows['extract_HR_standardized_surplus_m3_h']*(eta_x if eta_x is not None else xe))
        evaporator=recovered.get('extract_adiabatic_cooling')if recovered is not None else None
        if evaporator is not None:
            # The new external water enters ETA, and leaves in its total
            # exhaust cut (except the same real recovered fraction in SUP).
            # It is not an additional room humidity actuator.
            added=evaporator['actual_evaporated_water_kg_h'];source+=added;outside-=added
        normative=None
        if d.normative_generation_loss is not None:
            spec=d.normative_generation_loss
            recovered=u.get('heat_recovery')
            normative=generation_loss.hour(spec,k=k,supply_distribution_m3_h=d.network.actual_supply_duct_inlet_m3_h[k],
                extract_distribution_m3_h=d.network.actual_extract_duct_outlet_m3_h[k],rho_kg_m3=rho,cp_kwh_kg_k=moisture.AHU_AIR_CAPACITY_KWH_KG_K,
                supply_before_treatment_temperature_c=(recovered['selected_upstream_temperature_c']if recovered is not None else
                    (u['supply_fan_position']['actual_upstream32_temperature_c']if u['supply_fan_position']['actual_upstream32_temperature_c']is not None else weather.temperature_c)if d.supply_fan_position is not None and d.supply_fan_position.SUP_FAN_LOC=='UP_HR'else
                    weather.temperature_c if ground is None else ground['selected_upstream_temperature_c']),
                extract_before_HR_temperature_c=recovered['extract_before_recovery_temperature_c']if recovered is not None else eta_temperature,
                recipient_temperature_c=temperatures.get(spec.recipient_thermal_zone_id))
            # Table4 exposes no extra casing room-air ports. Account the
            # standardized correction at the M5 module cut, NOT as invented
            # outdoor or room air. It is not a whole-building moisture proof.
            qe=normative['extract_correction_flow_m3_h'];qs=normative['supply_correction_flow_m3_h']
            cut_eta=rho*qe*(eta_x if eta_x is not None else xe)
            cut_sup=rho*qs*u['numeric_supply_humidity_ratio_kg_kg'];cut_oda=rho*qs*xe
            eta_water+=cut_eta;outside-=cut_oda;module_cut_water+=cut_oda-cut_sup
            normative.update(module_cut_extract_water_kg_h=cut_eta,module_cut_supply_water_kg_h=cut_sup,
                module_cut_outdoor_supply_water_kg_h=cut_oda,module_cut_extract_discharge_water_kg_h=cut_eta,module_cut_net_water_kg_h=cut_oda-cut_sup,whole_physical_building_water_closure_claimed=False)
            u['normative_generation_loss']=normative
            if spec.recipient_thermal_zone_id is not None:
                zid=spec.recipient_thermal_zone_id;recovered_by_room[zid]+=normative['recipient_convective_heat_w']
                own=book['rooms'].get(zid,{})
                own_extract=own.get('terminal_extract_m3_h',0.)+own.get('extract_leak_from_room_m3_h',0.)
                fraction=own_extract/eta_flow if eta_flow else 0.
                slope=recovered.get('total_core_temperature_derivative_by_distribution_return',recovered['supply_temperature_derivative_by_extract_before_recovery'])if recovered is not None else 0.
                extract_slope=evaporator['derivative_by_before_extract_temperature']if evaporator is not None else 1.
                coefficient=1000*((normative['supply_conductance_kw_k']+qs*rho*moisture.AHU_AIR_CAPACITY_KWH_KG_K)*(1.-slope*fraction)+normative['extract_conductance_kw_k']*(1.-extract_slope*fraction))
                if coefficient<0:raise ValueError('Zdrojová vazba85/ZZT nemá nezápornou vlastní implicitní tepelnou vodivost.')
                feedback_by_room[zid]+=coefficient
                normative.update(own_room_heat_feedback_coefficient_w_k=coefficient,
                    own_extract_fraction_of_current_distribution_return=fraction,own_room_feedback_affine_native_port_required=True)
            if correction is not None or(recovered is not None and (
                'rotary_indirect_preheat_request34'in recovered or 'OTHER_frost_request34'in recovered)):
                normative.update(supply_temperature_operand85='actual_raw_SUP_hr_before36',
                    actual_raw_SUP_hr_temperature_c=recovered['selected_upstream_temperature_c'],
                    total_core_return_derivative_used_for85=recovered['total_core_temperature_derivative_by_distribution_return'])
        external+=outside;source_water+=source
        device_air_books[ident]=dict(unit_source_added_water_kg_h=source,previous_return_water_kg_h=eta_water,
            actual_extract_outlet_temperature_c=eta_temperature,actual_extract_outlet_humidity_ratio_kg_kg=eta_x,
            outside_supply_leak_m3_h=book['outside_supply_duct_leak_m3_h'],outside_extract_intake_m3_h=book['outside_extract_duct_intake_m3_h'],
            **(dict(outside_supply_bypass_m3_h=book['outside_supply_bypass_m3_h'],outside_extract_bypass_m3_h=book['outside_extract_bypass_m3_h'])if 'outside_supply_bypass_m3_h'in book else {}),
            external_water_kg_h=outside,flow_volume_balance_error_m3_h=book['network_volume_balance_error_m3_h'])
        if normative is not None:device_air_books[ident]['normative_unit_generation_loss']=normative
        if correction is not None:
            correction['standardized_total_return_water_at_unit_cut_kg_h']=correction['physical_distribution_previous_return_water_kg_h']+rho*(u['actual_unit_extract_m3_h']-eta_flow)*(eta_x if eta_x is not None else xe)
            device_air_books[ident]['normative_recovery_correction']=correction
        if evaporator is not None:
            added=evaporator['actual_evaporated_water_kg_h']
            device_air_books[ident].update(external_extract_evaporator_water_input_kg_h=added,
                actual_extract_total_water_after_evaporation_before_HR_kg_h=eta_water+added,
                actual_extract_total_water_after_HR_kg_h=eta_water+added-recovered['water_transfer_kg_h'],
                evaporator_auxiliary_is_subset_of_same_unit87=True)
        if recovered is not None and isinstance(d.heat_recovery,(rotary.Source,other_recovery.Source)):
            device_air_books[ident].update(actual_recovery_water_transfer_kg_h=recovered['water_transfer_kg_h'],
                recovery_exhaust_humidity_ratio_kg_kg=recovered['extract_after_recovery_humidity_ratio_kg_kg'],
                actual_return_stream_water_after_recovery_kg_h=eta_water-recirculated_water+(evaporator['actual_evaporated_water_kg_h']if evaporator is not None else 0.)-recovered['water_transfer_kg_h'])
        if recovered is not None and recovery.normative_exhaust_boundary(d.heat_recovery):
            device_air_books[ident].update(exterior_exhaust_physics_claimed=False,
                normative_total_exhaust_water_ratio_kg_kg_dry=recovered['normative_total_exhaust_water_ratio_kg_kg_dry'],
                outgoing_water_boundary='total_water_across_selected_M5_cut_vapour_liquid_ice_partition_not_inferred')
        if case is not None:
            # Geometry/flow books are cached across equal operating points;
            # attained states must be new per-hour objects, never mutations
            # of a cached path later retained by another source hour.
            attained=dict(case)
            for side in ('supply','extract'):
                streams=[]
                for path in case[side+'_paths']:
                    zid=path['thermal_zone_id'];q=path['actual_reference_flow_m3_h']
                    temp=u['numeric_supply_temperature_c']if side=='supply'else weather.temperature_c if zid is None else temperatures[zid]
                    x=u['numeric_supply_humidity_ratio_kg_kg']if side=='supply'else xe if zid is None else previous[zid]
                    stream=dict(path,actual_temperature_c=temp,actual_humidity_ratio_kg_kg=x,actual_water_transport_kg_h=rho*q*x)
                    if side=='supply':stream['actual_unit_treatment_added_water_kg_h']=rho*q*(x-xe)
                    streams.append(stream)
                attained[side+'_paths']=streams
            device_air_books[ident]['actual_unit_external_casing']=attained
        requirements.extend(dict(physical_device_id=ident,requirement=r)for r in u['requirements'])
    external+=math.fsum((pressures[zid]['infiltration_mass_kg_h']+ri*z.balanced_outdoor_background_m3_h[k])*xe-
        (pressures[zid]['exfiltration_mass_kg_h']+ri*z.balanced_outdoor_background_m3_h[k])*results[zid]['actual_humidity_ratio_kg_kg']for zid,z in rooms.items())
    if any(d.normative_generation_loss is not None or d.steam_generation is not None and d.steam_generation.room_loss is not None for d in p.devices):
        for zid,a in results.items():a.update(normative_unit_recoverable_convective_heat_w=recovered_by_room[zid],
            unit_generation_feedback_coefficient_w_k=feedback_by_room[zid],unit_generation_reference_room_temperature_c=temperatures[zid])
    storage=math.fsum(a['storage_change_water_kg']for a in results.values());lag=math.fsum(a['previous_return_boundary_water_kg_h']for a in results.values())
    internal=math.fsum(z.internal_water_kg_h[k]for z in rooms.values())
    absorbed=math.fsum(adsorption.values())
    local_water=math.fsum(a['local_residual_humidity']['added_water_kg']-a['local_residual_humidity']['removed_water_kg']
        for zid,a in results.items() if zid in local_humidity)
    error=math.fsum([storage,-external,-module_cut_water,-source_water,ground_drain,-internal,-lag,absorbed,-local_water])
    budget=512*len(rooms)*math.ulp(max(1.,abs(storage),abs(external),abs(source_water),abs(internal),abs(lag),abs(module_cut_water),abs(ground_drain),abs(absorbed),abs(local_water)))
    if abs(error)>budget:raise ArithmeticError('Neuzavřená globální vodní kniha všech skutečných jednotek a místností.')
    return dict(hour_of_year=k+1,units=units,rooms=results,pressure=pressures,humidity_controls=controls,
        device_air_books=device_air_books,water=dict(storage_change_water_kg=storage,external_air_water_kg_h=external,
            actual_source_treatment_water_kg_h=source_water,internal_water_kg_h=internal,previous_return_boundary_water_kg_h=lag,
            global_balance_residual_kg=error,roundoff_budget_kg=budget,
            **(dict(local_treatment_water_kg_h=local_water,material_adsorption_kg_h=absorbed) if local_humidity else {}),
            **(dict(actual_ground_condensate_drain_kg_h=ground_drain)if prepared.ground_climates else {}),
            **(dict(standardized_unit_module_cut_water_kg_h=module_cut_water,
                **(dict(closure_boundary='Table4_room_air_ports_plus_explicit_M5_standardized_unit_cut_not_whole_physical_building')
                    if not any(d.heat_recovery is not None and recovery.normative_exhaust_boundary(d.heat_recovery)for d in p.devices)else {}))
                if any(d.normative_generation_loss is not None or d.recovery_flow_correction is not None for d in p.devices)else {}),
            **(dict(closure_boundary=('Table4_room_air_ports_and_M5_standardized_unit_and_total_water_cuts_no_whole_exhaust_physics_claim'
                    if any(d.normative_generation_loss is not None or d.recovery_flow_correction is not None for d in p.devices)else 'room_air_and_selected_M5_total_water_cuts_no_exterior_phase_or_whole_exhaust_physics_claim'),
                exterior_exhaust_physics_claimed=False,
                modular_exterior_unit_ids=[d.physical_device_id for d in p.devices if d.heat_recovery is not None and recovery.normative_exhaust_boundary(d.heat_recovery)])
                if any(d.heat_recovery is not None and recovery.normative_exhaust_boundary(d.heat_recovery)for d in p.devices)else {})),requirements=requirements)
