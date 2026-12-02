"""Physical electricity allocation from the committed solar/CHP store schedule."""
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import penb_chp_annual as annual, penb_chp_store_port as store
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number


METHOD = 'source-bound-joint-CHP-store-physical-electricity-v1'
Energy = Annotated[Number, Field(ge=0.)]
Fraction = Annotated[Number, Field(ge=0., le=1.)]
TOTAL_KEYS = ('gross_or_NET_product_electricity_kwh', 'external_generator_auxiliary_kwh',
    'usable_NET_electricity_kwh', 'generator_auxiliary_grid_input_kwh', 'EPB_self_use_kwh',
    'non_EPB_self_use_kwh', 'physical_grid_export_kwh', 'EPB_grid_input_kwh', 'non_EPB_grid_input_kwh',
    'total_grid_input_kwh', 'collector_pump_kwh', 'collector_controller_kwh')
SERVICE_KEYS = ('electrical_load_by_service_kwh', 'electric_self_use_by_service_kwh',
    'residual_EPBelectric_by_service_kwh')


class Hour(Model):
    hour_id: str = Field(min_length=1, max_length=100)
    service_load_kwh: dict[annual.ElectricUse, Energy]
    non_epb_load_kwh: Energy
    collector_auxiliary_service: Literal['heating', 'dhw']

    @model_validator(mode='after')
    def all_services(self):
        if set(self.service_load_kwh) != annual.USES:
            raise ValueError('Každá hodina vyžaduje právě šest elektrických služeb budovy.')
        return self


