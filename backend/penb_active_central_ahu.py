"""One source-owned central device, distinct real room-water balances.

EN16798-5-1 §6.4.2 detailed branch flows/§6.4.3 one treatment stream.
This first interface selects explicitly tight balanced all-outdoor branches
and zero duct exchange. Central coils are NOT repeated at nameplate for
individual rooms. Source device budgets are split at the same flow fraction;
identical entering/requested conditions imply one identical attained state.
The original interval treatment function has an exact reviewed projection.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib,math
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_reference_ventilation import ReferenceFanDesign
from . import penb_humidity_path as moisture,penb_steam_humidity as steam
from . import penb_recirculation_design as rca

METHOD='EN16798-5-1-one-central-device-tight-all-outdoor-branches-v1'
BRANCH='central_shared_all_outdoor_balanced_no_duct_leakage_or_exchange'


class Group(Model):
    method:Literal['EN16798-5-1-one-central-device-tight-all-outdoor-branches-v1','EN16798-5-1-one-central-device-tight-balanced-return-recirculation-v1']
    physical_device_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    room_ids:list[str]=Field(min_length=1,max_length=20)
    equipment_owner_room_id:str=Field(min_length=1,max_length=100)
    flow_boundary:Literal['balanced_all_outdoor_tight_ducts_zero_exchange','balanced_supply_return_post_recovery_recirculation_tight_ducts']
    flow_boundary_basis:Basis
    return_mixing:Literal['current_air_temperature_previous_actual_water_flow_weighted']
    return_mixing_basis:Basis
    humidity_control:Literal['intersection_of_served_room_supply_limits','source_selected_critical_room']
    critical_room_id:str | None=None
    humidity_control_basis:Basis
    auxiliary_allocation:Literal['actual_supply_flow_fraction_zero_flow_standby_to_equipment_owner']
    auxiliary_allocation_basis:Basis
    reference_fan_design:ReferenceFanDesign | None=Field(default=None,exclude_if=lambda v:v is None)
    recirculation:rca.Control | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def unique_rooms(self):
        if self.recirculation is not None:
            if self.reference_fan_design is not None:
                raise ValueError('Recirkulační jednotka má vlastní společný jmenovitý průtok a počet ventilátorů.')
            if self.method!=rca.METHOD or self.flow_boundary!='balanced_supply_return_post_recovery_recirculation_tight_ducts':
                raise ValueError('Recirkulace potřebuje vlastní skutečnou metodu a průtokovou hranici.')
            if set(self.recirculation.actual_supply_flow_by_zone)!=set(self.room_ids) or set(self.recirculation.design_required_outdoor_flow_by_zone)!=set(self.room_ids):
                raise ValueError('Recirkulační průtoky musí přesně pokrývat skutečný inventář větví.')
            if any(math.fsum(self.recirculation.actual_supply_flow_by_zone[z][k]for z in self.room_ids)>self.recirculation.nominal_supply_flow_m3_h+1e-10 for k in range(8760)):
                raise ValueError('Společná recirkulační jednotka překročila vlastní skutečný jmenovitý průtok.')
        elif self.method!=METHOD or self.flow_boundary!='balanced_all_outdoor_tight_ducts_zero_exchange' or len(self.room_ids)<2:
            raise ValueError('Dosavadní venkovní centrální větev vyžaduje svůj původní rozsah a nejméně dvě místnosti.')
        if len(set(self.room_ids))!=len(self.room_ids)or any(not s or len(s)>100 for s in self.room_ids):
            raise ValueError('Central device branches must have unique real room IDs.')
        if self.equipment_owner_room_id not in self.room_ids:raise ValueError('The central equipment source owner must be one of its real served rooms.')
        if self.humidity_control=='source_selected_critical_room':
            if self.critical_room_id not in self.room_ids:raise ValueError('A critical-room controller needs its documented real room ID.')
        elif self.critical_room_id is not None:raise ValueError('An intersection controller has no implicit critical-room override.')
        return self


# These are device operands, not room moisture/storage operands. Only the
# designated source owner declares a physical component/nameplate budget.
DEVICE_FIELDS=('control_basis','supply_target_temperature_c','sensible_recovery_efficiency',
    'moisture_recovery_efficiency','recovery_operation_fraction','recovery_basis',
    'cooling_coil','heating_coil','heating_coil_position','heating_coil_position_basis',
    'humidifier','steam_generation','adiabatic_reheat_service','adiabatic_reheat_allocation_basis',
    'dehumidification_reheat_service','dehumidification_reheat_allocation_basis',
    'supply_fan_temperature_rise_k','fan_heat_basis','fan_heat_method','fan_heat_fraction_to_supply',
    'fan_heat_fraction_basis','fan_energy_accounting','auxiliary_electricity_kwh',
    'auxiliary_accounting','auxiliary_basis')


def groups(profile):return profile.central_groups or []


def inventory(profile):
    result={}
    for g in groups(profile):
        for z in g.room_ids:
            if z in result:raise ValueError('A room cannot be served by two overlapping central device groups.')
            result[z]=g
    return result


def validate(profile,case,services,fan_book):
    lookup=inventory(profile);rooms={z.zone_id:z for z in profile.zones}
    if bool(lookup)!=any(z.flow_scope in (BRANCH,rca.BRANCH) for z in profile.zones):
        raise ValueError('Central branch scope and physical central group inventory must be present together.')
    if lookup and profile.moisture_network is None:
        raise ValueError('A shared central return requires the simultaneous real-room moisture network.')
    if len({g.physical_device_id for g in groups(profile)})!=len(groups(profile)):
        raise ValueError('A physical central device cannot be duplicated by its group ID.')
    native={z.id:z for z in case.zones}
    for zid,z in rooms.items():
        if (z.flow_scope in (BRANCH,rca.BRANCH))!=(zid in lookup):raise ValueError('Each central branch must belong to exactly one physical device.')
        if zid in lookup and (z.flow_scope==rca.BRANCH)!=(lookup[zid].recirculation is not None):
            raise ValueError('Recirkulační metoda zóny neodpovídá její skutečné centrální jednotce.')
    for g in groups(profile):
        if set(g.room_ids)-set(rooms):raise ValueError('A central device branch is absent from the actual room source inventory.')
        owner=rooms[g.equipment_owner_room_id]
        if len({rooms[z].site_altitude_m for z in g.room_ids})!=1:raise ValueError('A shared volumetric central stream needs one source site density.')
        reference_flags={services['zones'][z].get('residential') for z in g.room_ids}
        if profile.role!='actual' and len(reference_flags)>1:
            raise ValueError('Mixed residential/nonresidential reference recovery requires separate prescribed reference devices, not one averaged legal parameter.')
        for zid in g.room_ids:
            z=rooms[zid]
            if any((a.month,a.hour_ending,a.temperature_c)!=(b.month,b.hour_ending,b.temperature_c)
                   for a,b in zip(native[zid].hours,native[owner.zone_id].hours)):
                raise ValueError('Central branches must share the same actual outdoor clock/temperature.')
            if zid==owner.zone_id:continue
            if (any(getattr(z,key)is not None for key in ('cooling_coil','heating_coil','humidifier','steam_generation'))
                    or z.sensible_recovery_efficiency or z.moisture_recovery_efficiency
                    or any(z.supply_fan_temperature_rise_k)or any(z.auxiliary_electricity_kwh)):
                raise ValueError('Only the one central equipment owner can declare physical coil/humidifier/recovery/fan/auxiliary budgets; a branch cannot duplicate them.')
        if owner.fan_heat_method=='existing_fan_book_sensible_fraction':
            if not isinstance(fan_book,dict)or any(not isinstance(fan_book.get(z),list)or len(fan_book[z])!=8760 for z in g.room_ids):
                raise ValueError('Central fan heat requires the exact whole source fan book across all branches.')
            rho=moisture._density(owner.site_altitude_m,293.)
            for k in range(8760):
                q=math.fsum(rca.branch_flow(g,services,z)[k]for z in g.room_ids)
                e=math.fsum(fan_book[z][k]for z in g.room_ids)
                if not math.isfinite(e)or e<0:raise ValueError('Central fan source energy must be finite and nonnegative.')
                expected=e*owner.fan_heat_fraction_to_supply/(rho*q*moisture.AHU_AIR_CAPACITY_KWH_KG_K)if q else 0.
                if not math.isclose(expected,owner.supply_fan_temperature_rise_k[k],rel_tol=1e-10,abs_tol=1e-10):
                    raise ValueError('Central fan heat must use the aggregate electricity once over aggregate actual flow.')
    return lookup


def views(profile,services):
    """Precompute one exact partition of each8760 capacity/auxiliary budget."""
    rooms={z.zone_id:z for z in profile.zones};out={};fractions={}
    for g in groups(profile):
        owner=rooms[g.equipment_owner_room_id]
        total=[math.fsum(rca.branch_flow(g,services,z)[k]for z in g.room_ids)for k in range(8760)]
        for zid in g.room_ids:
            q=rca.branch_flow(g,services,zid);f=[q[k]/total[k]if total[k]else 0. for k in range(8760)]
            changes={key:getattr(owner,key)for key in DEVICE_FIELDS};changes['source_basis']=g.source_basis
            for key in ('heating_coil','cooling_coil'):
                coil=getattr(owner,key)
                changes[key]=coil.model_copy(update={'available_useful_capacity_kw':[
                    v*f[k]for k,v in enumerate(coil.available_useful_capacity_kw)]})if coil is not None else None
            changes['auxiliary_electricity_kwh']=[e*(f[k]if total[k]else float(zid==owner.zone_id))
                for k,e in enumerate(owner.auxiliary_electricity_kwh)]
            out[zid]=rooms[zid].model_copy(update=changes);fractions[zid]=f
    return out,fractions


def _boundary(c,z,h,tair,flow,extra,prev,k,adjacent,residual_control=None):
    return moisture.ZoneHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
        air_volume_m3=z.air_volume_m3,site_altitude_m=z.site_altitude_m,air_temperature_c=tair,
        previous_humidity_ratio_kg_kg=prev,minimum_relative_humidity_percent=z.minimum_zone_rh_percent[k],
        maximum_relative_humidity_percent=z.maximum_zone_rh_percent[k],
        outdoor=moisture.OutdoorAir(temperature_c=h.temperature_c,relative_humidity_percent=c.outdoor_relative_humidity_percent[k],source_basis=c.humidity_climate_basis),
        mechanical_flow_m3_h=flow,infiltration_and_other_outdoor_flow_m3_h=extra,adjacent_air=adjacent,
        internal_water_kg_h=z.internal_water_kg_h[k],material_absorption=(residual_control.material if residual_control else moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.)))


def common_state(c,g,*,native,thermal,services,background,previous,k,n,incoming,local_humidity=None,room_first_assignments=None):
    rooms={z.zone_id:z for z in c.zones};owner=rooms[g.equipment_owner_room_id]
    q={z:services['zones'][z]['mechanical_flow_m3_h'][k]for z in g.room_ids};total=math.fsum(q.values())
    h=native[owner.zone_id].hours[n]
    if not total:return dict(before_t=h.temperature_c,before_x=0.,required_min=0.,required_max=.5,
        total_flow_m3_h=0.,return_temperature_c=None,return_humidity_ratio_kg_kg=None,room_requests={})
    return_t=math.fsum(q[z]*thermal['hourly'][k]['zones'][z]['air_temperature_c']for z in g.room_ids)/total
    return_x=math.fsum(q[z]*previous[z]for z in g.room_ids)/total
    xe=moisture.humidity_ratio(h.temperature_c,c.outdoor_relative_humidity_percent[k],101325.)
    r=owner.recovery_operation_fraction[k]
    before_t=h.temperature_c+owner.sensible_recovery_efficiency*r*(return_t-h.temperature_c)
    before_x=xe+owner.moisture_recovery_efficiency*r*(return_x-xe)
    if before_x>moisture.humidity_ratio(before_t,100.,101325.)+1e-10:
        raise ValueError('The common central recovery outlet needs a selected condensation/frost method.')
    from .penb_fitout_active_humidity import supply_limits
    first = {zid: control for zid, control in (local_humidity or {}).items() if zid in q and q[zid]
        and control.acts_before_supply}
    baseline_x = sensible_baseline_humidity(owner, k, total, before_t, before_x) if first else None
    need={}
    for zid in g.room_ids:
        if not q[zid]:continue
        z=rooms[zid];adjacent=[moisture.AdjacentAir(zone_id=d,flow_m3_h=f,
            previous_hour_humidity_ratio_kg_kg=previous[d],source_basis=c.moisture_network.source_basis)
            for d,f in incoming[zid].items()]
        boundary=_boundary(c,z,native[zid].hours[n],thermal['hourly'][k]['zones'][zid]['air_temperature_c'],
            q[zid],background[zid][k],previous[zid],k,adjacent,(local_humidity or {}).get(zid))
        # Eq78/79's untreated-air add/remove requests are NOT an interval:
        # if humidification is needed, its minimum request exceeds xe while
        # its zero dehumidification request still equals xe. Invert the
        # actual Eq80 room balance for the common-controller feasible range.
        need[zid], applied = supply_limits(boundary, q[zid], control=first.get(zid), baseline_x=baseline_x, outdoor_x=xe)
        if zid in first and room_first_assignments is not None:
            room_first_assignments[zid] = applied
    chosen=({g.critical_room_id:need[g.critical_room_id]}if g.humidity_control=='source_selected_critical_room'and g.critical_room_id in need else need)
    if g.humidity_control=='source_selected_critical_room'and g.critical_room_id not in need:
        raise ValueError('The selected critical room has no airflow while its common central unit operates; supply another explicit controller.')
    low=max(v[0]for v in chosen.values());high=min(v[1]for v in chosen.values())
    if low>high+1e-12:raise ValueError('Common central humidity targets conflict across real rooms; supply a documented critical-room or separate terminal controller.')
    return dict(before_t=before_t,before_x=before_x,required_min=low,required_max=high,
        total_flow_m3_h=total,return_temperature_c=return_t,return_humidity_ratio_kg_kg=return_x,
        room_requests=need)


def sensible_baseline_humidity(owner, hour, total_flow, before_t, before_x):
    from .penb_active_ahu_annual import cooling_hour

    return cooling_hour(owner.cooling_coil, index=hour, flow_m3_h=total_flow,
        density_kg_m3=moisture._density(owner.site_altitude_m, 293.), before_c=before_t, before_x=before_x,
        ahu_target_c=owner.supply_target_temperature_c[hour] - owner.supply_fan_temperature_rise_k[hour],
        maximum_supply_x=.5)['humidity_ratio_kg_kg']


def hour(c,g,*,native,thermal,services,extra,previous,k,n,incoming,branch_views,fractions,local_humidity=None):
    if g.recirculation is not None:
        from .penb_active_recirculation_main import hour as recirculated_hour
        return recirculated_hour(c,g,native=native,thermal=thermal,services=services,extra=extra,
            previous=previous,k=k,n=n,incoming=incoming,branch_views=branch_views,fractions=fractions,local_humidity=local_humidity)
    room_first = {}
    state=common_state(c,g,native=native,thermal=thermal,services=services,background=extra,
        previous=previous,k=k,n=n,incoming=incoming,local_humidity=local_humidity,room_first_assignments=room_first)
    controls = {**(local_humidity or {}), **room_first}
    records={};actuals={}
    for zid in g.room_ids:
        z=branch_views[zid]
        if z.humidifier is not None:
            f=fractions[zid][k];changes={'maximum_water_kg_h':z.humidifier.maximum_water_kg_h*f}
            if isinstance(z.humidifier,moisture.AdiabaticHumidifier):
                changes.update(design_water_kg_h=z.humidifier.design_water_kg_h*f,design_airflow_m3_h=z.humidifier.design_airflow_m3_h*f)
            z=z.model_copy(update={'humidifier':z.humidifier.model_copy(update=changes)})
        adjacent=[moisture.AdjacentAir(zone_id=d,flow_m3_h=f,previous_hour_humidity_ratio_kg_kg=previous[d],
            source_basis=c.moisture_network.source_basis)for d,f in incoming[zid].items()]
        record,actual=predict_branch(c,z,native[zid].hours[n],thermal['hourly'][k]['zones'][zid]['air_temperature_c'],
            services['zones'][zid]['mechanical_flow_m3_h'],extra[zid],previous[zid],k,
            moisture._density(z.site_altitude_m,293.),c.role,adjacent_air=adjacent,central_stream=state,residual_control=controls.get(zid))
        record['central_device_id']=g.physical_device_id;record['central_actual_flow_fraction']=fractions[zid][k]
        records[zid]=record;actuals[zid]=actual
    running=[r for r in records.values()if r['operation']=='active']
    for key in ('supply_temperature_c','supply_humidity_ratio_kg_kg'):
        if running and max(r[key]for r in running)-min(r[key]for r in running)>1e-10:
            raise ArithmeticError('Shared central branches acquired different attained supply states.')
    owner=next(z for z in c.zones if z.zone_id==g.equipment_owner_room_id)
    heat=math.fsum(r['served_heating_kwh']for r in records.values());cold=math.fsum(r['served_cooling_kwh']for r in records.values())
    water=math.fsum(moisture._density(owner.site_altitude_m,293.)*services['zones'][z]['mechanical_flow_m3_h'][k]*(r['supply_humidity_ratio_kg_kg']-r['cooling_request_details']['humidity_ratio_kg_kg']) for z,r in records.items()if r['operation']=='active')
    if heat>(owner.heating_coil.available_useful_capacity_kw[k]if owner.heating_coil else 0.)+1e-9:
        raise ArithmeticError('The shared physical heater capacity was counted more than once.')
    if cold>(owner.cooling_coil.available_useful_capacity_kw[k]if owner.cooling_coil else 0.)+1e-9:
        raise ArithmeticError('The shared physical cooling capacity was counted more than once.')
    if water>(owner.humidifier.maximum_water_kg_h if owner.humidifier else 0.)+1e-9:
        raise ArithmeticError('The shared physical steam production capacity was counted more than once.')
    audit=dict(hour_of_year=k+1,physical_device_id=g.physical_device_id,common=state,
        served_heating_kwh=heat,served_cooling_kwh=cold,generated_humidifier_water_kg=water,
        common_supply_temperature_c=running[0]['supply_temperature_c']if running else None,
        common_supply_humidity_ratio_kg_kg=running[0]['supply_humidity_ratio_kg_kg']if running else None,
        one_physical_capacity_budget=True)
    return records,actuals,audit


def predict_branch(c,z,h,tair,q,extra,prev,k,rho,role,*,adjacent_air=None,central_stream=None,residual_control=None):
    from .penb_active_ahu_annual import cooling_hour,heating_hour
    boundary=moisture.ZoneHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
        air_volume_m3=z.air_volume_m3,site_altitude_m=z.site_altitude_m,air_temperature_c=tair,
        previous_humidity_ratio_kg_kg=prev,minimum_relative_humidity_percent=z.minimum_zone_rh_percent[k],
        maximum_relative_humidity_percent=z.maximum_zone_rh_percent[k],
        outdoor=moisture.OutdoorAir(temperature_c=h.temperature_c,relative_humidity_percent=c.outdoor_relative_humidity_percent[k],source_basis=c.humidity_climate_basis),
        mechanical_flow_m3_h=q[k],infiltration_and_other_outdoor_flow_m3_h=extra[k],adjacent_air=adjacent_air or [],
        internal_water_kg_h=z.internal_water_kg_h[k],material_absorption=(residual_control.material if residual_control else moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.)))
    need=moisture.zone_need(boundary);xe=need['outdoor_humidity_ratio_kg_kg'];r=z.recovery_operation_fraction[k]
    before_t=central_stream['before_t']
    before_x=central_stream['before_x']
    if before_x>moisture.humidity_ratio(before_t,100.,101325.)+1e-10:
        raise ValueError('The selected recovery outlet is supersaturated; a documented condensation/frost recovery stage is required before downstream reheating.')
    required_min=central_stream['required_min'];required_max=central_stream['required_max']
    if q[k]==0:
        actual=moisture.zone_actual(moisture.ActualZoneHour(boundary=boundary,treatment='unconditioned'),residual_control=residual_control)
        record=dict(hour_of_year=k+1,month=h.month,hour_ending=h.hour_ending,operation='off',
            supply_temperature_c=h.temperature_c,supply_humidity_ratio_kg_kg=xe,
            requested_heating_kwh=0.,served_heating_kwh=0.,requested_cooling_kwh=0.,served_cooling_kwh=0.,
            coil_useful_heat_by_service_kwh=dict(heating=0.,humidity=0.),coil_cooling_by_service_kwh=dict(cooling=0.,humidity=0.),
            coil_unallocated_reheat_kwh=0.,
            steam_electricity_kwh=0.,humidifier_pump_electricity_kwh=0.,unmet_heating_kwh=0.,unmet_cooling_kwh=0.,unmet_humidification_water_kg=0.,
            auxiliary_ventilation_electricity_kwh=z.auxiliary_electricity_kwh[k] if z.auxiliary_accounting=='additional_ventilation_electricity' else 0.,
            actual_zone=actual,purpose_allocation_accepted=True)
    else:
        if required_min is None or required_max is None or min(required_min,required_max)<0 or max(required_min,required_max)>.5:
            raise ValueError('Mechanical moisture request is outside physical single-stream range; provide another selected device/airflow method.')
        target=z.supply_target_temperature_c[k]-z.supply_fan_temperature_rise_k[k]
        cold=cooling_hour(z.cooling_coil,index=k,flow_m3_h=q[k],density_kg_m3=rho,before_c=before_t,before_x=before_x,
            ahu_target_c=target,maximum_supply_x=required_max)
        if z.cooling_coil is None:
            # No fictitious device: unmet moisture is visible in achieved zone state.
            cold['unmet_cooling_kwh']=0.
        xcooled=cold['humidity_ratio_kg_kg'];tcooled=cold['temperature_c'];mass=rho*q[k]
        water_need=mass*max(required_min-xcooled,0.) if z.humidifier is not None else 0.
        water_served=min(water_need,z.humidifier.maximum_water_kg_h) if z.humidifier is not None else 0.
        achieved_min=xcooled+water_served/mass
        delta_hu=water_served*moisture.AHU_EVAPORATION_KWH_KG/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if isinstance(z.humidifier,moisture.AdiabaticHumidifier) else 0.
        heater=heating_hour(z.heating_coil,index=k,flow_m3_h=q[k],density_kg_m3=rho,
            cooled_c=tcooled,humidity_temperature_drop_k=delta_hu,target_c=target,
            position=z.heating_coil_position or 'after_humidifier')
        heat_request=heater['requested_kwh'];heat=heater['served_kwh']
        before_humidity_t=tcooled+heat/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if z.heating_coil_position=='before_humidifier' else tcooled
        component_before=moisture.AirState(temperature_c=before_humidity_t if z.heating_coil_position=='before_humidifier' else before_t,
            humidity_ratio_kg_kg=xcooled if z.heating_coil_position=='before_humidifier' else before_x)
        ahu=moisture.AirTreatmentHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
            site_altitude_m=z.site_altitude_m,airflow_m3_h=q[k],flow_scope=z.flow_scope,
            before_cooling=component_before,
            cooling_outlet=None if z.heating_coil_position=='before_humidifier' else moisture.AirState(temperature_c=tcooled,humidity_ratio_kg_kg=xcooled),
            cooling_outlet_source=None if z.heating_coil_position=='before_humidifier' else z.source_basis,
            minimum_supply_humidity_ratio_kg_kg=achieved_min,humidifier=z.humidifier,
            heater_target_temperature_c=before_humidity_t-delta_hu if z.heating_coil_position=='before_humidifier' else max(target,tcooled-delta_hu),
            actual_heater_thermal_kwh=0. if z.heating_coil_position=='before_humidifier' else heat,heater_result_source=z.source_basis,
            supply_fan_temperature_rise_k=z.supply_fan_temperature_rise_k[k],fan_heat_result_source=z.fan_heat_basis,
            fan_heat_boundary='downstream_of_heater_not_in_upstream_states',fan_energy_accounting='separate_existing_ventilation_ledger',generator_energy=[])
        treated=moisture.air_treatment(ahu)
        supply_t=treated['final_supply_temperature_c'];supply_x=treated['final_supply_humidity_ratio_kg_kg']
        actual_input=moisture.ActualZoneHour(boundary=boundary,treatment='central',
            actual_mechanical_supply_humidity_ratio_kg_kg=supply_x,actual_device_source=z.source_basis)
        actual=moisture.zone_actual(actual_input,residual_control=residual_control)
        steam_electric=0.;steam_receipt=None
        if z.steam_generation is not None:
            sg=z.steam_generation;steam_role='actual' if role=='actual' else role+'_reference'
            recovery=(steam.ActualRecoveryBoundary(method='source-prescribed-actual-moisture-recovery-boundary',role='actual',
                applied_moisture_recovery_efficiency=z.moisture_recovery_efficiency,before_steam_humidity_ratio_kg_kg=xcooled,source_basis=z.recovery_basis)
                if role=='actual' else steam.ReferenceRecoveryBoundary(method='source-prescribed-reference-moisture-recovery-boundary',role=steam_role,
                    applied_moisture_recovery_efficiency=.20,before_steam_humidity_ratio_kg_kg=xcooled,source_basis=z.recovery_basis))
            sr=steam.calculate(steam.ElectricSteamHour(role=steam_role,generator_component_id=c.system_id+':'+z.zone_id+':steam',
                source_basis=sg.source_basis,actual_moisture=actual_input,performance=sg.performance,energy_method=sg.energy_method,
                moisture_recovery=recovery,air_boundary=steam.PrescribedAirBoundary(method='conventional-AHU-isothermal-steam-source-prescribed-supply-air',
                    role=steam_role,zone_id=z.zone_id,hour=k+1,flow_scope=z.flow_scope,
                    steam_stage_temperature_c=before_humidity_t,final_zone_supply_temperature_c=supply_t,source_basis=z.source_basis,
                    additional_room_sensible_gain_w=z.additional_room_convective_gain_w[k],room_sensible_gain_source=z.room_heat_basis),
                auxiliaries=[],generator_accounting='standalone_humidity_generator_excludes_other_AHU_energy'))
            if sr['requirements']:raise ValueError('Incomplete selected steam generation/room boundary: '+str(sr['requirements']))
            steam_electric=sr['generator_electricity_kwh']
            steam_receipt=dict(method=sr['energy_method'],applied_efficiency=sr['performance_parameter']['applied_efficiency'],
                generated_water_kg=sr['water_ledger']['en16798_generated_steam_kg'])
        # Purpose is not inferred from the physical symbol Q_H. A
        # controlled-RH coil can require a subsequent external reheat;
        # until its end-use boundary is sourced, keep it unallocated.
        dehum_reheat_request=mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K*max(min(before_t,target)-tcooled,0.)
        dehum_reheat_request=min(heat_request,dehum_reheat_request) if cold['dehumidification_kwh']>1e-12 else 0.
        delivered_ratio=heat/heat_request if heat_request else 0.
        dehum_reheat=dehum_reheat_request*delivered_ratio
        adiabatic_reheat=min(max(heat_request-dehum_reheat_request,0.),water_served*moisture.AHU_EVAPORATION_KWH_KG)*delivered_ratio
        humidity_reheat=(adiabatic_reheat if z.adiabatic_reheat_service=='humidity' else 0.)
        if z.dehumidification_reheat_service=='humidity':humidity_reheat+=dehum_reheat
        unallocated=dehum_reheat if z.dehumidification_reheat_service is None else 0.
        ordinary_heat=heat-humidity_reheat-unallocated
        if -1e-12<ordinary_heat<0:ordinary_heat=0. # binary subtraction of exact request partitions only
        if ordinary_heat<0:raise ValueError('Useful AHU heat was assigned to end uses more than once.')
        record=dict(hour_of_year=k+1,month=h.month,hour_ending=h.hour_ending,operation='active',
            supply_temperature_c=supply_t,supply_humidity_ratio_kg_kg=supply_x,
            before_coils_temperature_c=before_t,before_coils_humidity_ratio_kg_kg=before_x,
            requested_heating_kwh=heat_request,served_heating_kwh=heat,
            requested_cooling_kwh=cold['requested_total_kwh'],served_cooling_kwh=cold['total_coil_kwh'],
            coil_useful_heat_by_service_kwh=dict(heating=ordinary_heat,humidity=humidity_reheat),
            coil_unallocated_reheat_kwh=unallocated,
            coil_cooling_by_service_kwh=dict(cooling=cold['cooling_kwh'],humidity=cold['dehumidification_kwh']),
            steam_electricity_kwh=steam_electric,steam_generation_receipt=steam_receipt,
            humidifier_pump_electricity_kwh=treated['humidifier_auxiliary_electricity_kwh'],
            auxiliary_ventilation_electricity_kwh=z.auxiliary_electricity_kwh[k] if z.auxiliary_accounting=='additional_ventilation_electricity' else 0.,
            unmet_heating_kwh=max(heat_request-heat,0.),unmet_cooling_kwh=cold['unmet_cooling_kwh'],
            unmet_humidification_water_kg=water_need-water_served,actual_zone=actual,
            purpose_allocation_accepted=cold['purpose_allocation_accepted'],cooling_request_details=cold)
    return record,actual


def cooling_source_ports(active,ahu_result,physical,services,role,*,source_calculator,current_physical_sha,current_services_sha):
    """One compressor/controls call for the shared coil, then source allocation.

    Heat-source distribution is still per documented branch. A single
    physical compressor cannot acquire a separate full capacity/standby input
    because its coil port was attributed to several real rooms.
    """
    from .penb_active_ahu_models import digest
    profile=active.ahu[role];supplies={p.zone_id:p for p in active.coil_supplies[role]}
    allocated={};sources={}
    for g in groups(profile):
        owner=supplies[g.equipment_owner_room_id]
        for zid in g.room_ids:
            if supplies[zid].cooling_emission_efficiency!=1.:
                raise ValueError('A central coil does not have a second room-emission loss.')
            if zid!=g.equipment_owner_room_id and supplies[zid].cooling_method!='absent_no_cooling_or_dehumidification':
                raise ValueError('One shared central cooling generator must be declared only at its equipment owner; other branches retain no duplicate source/standby controls.')
            allocated[zid]=[]
        records=[]
        for k in range(8760):
            useful={z:math.fsum(ahu_result['zones'][z]['hourly'][k]['coil_cooling_by_service_kwh'].values())for z in g.room_ids}
            need={z:useful[z]/supplies[z].cooling_distribution_efficiency for z in g.room_ids}
            total=math.fsum(useful.values());source_need=math.fsum(need.values())
            fluids={ahu_result['zones'][z]['hourly'][k].get('cooling_request_details',{}).get('actual_fluid_inlet_c')for z in g.room_ids if useful[z]}
            if len(fluids)>1:raise ValueError('One shared central cooling coil cannot have different attained common-fluid temperatures.')
            h=dict(cooling_request_details=dict(actual_fluid_inlet_c=next(iter(fluids))if fluids else None),
                coil_cooling_by_service_kwh={use:math.fsum(ahu_result['zones'][z]['hourly'][k]['coil_cooling_by_service_kwh'][use]
                    for z in g.room_ids) for use in ('cooling','humidity')},
                cooling_source_service_fraction=(math.fsum(ahu_result['zones'][z]['hourly'][k]['coil_cooling_by_service_kwh']['cooling']
                    / supplies[z].cooling_distribution_efficiency for z in g.room_ids)/source_need if source_need else 1.))
            electricity,record=source_calculator(owner,active=active,physical=physical,role=role,
                zid=g.physical_device_id,n=k,h=h,total=total,source_need=source_need,
                current_physical_sha=current_physical_sha,current_services_sha=current_services_sha)
            records.append(record);source_sha=digest(record)
            service_power = record.get('coil_service_electricity_kwh')
            requests = {use:{z:ahu_result['zones'][z]['hourly'][k]['coil_cooling_by_service_kwh'][use]
                /supplies[z].cooling_distribution_efficiency for z in g.room_ids} for use in service_power} if service_power else {}
            totals = {use:math.fsum(values.values()) for use,values in requests.items()}
            for zid in g.room_ids:
                fraction=need[zid]/source_need if source_need else float(zid==g.equipment_owner_room_id)
                split = {use:value*(requests[use][zid]/totals[use] if totals[use] else float(zid==g.equipment_owner_room_id))
                    for use,value in service_power.items()} if service_power else None
                assigned = math.fsum(split.values()) if split is not None else electricity*fraction
                allocated[zid].append(dict(method='source-owned-central-cooling-branch-allocation',
                    physical_device_id=g.physical_device_id,hour_of_year=k+1,
                    physical_source_result_sha256=source_sha,allocation_basis='actual_before-generation_branch_heat_request_or_unique_standby_owner',
                    branch_generator_heat_request_kwh=need[zid],source_heat_request_kwh=source_need,
                    fraction=fraction,allocated_electricity_kwh=assigned,
                    total_electricity_kwh=assigned,source_count=0,
                    **(dict(coil_service_electricity_kwh=split) if split is not None else {}),
                    source_record_location='central_cooling_source_records/'+g.physical_device_id,
                    physical_source_declared_once=True))
            if not math.isclose(math.fsum(allocated[z][-1]['allocated_electricity_kwh']for z in g.room_ids),electricity,rel_tol=1e-12,abs_tol=1e-12):
                raise ArithmeticError('Central cooling carrier input was not conserved across its branch allocations.')
        sources[g.physical_device_id]=records
    return allocated,sources
