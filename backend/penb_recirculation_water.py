"""Optional achieved-water transport; untreated ISO need stays fresh-air only.

The return stream is an explicit source-owned preceding water state in the
selected hourly composition. Its lagged donor boundary is disclosed; it is
not water produced by a humidifier or an invented room storage capacity.
"""
import math
from typing import Annotated,Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number


class ReturnStream(Model):
    method:Literal['source-owned-previous-return-water-recirculation-v1']
    source_basis:Basis
    physical_recipient_zone_id:str=Field(min_length=1,max_length=100)
    physical_device_id:str=Field(min_length=1,max_length=100)
    flow_m3_h:Annotated[Number,Field(ge=0,le=1e7)]
    previous_return_humidity_ratio_kg_kg:Annotated[Number,Field(ge=0,le=.5)]
    return_state_boundary:Literal['source_owned_previous_actual_return_water_not_current_room_or_outdoor']
    source_result_sha256:Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]


def calculate(c, *, residual_control=None):
    from . import penb_humidity_path as water
    h=c.boundary;r=c.actual_recirculated_return
    if r.physical_recipient_zone_id!=h.zone_id:
        raise ValueError('Recirkulovaná voda nepatří této skutečné místnosti.')
    need=water.zone_need(h)
    rho=need['density_kg_m3'];xe=need['outdoor_humidity_ratio_kg_kg'];mass=need['air_water_storage_coefficient_kg']
    supply_x=c.actual_mechanical_supply_humidity_ratio_kg_kg
    qfresh=h.mechanical_flow_m3_h;qrecirc=r.flow_m3_h;total=qfresh+qrecirc
    flow_mass=rho*(total+h.infiltration_and_other_outdoor_flow_m3_h+math.fsum(a.flow_m3_h for a in h.adjacent_air))
    incoming=rho*total*supply_x+rho*h.infiltration_and_other_outdoor_flow_m3_h*xe
    incoming+=math.fsum(rho*a.flow_m3_h*a.previous_hour_humidity_ratio_kg_kg for a in h.adjacent_air)
    rhs=mass*h.previous_humidity_ratio_kg_kg+incoming+h.internal_water_kg_h-h.material_absorption.water_kg_h
    denominator=mass+flow_mass
    local=residual_control.water(rhs,denominator,h.air_temperature_c,h.outdoor.atmospheric_pressure_pa) if residual_control else 0.
    actual=(rhs+local)/denominator
    if actual<0:raise ValueError('Zdrojová recirkulace by vedla k zápornému obsahu vody; nelze jej oříznout.')
    storage=mass*(actual-h.previous_humidity_ratio_kg_kg);net_air=incoming-flow_mass*actual
    residual=storage-net_air-h.internal_water_kg_h+h.material_absorption.water_kg_h-local
    # Subtract actual raw return water as well as outdoor water. A return
    # mixture is not latent production by the central treatment devices.
    central_water=rho*(total*supply_x-qfresh*xe-qrecirc*r.previous_return_humidity_ratio_kg_kg)
    system_water=central_water+local
    return_boundary=rho*qrecirc*(r.previous_return_humidity_ratio_kg_kg-actual)
    partial=h.outdoor.atmospheric_pressure_pa*actual/(.622+actual)
    rh=100*partial/water.saturation_pressure_pa(h.air_temperature_c)
    return dict(**need,treatment=c.treatment,actual_humidity_ratio_kg_kg=actual,actual_relative_humidity_percent=rh,
        actual_system_added_water_kg_h=max(system_water,0.),actual_system_removed_water_kg_h=max(-system_water,0.),
        actual_system_latent_effect_kwh=system_water*water.ISO_EVAPORATION_J_KG/3.6e6,
        storage_change_water_kg=storage,net_airborne_water_kg=net_air,water_balance_residual_kg=residual,
        below_minimum=actual<need['minimum_zone_humidity_ratio_kg_kg']-1e-12,
        above_maximum=actual>need['maximum_zone_humidity_ratio_kg_kg']+1e-12,
        surface_condensation_method='not_calculated',
        unresolved_requirements=['zone_condensation_model']if rh>100+1e-9 else [],
        delivered_device_energy_kwh=None,
        device_energy_requirement='Use the AHU/component and generation carrier ledger; latent effect is not delivered energy.',
        recirculation_water=dict(source=r.model_dump(mode='json'),actual_total_supply_flow_m3_h=total,
            actual_fresh_flow_m3_h=qfresh,actual_recirculated_flow_m3_h=qrecirc,
            source_system_water_effect_kg_h=central_water,previous_return_boundary_water_kg_h=return_boundary,
            untreated_need_uses_fresh_air_only=True,returned_water_is_not_humidifier_production=True,
            room_water_storage_capacity_increased=False,lag_is_not_an_inferred_physical_duct_volume=True,
            full_normative_network_accepted=False,can_issue=False),
        **(dict(local_residual_humidity=residual_control.receipt(local,rhs/denominator,actual)) if residual_control else {}))
