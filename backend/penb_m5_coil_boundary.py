"""Explicit B8 intermediate vapour approximation, never an exact phase claim.

The final actual SUP and incoming real air keep the existing physical
saturation correlation. This source option does not change its tolerance.
"""
import math
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

METHOD='EN16798-B8-intermediate-vapour-approximation-final-SUP-physics-checked-v1'
NOCTRL='NO_CTRL53a_M4_total_exchange80_modulation_in_nonfreezing_surface_domain'
ORDERED_CHAIN='ordered_cooling_heating_humidification_no_exact_intermediate_phase_claim'


class Boundary(Model):
    method:Literal['EN16798-B8-intermediate-vapour-approximation-final-SUP-physics-checked-v1']
    source_basis:Basis
    role:Literal['actual','classification','requirement']=Field(default='actual',exclude_if=lambda v:v=='actual')
    reference_selection_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    scope:Literal['only_cooling_intermediate_no_humidifier_no_exact_intermediate_phase_claim',
        'ordered_cooling_heating_humidification_no_exact_intermediate_phase_claim']
    saturation_c1:Literal[11.9083]
    saturation_c2:Literal[4110.34]
    saturation_c3:Literal[235.]

    @model_validator(mode='after')
    def own_reference(self):
        if (self.role!='actual')!=(self.reference_selection_basis is not None):
            raise ValueError('Referenční B8 mezivrstva potřebuje výslovnou vlastní roli a český podklad volby; není kopií skutečné soustavy.')
        return self


def saturation(boundary,temperature_c):
    if type(temperature_c)not in(int,float)or not math.isfinite(temperature_c)or not -80<=temperature_c<=80:
        raise ValueError('Vybraná B8 potřebuje konečnou teplotu ve své deklarované výpočtové oblasti.')
    return math.exp(boundary.saturation_c1-boundary.saturation_c2/(temperature_c+boundary.saturation_c3))


def ordered_water_limit(boundary, *, requested_water, mass, cooled_c, cooled_x,
                        adiabatic, heater_before, fan_rise, heater_for_water):
    """Attainable Eq65/66 water with the actual Eq67/69 heater and final SUP.

    Carry the selected approximate cooling-water cut through the intermediate
    stages. A limited real heater may require less water; an unmet request is
    retained instead of creating steam, reheat or condensate to meet it.
    """
    from . import penb_humidity_path as air

    def state(water):
        heater=heater_for_water(water)
        drop=water*air.AHU_EVAPORATION_KWH_KG/(mass*air.AHU_AIR_CAPACITY_KWH_KG_K) if adiabatic else 0.
        rise=heater['served_kwh']/(mass*air.AHU_AIR_CAPACITY_KWH_KG_K)
        intermediate=cooled_c+(rise if heater_before else 0.)-drop
        final=cooled_c+rise-drop+fan_rise
        x=cooled_x+water/mass
        return min(saturation(boundary,intermediate)-x,air.humidity_ratio(final,100.,101325.)-x),heater

    residual,heater=state(requested_water)
    if residual>=-1e-12:return requested_water,heater,None
    lower=0.;upper=requested_water;zero,lower_heater=state(0.)
    if zero<0.:
        # The final phase checker keeps the impossible zero-water boundary.
        return 0.,lower_heater,dict(requested_water_kg=requested_water,accepted_water_kg=0.,zero_water_phase_feasible=False)
    for _ in range(48):
        middle=(lower+upper)/2;gap,candidate=state(middle)
        if gap>=0.:lower=middle;lower_heater=candidate
        else:upper=middle
    return lower,lower_heater,dict(requested_water_kg=requested_water,accepted_water_kg=lower,
        zero_water_phase_feasible=True,water_bracket_kg=upper-lower,
        actual_heater_capacity_and_final_SUP_limit_preserved=True)


def cooling_receipt(coil,result,*,required_fluid61_c):
    noctrl=coil.controller==NOCTRL;boundary=coil.m5_intermediate_boundary
    if not noctrl and boundary is None:return result
    result.update(required_fluid_inlet61_c=required_fluid61_c,
        supply_temperature_request_equation='53a'if noctrl else '53b',
        source_owned_NOCTRL_M4_total_exchange80_controller=noctrl,
        intermediate_exact_phase_claimed=boundary is None,
        intermediate_vapour_correlation='explicit_B8_exponential'if boundary is not None else 'existing_physical_saturation',
        final_SUP_physical_phase_check_is_downstream_of_this_coil=True)
    if boundary is not None:result['m5_intermediate_boundary']=boundary.model_dump(mode='json')
    return result
