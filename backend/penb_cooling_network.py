"""Selected hourly Method1 ports from supplied CSN EN16798-9:2022.

One distribution system, no cold storage: direct expansion in a single room
or AHU, or water with explicit constant generator/distribution setpoints.
This module prepares a thermal generator request and applies Eq7/8 to a
source-bound response. It does NOT calculate the generator, a coil outlet,
room temperatures, Czech reference choices or PENB end-use allocation.
No normative defaults, inverse efficiency substitutions or main hooks.
"""
from __future__ import annotations

import hashlib
import json
import math
from numbers import Real
from pathlib import Path
import sys
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, model_validator

from .models import Model
from .penb_normative import Basis


METHOD = 'CSN-EN16798-9:2022-method1-hourly-single-network-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE = dict(standard='ČSN EN16798-9:2022', catalogue='514042',
    incorporated='EN16798-9:2017',
    supplied_pdf_sha256='e7eec32fceaeb7c9e27ada4dbfde2fb7a6d26277a34251b5431a53511ffbb250',
    source_review_sha256='3dcbe8d99c920ccba86df24a74ac16ee26a86bea29484d10c0818ee52c3aba24',
    selected_clauses='6.4.1.1 p18; 6.4.2 Eq1-3,5 p18; 6.4.3 Eq7-12 pp19-20',
    supplied_full_text_read=False, actual_Czech_method_selection_verified=False)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise ValueError('Cooling network operands must be actual finite numbers, not text or booleans.')
    return float(value)


