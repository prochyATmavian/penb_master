"""Documented sensible steam-generator loss, EN15316-1 6.10.

The product loss must fit the same generator energy budget. Existing87
auxiliary heat is a declared subset, not another electric purchase.
"""
import math
from typing import Annotated,Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='source-documented-steam-generator-sensible-room-loss-v1'
Nonnegative=Annotated[Number,Field(ge=0,le=1e6)]


class Source(Model):
    method:Literal['source-documented-steam-generator-sensible-room-loss-v1']
    source_basis:Basis
    recipient_thermal_zone_id:str=Field(min_length=1,max_length=100)
    sensible_loss_kwh_per_generated_kg:Nonnegative
    quantity_boundary:Literal['documented_sensible_generator_loss_included_in_same_generation_input_not_steam_vapour_or_duct_loss']
    conservation_basis:Literal['electric_or_imported_heat_input_or_fuel_gross_if_documented_else_conservative_net']
    existing_auxiliary87_sensible_heat_kwh:Nonnegative | Annotated[list[Nonnegative],Field(min_length=8760,max_length=8760)]
    auxiliary_ownership_basis:Basis
    auxiliary_boundary:Literal['declared_subset_of_existing_same_unit_auxiliary87_input_no_second_purchase']
    emission_boundary:Literal['actual_convective_room_heat_not_air_injection_not_latent_water']


def at(v,k):return v[k]if isinstance(v,list)else v


def hour(source,*,k,water_kg,generator_conservation_input_kwh,EN_vapour_energy_kwh,existing_auxiliary87_kwh):
    values=(water_kg,generator_conservation_input_kwh,EN_vapour_energy_kwh,existing_auxiliary87_kwh)
    if type(k)is not int or not 0<=k<8760 or any(type(v)not in(int,float)or not math.isfinite(v)or v<0 for v in values):
        raise ValueError('Vratné teplo potřebuje konečný nezáporný vlastní hodinový energetický rozpočet.')
    generated=water_kg*source.sensible_loss_kwh_per_generated_kg
    auxiliary=at(source.existing_auxiliary87_sensible_heat_kwh,k)
    if generated>max(generator_conservation_input_kwh-EN_vapour_energy_kwh,0.)+1e-10:
        raise ValueError('Doložené vratné teplo páry překračuje vstup téhož zdroje po odečtení páry; nelze přidat neúčtované teplo.')
    if auxiliary>existing_auxiliary87_kwh+1e-12:
        raise ValueError('Vratné teplo příslušenství překračuje vlastní již účtovaný příkon87.')
    return dict(method=METHOD,recipient_thermal_zone_id=source.recipient_thermal_zone_id,
        generated_water_kg=water_kg,documented_generation_sensible_loss_kwh=generated,
        existing_auxiliary87_sensible_heat_kwh=auxiliary,recipient_convective_heat_w=1000*math.fsum([generated,auxiliary]),
        generator_conservation_input_kwh=generator_conservation_input_kwh,EN_vapour_energy_kwh=EN_vapour_energy_kwh,
        unowned_energy_residual_used_as_room_gain=False,additional_purchased_energy_kwh=0.)
