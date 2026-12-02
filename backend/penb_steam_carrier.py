"""Standalone non-electric actual steam source, EN16798-5-1 Table8/82/83.

Direct82 is already delivered input. An additional useful/input ratio has
its own explicit source boundary; it is not an invented equation95. Solar
and ambient generation need actual producer links and cannot be fabricated
as unlimited free input in this standalone purchased-carrier adapter.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_humidity_path as moisture
from .penb_steam_humidity import DirectEN16798SteamEnergy
from .penb_steam_room_loss import Source as RoomLoss

METHOD='EN16798-5-1-source-owned-standalone-steam-carrier82-v1'
Fraction=Annotated[Number,Field(ge=0,le=1)]


class SourceRatio(Model):
    method:Literal['source-declared-EN-vapour-output-to-non-electric-carrier-input-ratio']
    useful_output_definition:Literal['EN16798-produced-steam-vapour-energy']
    input_definition:Literal['generator_carrier_input_on_declared_energy_basis_including_thermal_losses_excluding_existing_electric_auxiliaries']
    effective_output_input_ratio:Annotated[Number,Field(gt=0,le=2)]
    operating_domain:Literal['documented_constant_effective_ratio_for_all_selected_operating_hours']
    definition_basis:Basis


class Source(Model):
    method:Literal['EN16798-5-1-source-owned-standalone-steam-carrier82-v1']
    role:Literal['actual']
    source_basis:Basis
    physical_generator_id:str=Field(min_length=1,max_length=100)
    energy_carrier:Literal['gas','coal','lpg','fuel_oil','pellets','wood',
        'district_renewable_over_80','district_efficient_other','district_other','other']
    carrier_selection_basis:Basis
    input_energy_basis:Literal['net_calorific_value','gross_calorific_value','final_imported_heat']
    input_basis_source:Basis
    fuel_hhv_lhv_ratio:Annotated[Number,Field(gt=1,le=1.5)] | None=Field(default=None,exclude_if=lambda v:v is None)
    energy_method:Annotated[DirectEN16798SteamEnergy | SourceRatio,Field(discriminator='method')]
    maximum_generator_input_kw:Annotated[Number,Field(gt=0,le=1e6)]
    rating_basis:Basis
    operation_fraction:Fraction | Annotated[list[Fraction],Field(min_length=8760,max_length=8760)]
    runtime_basis:Basis
    source_boundary:Literal['one_standalone_generator_for_this_AHU_not_shared_with_H_TV_CHP_solar_or_other_units']
    thermal_loss_boundary:Literal['source_declared_generator_losses_outside_conditioned_air_and_rooms_no_unowned_gain',
        'documented_sensible_loss_to_named_room_other_losses_outside']
    room_loss: RoomLoss | None=Field(default=None,exclude_if=lambda v:v is None)
    loss_boundary_basis:Basis
    electric_auxiliary_boundary:Literal['generator_electric_auxiliaries_already_in_existing_unit_auxiliary87_91_not_added_here']
    electric_auxiliary_ownership_basis:Basis

    @model_validator(mode='after')
    def energy_boundary(self):
        if (self.room_loss is not None)!=(self.thermal_loss_boundary=='documented_sensible_loss_to_named_room_other_losses_outside'):
            raise ValueError('Vratná ztráta potřebuje vlastní skutečný pokojový okraj, nikoli původní výhradně venkovní ztrátu.')
        district=self.energy_carrier.startswith('district_')
        fuel=self.energy_carrier in {'gas','coal','lpg','fuel_oil','pellets','wood'}
        if (district and self.input_energy_basis!='final_imported_heat')or(fuel and self.input_energy_basis=='final_imported_heat')or(self.input_energy_basis=='final_imported_heat'and self.fuel_hhv_lhv_ratio is not None):
            raise ValueError('Dálkové teplo má vlastní konečnou tepelnou energii, palivo vlastní výhřevnou/spalnou bázi.')
        direct=isinstance(self.energy_method,DirectEN16798SteamEnergy)
        if self.input_energy_basis=='gross_calorific_value'and (direct or self.fuel_hhv_lhv_ratio is None):
            raise ValueError('Spalná báze potřebuje vlastní produktový poměr a HHV/LHV; přímá82 je již konečný vstup.')
        eta=ratio(self)
        if eta>1 and (self.input_energy_basis!='net_calorific_value'or self.fuel_hhv_lhv_ratio is None or eta>self.fuel_hhv_lhv_ratio):
            raise ValueError('Poměr nad1 potřebuje doloženou výhřevnou/spalnou konvenci, nikoli vymyšlené vnější teplo.')
        return self


def ratio(source):
    return 1. if isinstance(source.energy_method,DirectEN16798SteamEnergy)else source.energy_method.effective_output_input_ratio


def maximum_water(source,*,k,humidifier_maximum_water_kg_h):
    fraction=source.operation_fraction[k]if isinstance(source.operation_fraction,list)else source.operation_fraction
    return min(humidifier_maximum_water_kg_h*fraction,
        source.maximum_generator_input_kw*fraction*ratio(source)/moisture.AHU_EVAPORATION_KWH_KG)


def calculate(source,*,k,generated_water_kg):
    if type(k)is not int or not 0<=k<8760 or type(generated_water_kg)not in(int,float)or not math.isfinite(generated_water_kg)or generated_water_kg<0:
        raise ValueError('Skutečný parní zdroj potřebuje vlastní hodinu a konečné nezáporné množství vody.')
    useful=generated_water_kg*moisture.AHU_EVAPORATION_KWH_KG
    raw_energy=useful/ratio(source)
    fraction=source.operation_fraction[k]if isinstance(source.operation_fraction,list)else source.operation_fraction
    if (generated_water_kg and not useful)or not math.isfinite(raw_energy)or raw_energy>source.maximum_generator_input_kw*fraction+1e-10:
        raise ValueError('Skutečný parní zdroj překročil vlastní příkon a dobu; nelze doplnit ideální palivo.')
    energy=raw_energy/source.fuel_hhv_lhv_ratio if source.input_energy_basis=='gross_calorific_value'else raw_energy
    return dict(method=METHOD,quantity_method=source.energy_method.method,role=source.role,
        physical_generator_id=source.physical_generator_id,energy_carrier=source.energy_carrier,
        input_energy_basis=source.input_energy_basis,generated_water_kg=generated_water_kg,
        EN_vapour_energy82_kwh=useful,carrier_input_kwh=energy,raw_generator_input_on_declared_basis_kwh=raw_energy,
        input_minus_vapour_energy_on_declared_basis_kwh=raw_energy-useful,
        fuel_conversion_to_net_applied=source.input_energy_basis=='gross_calorific_value',
        final_PENB_carrier_energy_basis='net_calorific_value'if source.input_energy_basis!='final_imported_heat'else 'final_imported_heat',
        maximum_available_input_kwh=source.maximum_generator_input_kw*fraction,
        actual_runtime_fraction=fraction,direct82_divided_by_efficiency_again=False,
        product_ratio_applied=not isinstance(source.energy_method,DirectEN16798SteamEnergy),
        electricity_inferred_or_added=False,existing_electric_auxiliary_boundary=source.electric_auxiliary_boundary,
        source_methods_accepted=False,can_issue=False)
