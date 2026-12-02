"""One actual central coil/humidifier budget before any duct distribution.

Reuses the existing predictive heater/cooling coil, attained air-treatment
component and declared steam generation boundary. No virtual room, room
volume, duplicated per-terminal nameplate or source electricity is invented.
The actual room-water/pressure calculation remains a downstream consumer.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator,field_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_active_ahu_annual as annual
from . import penb_humidity_path as moisture
from .penb_active_recirculation_main import steam_generation
from . import penb_steam_carrier as steam_carrier
from . import penb_m5_coil_boundary as m5_coil

METHOD='EN16798-one-physical-central-treatment-stream-v1'


class Request(Model):
    method:Literal['EN16798-one-physical-central-treatment-stream-v1']
    source_basis:Basis
    physical_device_id:str=Field(min_length=1,max_length=100)
    equipment_owner_room_id:str=Field(min_length=1,max_length=100)
    role:Literal['actual','classification','requirement']
    hour_of_year:Annotated[int,Field(strict=True,ge=1,le=8760)]
    site_altitude_m:Annotated[Number,Field(ge=-500,le=9000)]
    actual_unit_supply_flow_m3_h:Annotated[Number,Field(ge=0,le=1e7)]
    actual_flow_basis:Basis
    actual_before_coils:moisture.AirState
    upstream_state_basis:Basis
    required_minimum_supply_humidity_ratio_kg_kg:Annotated[Number,Field(ge=0,le=.5)]
    required_maximum_supply_humidity_ratio_kg_kg:Annotated[Number,Field(ge=0,le=.5)]
    humidity_request_basis:Basis
    required_final_supply_temperature_c:Annotated[Number,Field(ge=-80,le=80)] | None
    temperature_control_basis:Basis
    cooling_coil:annual.CoolingCoil | None
    heating_coil:annual.HeatingCoil | None
    heating_coil_position:Literal['before_humidifier','after_humidifier'] | None
    heating_coil_position_basis:Basis | None
    humidifier:moisture.Humidifier | None
    steam_generation:annual.SteamGeneration | steam_carrier.Source | None
    adiabatic_reheat_service:Literal['heating','humidity'] | None
    adiabatic_reheat_allocation_basis:Basis | None
    dehumidification_reheat_service:Literal['heating','humidity'] | None
    dehumidification_reheat_allocation_basis:Basis | None
    actual_supply_fan_temperature_rise_k:Annotated[Number,Field(ge=0,le=30)]
    fan_heat_basis:Basis

    @field_validator('actual_before_coils',mode='before')
    @classmethod
    def real_air_numbers(cls,value):
        raw=value.model_dump()if isinstance(value,moisture.AirState)else value
        if isinstance(raw,dict)and any(isinstance(v,bool)for v in raw.values()):
            raise ValueError('Skutečné operandy vzduchu nejsou booleovské příznaky.')
        return value

    @model_validator(mode='after')
    def physical_routes(self):
        uncontrolled=self.required_final_supply_temperature_c is None
        if self.cooling_coil is not None:
            noctrl_coil=self.cooling_coil.controller==m5_coil.NOCTRL
            b=self.cooling_coil.m5_intermediate_boundary
            if (b is not None and b.role!=self.role)or(noctrl_coil and self.role!='actual'):
                raise ValueError('Mezivrstva chladiče patří vlastní skutečné nebo referenční roli; nový skutečný M4 regulátor není předepsanou referencí.')
            if uncontrolled!=noctrl_coil:
                raise ValueError('NO_CTRL chladič potřebuje vlastní návaznost53a/54/61 a zdroj M4; nelze jej zaměnit s řízenou53b nebo vnějším setpointem.')
            if (b is not None and b.scope!=m5_coil.ORDERED_CHAIN
                    and (self.humidifier is not None or self.heating_coil_position=='before_humidifier')):
                raise ValueError('První vlastní B8 mezivrstva nemá souběžný zvlhčovač ani upstream ohřívač; tyto společné varianty potřebují vlastní návaznost.')
        if uncontrolled and self.dehumidification_reheat_service is not None and (self.heating_coil is None or self.cooling_coil is None):
            raise ValueError('Interní odvlhčovací dohřev potřebuje skutečný chladič a ohřívač; žádný akční člen se nevymýšlí.')
        if self.required_minimum_supply_humidity_ratio_kg_kg>self.required_maximum_supply_humidity_ratio_kg_kg:
            raise ValueError('Společný skutečný proud má konfliktní vlhkostní požadavky.')
        if (self.heating_coil is not None)!=(self.heating_coil_position is not None)or(self.heating_coil_position is not None)!=(self.heating_coil_position_basis is not None):
            raise ValueError('Skutečný ohřívač potřebuje vlastní polohu a zdroj; nepoužitá poloha zůstává prázdná.')
        if isinstance(self.humidifier,moisture.SteamHumidifier)!=(self.steam_generation is not None):
            raise ValueError('Jeden parní zvlhčovač potřebuje právě jeden vlastní zdroj páry.')
        carrier_source=isinstance(self.steam_generation,steam_carrier.Source)
        if carrier_source and (self.role!='actual'or self.humidifier is None or self.humidifier.energy_carrier!=self.steam_generation.energy_carrier):
            raise ValueError('Samostatný parní energonositel patří vlastní skutečné roli a stejnému zvlhčovači.')
        if isinstance(self.humidifier,moisture.SteamHumidifier)and self.humidifier.energy_carrier!='electricity'and not carrier_source:
            raise ValueError('Vybraná zdrojová větev páry je elektrická; vnější pára potřebuje vlastní metodu.')
        if self.steam_generation is not None and not carrier_source and self.steam_generation.performance.role!=('actual'if self.role=='actual'else self.role+'_reference'):
            raise ValueError('Skutečný parní zdroj a jeho účinnost musí patřit stejné skutečné nebo referenční roli.')
        if ((isinstance(self.humidifier,moisture.AdiabaticHumidifier)and (not uncontrolled or self.heating_coil is not None))!=(self.adiabatic_reheat_service is not None)
                or (self.adiabatic_reheat_service is not None)!=(self.adiabatic_reheat_allocation_basis is not None)):
            raise ValueError('Adiabatické dohřívání potřebuje vlastní účel a zdroj, nevytváří se v nepoužité větvi.')
        if (self.dehumidification_reheat_service is None)!=(self.dehumidification_reheat_allocation_basis is None):
            raise ValueError('Účel dohřívání při odvlhčení potřebuje vlastní zdroj.')
        return self


def calculate(value):
    r=Request.model_validate_json(value.model_dump_json())if isinstance(value,Request)else Request.model_validate(value)
    return _evaluate_validated(r,include_input=True)


def _evaluate_validated(r,*,include_input=False):
    """Internal annual caller already validated source products and this hour.

    Public calculate always revalidates input, including mutated models.
    Do not repeat the same8760-element product arrays in every hour receipt.
    """
    source_input=dict(input=r.model_dump(mode='json'))if include_input else {}
    q=r.actual_unit_supply_flow_m3_h;k=r.hour_of_year-1;rho=moisture._density(r.site_altitude_m,293.)
    if not q:
        return dict(method=METHOD,**source_input,operation='off',actual_supply_temperature_c=None,
            actual_supply_humidity_ratio_kg_kg=None,requested_heating_kwh=0.,served_heating_kwh=0.,requested_cooling_kwh=0.,served_cooling_kwh=0.,steam_electricity_kwh=0.,
            humidifier_pump_electricity_kwh=0.,generated_humidifier_water_kg=0.,
            coil_useful_heat_by_service_kwh=dict(heating=0.,humidity=0.),coil_cooling_by_service_kwh=dict(cooling=0.,humidity=0.),
            coil_unallocated_reheat_kwh=0.,condensed_coil_water_kg=0.,actual_source_total_water_kg_h=0.,requirements=[],
            unmet_heating_kwh=0.,unmet_cooling_kwh=0.,unmet_humidification_water_kg=0.,
            air_side_first_law_residual_kwh=0.,air_side_roundoff_budget_kwh=0.,
            no_airflow_has_no_attained_supply_state=True,standby_or_fan_electricity_inferred=False,
            annual_main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
    before_t=r.actual_before_coils.temperature_c;before_x=r.actual_before_coils.humidity_ratio_kg_kg
    if before_x>moisture.humidity_ratio(before_t,100.,101325.)+1e-12:
        raise ValueError('Skutečný vstup jednotky je přesycený; vyžaduje vlastní fázový okraj.')
    required_min=r.required_minimum_supply_humidity_ratio_kg_kg;required_max=r.required_maximum_supply_humidity_ratio_kg_kg
    uncontrolled=r.required_final_supply_temperature_c is None
    target=before_t if uncontrolled else r.required_final_supply_temperature_c-r.actual_supply_fan_temperature_rise_k
    cold=annual.cooling_hour(r.cooling_coil,index=k,flow_m3_h=q,density_kg_m3=rho,before_c=before_t,before_x=before_x,
        ahu_target_c=target,maximum_supply_x=required_max)
    if r.cooling_coil is None:cold['unmet_cooling_kwh']=0.
    xcooled=cold['humidity_ratio_kg_kg'];tcooled=cold['temperature_c'];mass=rho*q
    water_need=mass*max(required_min-xcooled,0.)if r.humidifier is not None else 0.
    water_served=min(water_need,r.humidifier.maximum_water_kg_h)if r.humidifier is not None else 0.
    carrier_source=isinstance(r.steam_generation,steam_carrier.Source)
    if carrier_source:
        water_served=min(water_served,steam_carrier.maximum_water(r.steam_generation,k=k,humidifier_maximum_water_kg_h=r.humidifier.maximum_water_kg_h))
    achieved_min=xcooled+water_served/mass
    delta_hu=water_served*moisture.AHU_EVAPORATION_KWH_KG/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K)if isinstance(r.humidifier,moisture.AdiabaticHumidifier)else 0.
    #53a/67a still requests the pre-cooling temperature internally.
    # With no installed heater,84 is unmet, never supplied or purchased.
    # This is distinct from an absent external supply-temperature setpoint.
    if uncontrolled:target=before_t
    heater=annual.heating_hour(r.heating_coil,index=k,flow_m3_h=q,density_kg_m3=rho,
        cooled_c=tcooled,humidity_temperature_drop_k=delta_hu,target_c=target,
        position=r.heating_coil_position or 'after_humidifier')
    ordered_water_cap=None
    ordered_boundary=r.cooling_coil.m5_intermediate_boundary if r.cooling_coil is not None else None
    if ordered_boundary is not None and ordered_boundary.scope==m5_coil.ORDERED_CHAIN and r.humidifier is not None:
        adiabatic=isinstance(r.humidifier,moisture.AdiabaticHumidifier)
        def heater_for_water(water):
            drop=water*moisture.AHU_EVAPORATION_KWH_KG/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if adiabatic else 0.
            return annual.heating_hour(r.heating_coil,index=k,flow_m3_h=q,density_kg_m3=rho,
                cooled_c=tcooled,humidity_temperature_drop_k=drop,target_c=target,
                position=r.heating_coil_position or 'after_humidifier')
        water_served,heater,ordered_water_cap=m5_coil.ordered_water_limit(ordered_boundary,
            requested_water=water_served,mass=mass,cooled_c=tcooled,cooled_x=xcooled,
            adiabatic=adiabatic,heater_before=r.heating_coil_position=='before_humidifier',
            fan_rise=r.actual_supply_fan_temperature_rise_k,heater_for_water=heater_for_water)
        achieved_min=xcooled+water_served/mass
        delta_hu=water_served*moisture.AHU_EVAPORATION_KWH_KG/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if adiabatic else 0.
    heat_request=heater['requested_kwh'];heat=heater['served_kwh']
    before_humidity_t=tcooled+heat/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K)if r.heating_coil_position=='before_humidifier'else tcooled
    component_before=moisture.AirState(temperature_c=before_humidity_t if r.heating_coil_position=='before_humidifier'else before_t,
        humidity_ratio_kg_kg=xcooled if r.heating_coil_position=='before_humidifier'else before_x)
    ahu=moisture.AirTreatmentHour(zone_id=r.equipment_owner_room_id,hour=k+1,source_basis=r.source_basis,
        site_altitude_m=r.site_altitude_m,airflow_m3_h=q,flow_scope='central_unit_source_before_distribution',before_cooling=component_before,
        cooling_outlet=None if r.heating_coil_position=='before_humidifier'else moisture.AirState(temperature_c=tcooled,humidity_ratio_kg_kg=xcooled),
        cooling_outlet_source=None if r.heating_coil_position=='before_humidifier'else r.source_basis,
        minimum_supply_humidity_ratio_kg_kg=achieved_min,humidifier=r.humidifier,
        heater_target_temperature_c=before_humidity_t-delta_hu if r.heating_coil_position=='before_humidifier'else max(target,tcooled-delta_hu),
        actual_heater_thermal_kwh=0. if r.heating_coil_position=='before_humidifier'else heat,heater_result_source=r.source_basis,
        supply_fan_temperature_rise_k=r.actual_supply_fan_temperature_rise_k,fan_heat_result_source=r.fan_heat_basis,
        fan_heat_boundary='downstream_of_heater_not_in_upstream_states',fan_energy_accounting='separate_existing_ventilation_ledger',generator_energy=[])
    if (r.cooling_coil is not None and r.cooling_coil.m5_intermediate_boundary is not None
            and cold['total_coil_kwh']>0 and (r.heating_coil_position!='before_humidifier'
                or r.cooling_coil.m5_intermediate_boundary.scope==m5_coil.ORDERED_CHAIN)):
        ahu.m5_intermediate_boundary=r.cooling_coil.m5_intermediate_boundary
    treated=moisture.air_treatment(ahu);supply_t=treated['final_supply_temperature_c'];supply_x=treated['final_supply_humidity_ratio_kg_kg']
    selected_cooling_boundary=r.cooling_coil is not None and (r.cooling_coil.m5_intermediate_boundary is not None or r.cooling_coil.controller==m5_coil.NOCTRL)
    if selected_cooling_boundary and supply_x>moisture.humidity_ratio(supply_t,100.,101325.)+1e-12:
        raise ValueError('Skutečný konečný přívod je přesycený; interní normový požadavek nebo B8 není jeho fázovým řešením.')
    electric=0.;steam_receipt=None
    if carrier_source:
        steam_receipt=steam_carrier.calculate(r.steam_generation,k=k,generated_water_kg=water_served)
    elif r.steam_generation is not None:
        electric,steam_receipt=steam_generation(r,r.role,supply_x=supply_x,before_x=xcooled,total_flow=q)
    dehum_request=mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K*max(min(before_t,target)-tcooled,0.)
    dehum_request=min(heat_request,dehum_request)if cold['dehumidification_kwh']>1e-12 else 0.
    ratio=heat/heat_request if heat_request else 0.;dehum=dehum_request*ratio
    adiabatic=min(max(heat_request-dehum_request,0.),water_served*moisture.AHU_EVAPORATION_KWH_KG)*ratio
    humidity_heat=adiabatic if r.adiabatic_reheat_service=='humidity'else 0.
    if r.dehumidification_reheat_service=='humidity':humidity_heat+=dehum
    unallocated=dehum if r.dehumidification_reheat_service is None else 0.
    ordinary=heat-humidity_heat-unallocated
    if -1e-12<ordinary<0:ordinary=0.
    if ordinary<0:raise ArithmeticError('Společný skutečný ohřívač byl přiřazen více než jednou.')
    requirements=[]
    if unallocated>1e-12:requirements.append('source_dehumidification_reheat_end_use_unallocated')
    if heat_request-heat>1e-8:requirements.append(('uncontrolled_humidity_reheat67_unmet_without_installed_coil'if r.heating_coil is None else 'uncontrolled_internal_reheat67_capacity_unmet')if uncontrolled else 'actual_unit_heating_target_unmet')
    if cold['unmet_cooling_kwh']>1e-8:requirements.append('actual_unit_cooling_target_unmet')
    if uncontrolled and xcooled>required_max+1e-12:requirements.append('uncontrolled_dehumidification54_target_unmet')
    if water_need-water_served>1e-10:requirements.append('actual_unit_humidification_target_unmet')
    if not uncontrolled and abs(supply_t-r.required_final_supply_temperature_c)>1e-7:requirements.append('actual_unit_supply_temperature_target_unmet')
    air_change=mass*math.fsum([moisture.AHU_AIR_CAPACITY_KWH_KG_K*(supply_t-before_t),
        moisture.AHU_EVAPORATION_KWH_KG*(supply_x-before_x)])
    steam_heat=water_served*moisture.AHU_EVAPORATION_KWH_KG if isinstance(r.humidifier,moisture.SteamHumidifier)else 0.
    fan_heat=mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K*r.actual_supply_fan_temperature_rise_k
    error=math.fsum([air_change,-heat,cold['total_coil_kwh'],-steam_heat,-fan_heat])
    budget=256*math.ulp(max(1.,abs(air_change),abs(heat),cold['total_coil_kwh'],abs(steam_heat),abs(fan_heat)))
    if abs(error)>budget:raise ArithmeticError('Neuzavřená vzduchová tepelná bilance jediné skutečné jednotky.')
    result=dict(method=METHOD,**source_input,operation='active',
        actual_supply_temperature_c=supply_t,actual_supply_humidity_ratio_kg_kg=supply_x,
        requested_heating_kwh=heat_request,served_heating_kwh=heat,requested_cooling_kwh=cold['requested_total_kwh'],
        unmet_heating_kwh=max(heat_request-heat,0.),unmet_cooling_kwh=cold['unmet_cooling_kwh'],unmet_humidification_water_kg=water_need-water_served,
        served_cooling_kwh=cold['total_coil_kwh'],coil_useful_heat_by_service_kwh=dict(heating=ordinary,humidity=humidity_heat),
        coil_unallocated_reheat_kwh=unallocated,coil_cooling_by_service_kwh=dict(cooling=cold['cooling_kwh'],humidity=cold['dehumidification_kwh']),
        steam_electricity_kwh=electric,steam_generation_receipt=steam_receipt,
        humidifier_pump_electricity_kwh=treated['humidifier_auxiliary_electricity_kwh'],
        generated_humidifier_water_kg=water_served,condensed_coil_water_kg=mass*(before_x-xcooled),
        actual_source_total_water_kg_h=mass*(supply_x-before_x),cooling_request_details=cold,requirements=requirements,
        actual_air_side_energy_change_kwh=air_change,air_side_first_law_residual_kwh=error,air_side_roundoff_budget_kwh=budget,
        air_side_balance_scope='M5 air heat/water; source carrier conversion and separately accounted fan/pump electricity are distinct',
        purpose_allocation_accepted=cold['purpose_allocation_accepted']and not unallocated,
        room_water_storage_or_ideal_need_added=False,one_actual_total_flow_capacity_budget=True,
        fan_electricity_added=False,generation_carrier_heat_inferred=False,
        annual_main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
    if carrier_source:
        result['steam_non_electric_carrier_inputs_kwh']={steam_receipt['energy_carrier']:steam_receipt['carrier_input_kwh']}
    if r.cooling_coil is not None and r.cooling_coil.m5_intermediate_boundary is not None:
        boundary=r.cooling_coil.m5_intermediate_boundary
        result.update(m5_coil_intermediate_boundary_selected=True,
            m5_coil_intermediate_approximation_applied=(cold['total_coil_kwh']>0
                if boundary.scope==m5_coil.ORDERED_CHAIN else ahu.m5_intermediate_boundary is not None),
            final_SUP_existing_physical_saturation_checked=True)
        if boundary.scope==m5_coil.ORDERED_CHAIN:
            result['ordered_M5_treatment_chain']=dict(
                stages=['cooling','heating','humidification','fan'] if r.heating_coil_position=='before_humidifier'
                    else ['cooling','humidification','heating','fan'],
                B8_water_state_carried_from_cooling_cut_without_exact_intermediate_phase_claim=True,
                upstream_reheater_actual_heat_used=r.heating_coil_position=='before_humidifier',
                source_and_water_counted_once=True)
            if ordered_water_cap is not None:result['ordered_M5_treatment_chain']['attainable_water_cap']=ordered_water_cap
    elif selected_cooling_boundary:result['final_SUP_existing_physical_saturation_checked']=True
    if uncontrolled:
        result.update(temperature_requirement_present=False,uncontrolled_humidity_without_temperature_coils=r.heating_coil is None and r.cooling_coil is None,
            actual_humidifier_temperature_drop66_k=delta_hu,
            internal_reheat_requirement67_kwh=heat_request,unmet_internal_reheat67_kwh=max(heat_request-heat,0.))
    return result


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),
        reused_components=['active_ahu_annual.cooling_hour','active_ahu_annual.heating_hour','humidity_path.air_treatment','active_recirculation_main.steam_generation'],
        one_physical_unit_budget=True,room_volume_or_storage_inferred=False,
        annual_main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
