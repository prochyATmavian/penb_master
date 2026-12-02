"""EN15316-2 equivalent heating target, distinct from actual M5 air.

16/17 change the equivalent heating target in M2. 20--23 consume that
second sensible output. They do not specify a second humidifier, cooler,
fan or physical room-water state. The attained M5 cut is therefore fixed
in the paired M2 evaluation; its actual controls remain coupled to the
original physical room state in active_coupling's normal iteration.
"""
from typing import Literal
from .models import Model
from .penb_normative import Basis

METHOD='EN15316-2-equivalent-targets-retain-attained-M5-air-state-v1'


class Source(Model):
    method: Literal['EN15316-2-equivalent-targets-retain-attained-M5-air-state-v1']
    source_basis: Basis
    thermal_correction_boundary: Literal['M2_heating_setpoint_only_not_a_second_physical_room_air_or_moisture_state']


def verify(source,pair,fresh_ahu):
    original=pair['physical_inputs']['original'];adjusted=pair['physical_inputs']['adjusted']
    for before,after in zip(original['zones'],adjusted['zones'],strict=True):
        if before['id']!=after['id'] or before.get('active_ahu_supply')!=after.get('active_ahu_supply'):
            raise ValueError('Ekvivalentní teplota nesmí přepsat dosažený fyzický přívod VZT.')
        if before.get('active_ahu_supply')is not None and before['id']not in fresh_ahu['bound_supply_by_zone']:
            raise ValueError('Dosažený přívod ztratil svou skutečnou zónu.')
    pair['active_air_coupling']=dict(method=METHOD,source_basis=source.source_basis.model_dump(mode='json'),
        equations=['EN15316-2:2018 16/17','EN15316-2:2018 20--23'],
        actual_air_moisture_and_controls_from_original_room_state=True,
        adjusted_target_is_equivalent_not_a_second_physical_AHU_state=True,
        fixed_attained_air_ports_in_both_M2_passes=True,
        virtual_humidifier_or_duplicate_coil_generation_created=False)
