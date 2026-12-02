"""A shared sensible cold-water store between generation and terminal branches."""
from math import fsum
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_cooling_generation import Compressor, compressor_conditions, compressor_eer
from .penb_cooling_storage_state import ColdWaterState, Identifier, Nonnegative, Product, Temperature
from .penb_local_cold_main import (
    AnnualColdStorage, ColdOperatingHour, StorageCircuit, WARMUP, calculate_cold_storage, digest, physical_sha,
    storage_dispatch_request, validated_annual_storage_dispatch,
)
from .penb_normative import Basis


class SharedColdWaterStorage(Model):
    method: Literal['EN16798-15-shared-external-sensible-water-storage']
    source_basis: Basis
    system_boundary_basis: Basis
    control_strategy_basis: Basis
    generation_model_basis: Basis
    compressor_id: Identifier | None = Field(default=None,exclude_if=lambda value:value is None)
    compressor: Compressor | None = Field(default=None,exclude_if=lambda value:value is None)
    source_attribution_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doložené proporční přiřazení citelného chladu z plně promíseného zásobníku více zdrojům.')
    mixed_service_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doklad pro přiřazení výroby uloženého chladu pozdějším službám a rozdělení společné regulace.')
    product: Product
    initial_state: ColdWaterState
    control: Literal['CONT', 'TIME', 'TEMP', 'LOAD_PRED']
    dispatch_priority: Literal['storage_first', 'direct_source_first']
    temperature_limit_c: Temperature | None = None
    generation_circuit: StorageCircuit
    distribution_circuit: StorageCircuit
    generation_loop_heat_loss_w_k: Nonnegative
    distribution_loop_heat_loss_w_k: Nonnegative
    hourly: list[ColdOperatingHour] = Field(min_length=8760, max_length=8760)

    @model_validator(mode='after')
    def documented_boundary(self):
        if self.product.kind != 'STO_TYPE_CW' or self.product.location == 'CLG_STO_LOC_CND':
            raise ValueError('Společný zásobník vyžaduje citelnou akumulaci ve vodě mimo upravované prostory.')
        if self.product.id == self.compressor_id:
            raise ValueError('Zásobník a kompresor potřebují vlastní fyzické identifikátory.')
        if (self.compressor_id is None) != (self.compressor is None):
            raise ValueError('Samostatný kompresor zásobníku vyžaduje ID i výrobkové údaje.')
        if (self.compressor is None) != (self.source_attribution_basis is not None):
            raise ValueError('Zásobník s více zdroji vyžaduje doložené přiřazení odběrů v promísené zásobě.')
        if self.compressor is None and any(any(row.external_controls.control_powers_kw) for row in self.hourly):
            raise ValueError('Pomocné příkony zdrojů společného zásobníku doložte u jednotlivých kompresorů.')
        if any(row.ambient_temperature_c is None for row in self.hourly):
            raise ValueError('Společný zásobník mimo upravované prostory vyžaduje doloženou teplotu okolí po hodinách.')
        if any(row.hour_of_year != n for n, row in enumerate(self.hourly, 1)):
            raise ValueError('Společný zásobník vyžaduje úplný a seřazený hodinový kalendář.')
        return self

    def source_bases(self):
        p, s, c = self.product, self.initial_state, self.compressor
        yield from (self.source_basis, self.system_boundary_basis, self.control_strategy_basis,
            self.generation_model_basis, p.source_basis, p.property_definition_basis, p.location_basis,
            s.state_basis, s.liquid_applicability_basis,self.generation_circuit.source_basis,
            self.distribution_circuit.source_basis)
        if c is not None:
            yield from (c.source_basis,c.performance_basis,c.validity_basis,c.capacity_correction_basis)
        else:
            yield self.source_attribution_basis
        if self.mixed_service_basis is not None:
            yield self.mixed_service_basis
        for row in self.hourly:
            yield from (row.source_basis, row.external_controls.source_basis, row.external_controls.ownership_basis)


def _single_source(storage, owner_zone_id, case, thermal, services, profile, requests):
    native = AnnualColdStorage.model_validate(dict(
        storage.model_dump(mode='python', exclude={'method','compressor_id','mixed_service_basis'}),
        method='source-owned-annual-cold-storage-main-v1', system_id=storage.compressor_id,
        zone_id=owner_zone_id, role='actual', physical_input_sha256=physical_sha(case),
        services_sha256=digest(services), period_id=profile.period_id, calendar=profile.calendar,
        clock_basis=storage.control_strategy_basis, state_boundary='solve_periodic_stock',
        ambient_temperature_source='source_hourly_external_boundary', room_recovery_fraction=0.,
        pump_room_heat_fraction=0., room_heat_convective_fraction=.4,
        room_heat_mix_basis=storage.system_boundary_basis))
    return calculate_cold_storage(native, case=case, thermal=thermal, services=services,
        needs={owner_zone_id:{'cooling':requests}})