class ElectricalPortion(Model):
    service_load_fraction: dict[annual.ElectricUse, Fraction]
    non_epb_load_fraction: Fraction
    collector_auxiliary_service: Literal['heating', 'dhw'] | None = Field(
        default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def all_services(self):
        if set(self.service_load_fraction) != annual.USES:
            raise ValueError('Každý dílčí krok vyžaduje podíly právě šesti elektrických služeb budovy.')
        return self


class ElectricalSplitProfile(Model):
    source_basis: Basis
    portions: list[ElectricalPortion] = Field(min_length=2, max_length=60)

    @model_validator(mode='after')
    def partition(self):
        totals = [math.fsum(portion.non_epb_load_fraction for portion in self.portions)]
        totals.extend(math.fsum(portion.service_load_fraction[use] for portion in self.portions)
                      for use in annual.USES)
        if any(not math.isclose(total, 1., rel_tol=0., abs_tol=1e-12) for total in totals):
            raise ValueError('Podíly dílčích elektrických odběrů musí pro každou službu dát součet jedna.')
        return self


class Electricity(Model):
    method: Literal['source-bound-joint-CHP-store-physical-electricity-v1']
    load_basis: Basis
    load_boundary: Literal['service_loads_before_chp_and_without_chp_or_collector_auxiliaries']
    electrical_service_priority: list[annual.ElectricUse] = Field(min_length=6, max_length=6)
    priority_basis: Basis
    collector_auxiliary_service_basis: Basis
    hours: list[Hour] = Field(min_length=1, max_length=8760)
    split_hours: dict[str, ElectricalSplitProfile] = Field(default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def priority(self):
        if set(self.electrical_service_priority) != annual.USES:
            raise ValueError('Pořadí musí obsahovat právě jednou každou elektrickou službu budovy.')
        return self


class Request(Model):
    schedule: store.JointSchedule
    electricity: Electricity

    @model_validator(mode='after')
    def same_clock(self):
        if [hour.id for hour in self.schedule.hours] != [hour.hour_id for hour in self.electricity.hours]:
            raise ValueError('Hodinové elektrické vstupy musí mít stejná ID a pořadí jako zásobník.')
        if set(self.schedule.split_hours) != set(self.electricity.split_hours):
            raise ValueError('Dílčí tepelné kroky vyžadují doložené souběžné elektrické odběry ve stejných hodinách.')
        for hour_id, profile in self.schedule.split_hours.items():
            if len(profile.portions) != len(self.electricity.split_hours[hour_id].portions):
                raise ValueError('Počet dílčích elektrických a tepelných kroků se musí shodovat.')
        return self


def calculate(schedule: store.JointSchedule | dict, electricity: Electricity | dict):
    """Allocate exactly the committed CHP and collector electricity once."""
    request = Request.model_validate(dict(
        schedule=schedule.model_dump(mode='python') if isinstance(schedule, store.JointSchedule) else schedule,
        electricity=electricity.model_dump(mode='python') if isinstance(electricity, Electricity) else electricity))
    committed = store.calculate_joint_schedule(request.schedule)
    return allocate_committed(request, committed)


def _allocate_step(source, loads, non_epb_load, recipient):
    collector = source['collector']
    pump, controller = collector['pump_kwh'], collector['controller_kwh']
    loads[recipient] = math.fsum((loads[recipient], pump, controller))
    product = source['CHP']
    return dict(gross_or_NET_product_electricity_kwh=product['electric_output_kwh'],
        gross_electric_output_kwh=product['gross_electric_output_kwh'],
        net_product_electric_output_kwh=product['net_product_electric_output_kwh'],
        collector_auxiliary_service=recipient, collector_pump_kwh=pump, collector_controller_kwh=controller,
        electrical_load_by_service_kwh=loads, non_epb_load_kwh=non_epb_load,
        **annual.allocate_electric_terminal(product, loads, non_epb_load))


def _service_totals(rows, priority):
    return {key: {use: math.fsum(row[key][use] for row in rows) for use in priority} for key in SERVICE_KEYS}


def _allocate_split(hour, source, priority, thermal_profile, electrical_profile):
    parts = []
    for index, (part, thermal, electric) in enumerate(zip(
            source['subintervals'], thermal_profile.portions, electrical_profile.portions, strict=True), 1):
        duration = part['CHP']['duration_hours']
        if part['hour_id'] != str(index) or duration != thermal.duration_fraction:
            raise ValueError('Dílčí elektrický krok neodpovídá potvrzenému tepelnému intervalu.')
        loads = {use: hour.service_load_kwh[use] * electric.service_load_fraction[use] for use in priority}
        row = _allocate_step(part, loads, hour.non_epb_load_kwh * electric.non_epb_load_fraction,
                             electric.collector_auxiliary_service or hour.collector_auxiliary_service)
        parts.append(dict(subinterval=index, duration_hours=duration, **row))

    nullable = ('gross_electric_output_kwh', 'net_product_electric_output_kwh')
    recipients = {part['collector_auxiliary_service'] for part in parts}
    return dict(
        **{key: math.fsum(row[key] for row in parts) for key in (*TOTAL_KEYS, 'electric_bus_balance_residual_kwh')},
        **{key: None if parts[0][key] is None else math.fsum(row[key] for row in parts) for key in nullable},
        **_service_totals(parts, priority),
        collector_auxiliary_service=recipients.pop() if len(recipients) == 1 else 'mixed',
        non_epb_load_kwh=hour.non_epb_load_kwh,
        electrical_split_profile_basis=electrical_profile.source_basis.model_dump(mode='json'),
        subintervals=parts,
    )


def allocate_committed(request: Request, committed: dict):
    """Consume the thermal result from the current calculation without rerunning it."""
    schedule, electricity = request.schedule, request.electricity
    if committed.get('physical_schedule_sha256') != store.joint_schedule_digest(schedule):
        raise ValueError('Tepelný výstup nepatří ke stejnému fyzickému zadání zásobníku.')
    rows = []
    priority = electricity.electrical_service_priority
    for hour, source in zip(electricity.hours, committed['hourly'], strict=True):
        if source['hour_id'] != hour.hour_id:
            raise ValueError('Hodinový výstup zásobníku neodpovídá elektrickému vstupu.')
        thermal_profile = schedule.split_hours.get(hour.hour_id)
        if thermal_profile is None:
            loads = {use: hour.service_load_kwh[use] for use in priority}
            row = _allocate_step(source, loads, hour.non_epb_load_kwh, hour.collector_auxiliary_service)
        else:
            row = _allocate_split(hour, source, priority, thermal_profile, electricity.split_hours[hour.hour_id])
        rows.append(dict(hour_id=hour.hour_id, source_id=source['source_id'], **row))
    return dict(method=METHOD, electrical_output_boundary=schedule.charger.profile.electrical_output_boundary,
        electricity_input_sha256=annual.digest(electricity.model_dump(mode='json')),
        electrical_service_priority=electricity.electrical_service_priority,
        store=committed, hourly=rows, totals={key: math.fsum(row[key] for row in rows) for key in TOTAL_KEYS},
        service_totals=_service_totals(rows, priority),
        method_normative_acceptance=False, can_issue=False)
