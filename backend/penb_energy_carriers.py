"""Delivered input carriers from current Czech 264/2020, Annex3.

Weighting constants remain in penb_normative.CZ_NREN. This input vocabulary
does not infer product efficiency, network eligibility, HHV/LHV or quantity.
Ambient/onsite solar are producer outputs, not generic purchased fuels.
"""
from typing import Literal

InputCarrier=Literal['gas','electricity','coal','lpg','fuel_oil','wood','pellets',
    'district_renewable_over_80','district_efficient_other','district_other','other',
    'waste_heat_onsite','waste_heat_offsite']
COMBUSTIBLE=frozenset({'gas','coal','lpg','fuel_oil','wood','pellets','other'})
DISTRICT=frozenset({'district_renewable_over_80','district_efficient_other','district_other'})
DELIVERED_HEAT=DISTRICT|{'waste_heat_onsite','waste_heat_offsite'}
ADDITIONAL=frozenset({'coal','lpg','fuel_oil','district_renewable_over_80','waste_heat_onsite','waste_heat_offsite'})
ADDITIONAL_LABELS=dict(coal='Tuhá fosilní paliva',lpg='Propan-butan / LPG',fuel_oil='Topný olej',
    district_renewable_over_80='Účinná SZTE s více než80% OZE',
    waste_heat_onsite='Odpadní teplo z technologie v budově nebo areálu',
    waste_heat_offsite='Odpadní teplo mimo budovu nebo areál',
    onsite_solar_thermal='Solární teplo',
    onsite_renewable_electricity='Vlastní elektřina z ostatních OZE')