def _priority_sources(storage, generation, zone, period_id, requests):
    from .penb_cold_stock_origins import deliveries

    units = generation.sources_in_priority_order
    ids = [unit.source_id for unit in units]
    circuit = storage.generation_circuit
    circuit_limit = min(circuit.heat_transfer_limit_kw,
        circuit.rho_kg_m3*circuit.cp_kwh_kgk*circuit.volume_flow_m3_h*circuit.positive_temperature_difference_k)
    conditions = []
    for index, (hour,native) in enumerate(zip(storage.hourly,zone.hours[WARMUP:],strict=True)):
        points = []
        for unit in units:
            enabled = unit.enabled[index] if isinstance(unit.enabled,list) else unit.enabled
            capacity, eer = 0.,unit.product.rated_eer
            if enabled and hour.generator_available_hours:
                outlet,condenser,lift,maximum = compressor_conditions(unit.product,native.temperature_c,
                    hour.generator_supply_temperature_c,hour.generator_available_hours)
                if outlet <= hour.generator_supply_temperature_c:
                    capacity, eer = maximum, compressor_eer(unit.product,outlet,condenser,lift)
            points.append(dict(id=unit.source_id,available_kwh=capacity,eer=eer))
        limit = min(circuit_limit*hour.generator_available_hours, fsum(point['available_kwh'] for point in points))
        conditions.append(dict(generator_available_kw=limit,generators_by_priority=points))
    raw = storage_dispatch_request(storage,zone=zone,period_id=period_id,cooling_load=requests,generation=conditions,
        ambient=(hour.ambient_temperature_c for hour in storage.hourly))
    calculation, _ = validated_annual_storage_dispatch(raw)
    rows = calculation['hourly']
    header = deliveries(rows,ids)
    unit_controls = {unit.source_id:fsum(unit.external_controls.control_powers_kw)*unit.external_controls.controls_operation_fraction
        for unit in units}
    for row, origins in zip(rows,header,strict=True):
        row['header_by_source_kwh'] = {sid:float(value) for sid,value in zip(ids,origins[:-1],strict=True)}
        row['header_from_surroundings_kwh'] = float(origins[-1])
    electricity_by_port = {key:calculation['totals'][key+'_electricity_kwh']
        for key in ('generator','generation_pump','distribution_pump')}
    electricity_by_port['compressor'] = electricity_by_port.pop('generator')
    electricity_by_port['external_controls'] = fsum(unit_controls.values())*len(rows)
    electricity = [fsum((row['generator_electricity_kwh'],row['pump_electricity_kwh'],*unit_controls.values())) for row in rows]
    return dict(calculation=calculation,electricity_kwh=electricity,annual_electricity_by_port_kwh=electricity_by_port,
        unit_controls_kwh=unit_controls)


def calculate(storage, *, owner_zone_id, case, thermal, services, profile, requests, generation=None):
    """Feed one physical header demand to the existing periodic stock calculation."""
    if generation is None:
        result = _single_source(storage,owner_zone_id,case,thermal,services,profile,requests)
    else:
        zone = next(zone for zone in case.zones if zone.id == owner_zone_id)
        result = _priority_sources(storage,generation,zone,profile.period_id,requests)
    calculation = result['calculation']
    rows = calculation['hourly']
    audit = dict(method=storage.method, storage_id=storage.product.id, compressor_id=storage.compressor_id,
        source_basis=storage.source_basis.model_dump(mode='json'),
        storage_design_sha256=digest(storage), source_dispatch_sha256=calculation['physical_sha256'],
        cyclic_state_closed=calculation['cyclic_state_closed'],
        initial_cooling_stock_kwh=calculation['initial_cooling_stock_kwh'],
        terminal_cooling_stock_kwh=calculation['terminal_cooling_stock_kwh'],
        maximum_first_law_residual_kwh=calculation['maximum_first_law_residual_kwh'],
        storage_delivery_kwh=fsum(row['storage_supplied_cooling_kwh'] for row in rows),
        extra_charging_kwh=fsum(row['extra_charging_heat_removed_kwh'] for row in rows),
        totals=calculation['totals'], annual_electricity_by_port_kwh=result['annual_electricity_by_port_kwh'])
    if generation is not None:
        audit.update(source_ids=list(result['unit_controls_kwh']),
            generation_method=generation.method,
            source_attribution_basis=storage.source_attribution_basis.model_dump(mode='json'),
            unit_controls_kwh=result['unit_controls_kwh'])
    return audit, result['electricity_kwh'], rows