Number = Annotated[float, BeforeValidator(_number)]
Energy = Annotated[Number, Field(ge=0, le=1e9)]
Fraction = Annotated[Number, Field(ge=0, le=1)]
ColdTemperature = Annotated[Number, Field(ge=-30, le=20)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Identifier = Annotated[str, Field(min_length=1, max_length=150)]


class WaterConstant(Model):
    kind: Literal['water_constant']
    source_basis: Basis
    control_basis: Basis
    factor_basis: Basis
    generator_control: Literal['CONST']
    distribution_control: Literal['CONST']
    generator_setpoint_c: ColdTemperature
    distribution_setpoint_c: ColdTemperature
    distribution_loss_factor: Fraction
    distribution_auxiliary_factor: Fraction
    auxiliary_to_water_fraction: Fraction
    auxiliary_water_heat_basis: Basis


class DXRoom(Model):
    kind: Literal['direct_expansion_room']
    source_basis: Basis
    control_basis: Basis
    room_cooling_setpoint_c: Annotated[Number, Field(ge=-50, le=40)]


class DXAHU(Model):
    kind: Literal['direct_expansion_AHU']
    source_basis: Basis
    control_basis: Basis
    ahu_supply_required_c: ColdTemperature


Network = Annotated[WaterConstant | DXRoom | DXAHU, Field(discriminator='kind')]


class RoomLoad(Model):
    zone_id: Identifier
    source_basis: Basis
    emission_basis: Basis
    sensible_need_kwh: Energy
    emission_loss_kwh: Energy
    emission_auxiliary_kwh: Energy


class AHULoad(Model):
    ahu_id: Identifier
    source_basis: Basis
    required_thermal_kwh: Energy
    load_boundary: Literal['actual_AHU_cooling_exchange_from_M5_8_not_room_need']


class HourRequest(Model):
    method: Literal['CSN-EN16798-9:2022-method1-hourly-single-network-v1']
    system_id: Identifier
    source_basis: Basis
    method_selection_basis: Basis
    role: Literal['actual', 'classification', 'requirement']
    physical_input_sha256: Digest
    services_sha256: Digest
    period_id: Identifier
    clock_basis: Basis
    calendar: Literal['hourly_nonleap_local_standard_time_no_DST']
    hour_of_year: int = Field(strict=True, ge=1, le=8760)
    interval_seconds: Literal[3600]
    distribution_count: int = Field(strict=True, ge=1, le=1)
    cooling_storage: Literal['absent']
    network: Network
    rooms: list[RoomLoad] = Field(max_length=100)
    ahus: list[AHULoad] = Field(max_length=100)

    @model_validator(mode='after')
    def selected_scope(self):
        if not self.rooms and not self.ahus:
            raise ValueError('Declare the actual room or AHU even for a zero-load interval.')
        if len({r.zone_id for r in self.rooms}) != len(self.rooms):
            raise ValueError('Duplicate room demand would be counted twice.')
        if len({r.ahu_id for r in self.ahus}) != len(self.ahus):
            raise ValueError('Duplicate AHU demand would be counted twice.')
        if isinstance(self.network, DXRoom) and (len(self.rooms) != 1 or self.ahus):
            raise ValueError('The selected DX room route serves one room and no AHU.')
        if isinstance(self.network, DXAHU) and (len(self.ahus) != 1 or self.rooms):
            raise ValueError('The selected DX air route serves one AHU and no direct room load.')
        return self


class GeneratorResponse(Model):
    source_basis: Basis
    generation_method: Identifier
    request_sha256: Digest
    system_id: Identifier
    role: Literal['actual', 'classification', 'requirement']
    physical_input_sha256: Digest
    services_sha256: Digest
    period_id: Identifier
    calendar: Literal['hourly_nonleap_local_standard_time_no_DST']
    hour_of_year: int = Field(strict=True, ge=1, le=8760)
    interval_seconds: Literal[3600]
    generator_removed_heat_kwh: Energy
    generator_electricity_kwh: Energy
    external_generation_auxiliary_kwh: Energy
    electricity_boundary: Literal['generation_only_excludes_emission_and_distribution_auxiliaries']
    generation_auxiliary_boundary: Literal['external_generation_auxiliary_is_not_in_generator_electricity']


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _request(value):
    return HourRequest.model_validate(value.model_dump(mode='python') if isinstance(value, HourRequest) else value)


def prepare(value: HourRequest | dict):
    """Eq1-3,5 and9-12, with source values instead of AnnexB defaults."""
    c = _request(value)
    room_need = math.fsum(r.sensible_need_kwh for r in c.rooms)
    emission_loss = math.fsum(r.emission_loss_kwh for r in c.rooms)
    ahu_need = math.fsum(r.required_thermal_kwh for r in c.ahus)
    base = math.fsum([room_need, emission_loss, ahu_need])
    losses = auxiliary = water_heat = 0.
    if isinstance(c.network, WaterConstant):
        losses = c.network.distribution_loss_factor * base
        auxiliary = c.network.distribution_auxiliary_factor * base
        water_heat = c.network.auxiliary_to_water_fraction * auxiliary
        generator_temperature = c.network.generator_setpoint_c
        distribution_temperature = c.network.distribution_setpoint_c
        energy_equation = '10,11,12'
        temperature_equation = '3,5'
    else:
        generator_temperature = (c.network.room_cooling_setpoint_c if isinstance(c.network, DXRoom)
            else c.network.ahu_supply_required_c)
        distribution_temperature = None
        energy_equation = '9'
        temperature_equation = '1' if isinstance(c.network, DXRoom) else '2'
    required = math.fsum([base, losses, water_heat])
    return dict(method=METHOD, phase='generator_request', source=SOURCE,
        request_sha256=digest(c.model_dump(mode='json')),
        context={key:getattr(c,key) for key in ('system_id','role','physical_input_sha256',
            'services_sha256','period_id','calendar','hour_of_year','interval_seconds')},
        generator_required_heat_kwh=required,
        generator_required_outlet_c=generator_temperature,
        distribution_required_flow_c=distribution_temperature,
        requested_room_sensible_kwh=room_need, requested_AHU_thermal_kwh=ahu_need,
        upstream_emission_loss_kwh=emission_loss, base_heat_kwh=base,
        distribution_loss_kwh=losses, distribution_auxiliary_kwh=auxiliary,
        auxiliary_heat_to_water_kwh=water_heat,
        emission_auxiliary_kwh=math.fsum(r.emission_auxiliary_kwh for r in c.rooms),
        equations=dict(energy=energy_equation,temperature=temperature_equation),
        generation_performance_calculated=False,
        declared_source_facts_authenticated=False,
        full_hourly_thermal_service_accepted=False, whole_PENB_accepted=False, can_issue=False)


def complete(value: HourRequest | dict, response: GeneratorResponse | dict):
    """Apply Eq7/8 to this exact interval's external M4-8 response.

    Auxiliary electricity remains a separate output. Capacity-limited useful
    extraction does not establish attained room or AHU temperatures or the
    actual redistribution of distribution/emission losses.
    """
    c = _request(value)
    r = GeneratorResponse.model_validate(response.model_dump(mode='python')
        if isinstance(response, GeneratorResponse) else response)
    request = prepare(c)
    if r.request_sha256 != request['request_sha256']:
        raise ValueError('Generator result is not bound to this exact current cooling request.')
    if any(getattr(r,key) != val for key,val in request['context'].items()):
        raise ValueError('Generator result belongs to another physical model, service, role or hour.')
    required = request['generator_required_heat_kwh']
    available = r.generator_removed_heat_kwh
    budget = 64 * sys.float_info.epsilon * max(1., required, available)
    if available > required + budget:
        raise ValueError('Excess generator removal needs a separate sink or storage; neither exists in this selected network.')
    if required == 0.:
        if available != 0.:
            raise ValueError('A zero cooling request cannot receive removed heat.')
        ratio = 0.
    else:
        ratio = min(1., available / required)
    zones = {p.zone_id:min(p.sensible_need_kwh,p.sensible_need_kwh*ratio) for p in c.rooms}
    ahus = {p.ahu_id:min(p.required_thermal_kwh,p.required_thermal_kwh*ratio) for p in c.ahus}
    unmet_rooms = {p.zone_id:p.sensible_need_kwh-zones[p.zone_id] for p in c.rooms}
    unmet_ahus = {p.ahu_id:p.required_thermal_kwh-ahus[p.ahu_id] for p in c.ahus}
    electrical = dict(generator=r.generator_electricity_kwh,
        external_generation_auxiliary=r.external_generation_auxiliary_kwh,
        distribution_auxiliary=request['distribution_auxiliary_kwh'],
        emission_auxiliary=request['emission_auxiliary_kwh'])
    return dict(request, phase='generator_response', generator_response=r.model_dump(mode='json'),
        generation_request_result_bound=True, allocation_ratio=ratio,
        actual_generator_removed_heat_kwh=available,
        zone_extracted_kwh=zones, AHU_extracted_kwh=ahus,
        unmet_zone_sensible_kwh=unmet_rooms, unmet_AHU_thermal_kwh=unmet_ahus,
        capacity_shortfall=available+budget < required,
        electricity_components_kwh=electrical,
        total_external_electricity_kwh=math.fsum(electrical.values()),
        electricity_output_scope='Separate generator and external auxiliary ports; no carrier/end-use/PV posting here.',
        zone_temperature_or_AHU_outlet_prediction_verified=False,
        actual_loss_redistribution_under_capacity_limit_verified=False,
        cooling_or_dehumidification_end_use_allocation_verified=False)


def contract():
    return dict(method=METHOD, source=SOURCE, request=HourRequest.model_json_schema(),
        response=GeneratorResponse.model_json_schema(),
        sequence='prepare -> external actual generator -> complete; exact request, role, clock and physical/service binding',
        supported=['Method1 single-distribution no-cold-storage hourly request and Eq7/8 allocation',
            'DX one direct room or one AHU', 'water CONST generator and CONST distribution'],
        unsupported=['generation physics', 'source fact authentication or main source intake',
            'Method2/multiple circuits/cold storage/priority', 'ODA_COMP/LOAD_COMP',
            'Czech H/C reference method', 'actual room/AHU attained state',
            'cooling/dehumidification purpose split', 'annual assessment or PENB acceptance'],
        main_integrated=False, annual_solve=False, can_issue=False)
