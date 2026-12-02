"""One declared CHP charging port on a Method A hot-water store."""
import math
import hashlib
import json
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from . import penb_chp, penb_fuel_basis, penb_stratified_store15316 as tank
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_solar_thermal_hourly import Collector, auxiliary_equation_comparison


class DirectCharger(Model):
    layout: tank.Layout
    profile: penb_chp.DemandProfile
    control: Literal['whole_hour_heat_led_deenergize_below_minimum',
                     'whole_interval_heat_led_deenergize_below_minimum']
    control_basis: Basis
    product_to_store_boundary: Literal['generator_test_outlet_equals_direct_tank_inlet']
    product_to_store_boundary_basis: Basis
    fuel_hhv_lhv_ratio: float | None = Field(default=None, strict=True, ge=1, le=1.5)
    fuel_hhv_lhv_basis: Basis | None = None

    @model_validator(mode='after')
    def one_physical_source(self):
        heaters = self.layout.heaters_in_priority_order
        if (self.profile.role != 'actual' or len(heaters) != 1
                or heaters[0].physical_source_id != self.profile.device_id
                or heaters[0].connection != 'direct'):
            raise ValueError('Port vyžaduje právě jeden skutečný přímý zdroj se shodným ID kogenerace.')
        if self.layout.simultaneous_dhw != 'report_shortfall_no_concurrent_backup':
            raise ValueError('Přímé nabíjení CHP vyžaduje samostatný odběr TV bez korekce Eq17.')
        power = heaters[0].thermal_power_kw
        if not self.profile.minimum_continuous_thermal_output_kw <= power <= self.profile.chp100_sup100.thermal_output_kw:
            raise ValueError('Výkon nabíjení musí být v doloženém spojitém rozsahu kogenerace.')
        gross = self.profile.fuel_energy_basis == 'gross_calorific_value'
        if gross != (self.fuel_hhv_lhv_ratio is not None) or gross != (self.fuel_hhv_lhv_basis is not None):
            raise ValueError('Převod paliva vyžaduje poměr a jeho doklad právě pro vstup na bázi spalného tepla.')
        return self


class HourInputs(Model):
    id: str = Field(min_length=1, max_length=100)
    available_power_kw: tank.Nonnegative
    availability_basis: Basis
    ambient_c: tank.Ambient
    dhw_draw_kwh: tank.Nonnegative = 0.
    heating_draw_kwh: tank.Nonnegative = 0.
    accepted_solar_input_kwh: tank.Nonnegative = 0.
    accepted_solar_basis: Basis | None = None

    @model_validator(mode='after')
    def solar_boundary(self):
        if self.accepted_solar_input_kwh and self.accepted_solar_basis is None:
            raise ValueError('Předepsaný solární port vyžaduje doložené přijaté teplo.')
        return self


class Hour(HourInputs):
    start_layer_temperatures_c: list[tank.Temperature] = Field(min_length=1, max_length=10)


class CollectorConnection(Model):
    product: Collector
    solar_heat_exchanger_w_k: tank.Positive
    connection_basis: Basis
    interpretation_basis: Basis

    @model_validator(mode='after')
    def outdoor_loop(self):
        location = self.product.loop_location
        if location is not None and location.code != 'OUT':
            raise ValueError('Společný port zatím vyžaduje venkovní kolektorový okruh.')
        return self


class CollectorWeather(Model):
    incident_irradiance_w_m2: Number = Field(ge=0., le=1500.)
    outdoor_c: tank.Ambient
    source_basis: Basis


class CollectorHour(CollectorWeather):
    previous_return_c: tank.Temperature


class JointRequest(Model):
    charger: DirectCharger
    hour: Hour
    collector: CollectorConnection
    solar: CollectorHour
    duration_hours: Number = Field(default=1., gt=0., le=1.)

    @model_validator(mode='after')
    def one_solar_owner(self):
        if self.duration_hours < 1. and self.charger.control != 'whole_interval_heat_led_deenergize_below_minimum':
            raise ValueError('Kratší krok vyžaduje doloženou regulaci kogenerace po dílčích intervalech.')
        if self.hour.accepted_solar_input_kwh or self.hour.accepted_solar_basis is not None:
            raise ValueError('Vypočtený kolektor nelze kombinovat s předepsaným solárním vstupem.')
        if self.charger.layout.store.density_kg_m3 != 1000.:
            raise ValueError('Společný kolektorový port vyžaduje vodu s hustotou 1000 kg/m³.')
        return self


class Schedule(Model):
    charger: DirectCharger
    initial_layer_temperatures_c: list[tank.Temperature] = Field(min_length=1, max_length=10)
    hours: list[HourInputs] = Field(min_length=1, max_length=8760)

    @model_validator(mode='after')
    def unique_clock(self):
        if len({hour.id for hour in self.hours}) != len(self.hours):
            raise ValueError('Každá hodina přímého nabíjení musí mít jedinečné ID.')
        return self


class JointScheduleHour(HourInputs):
    solar: CollectorWeather

    @model_validator(mode='after')
    def computed_solar_only(self):
        if self.accepted_solar_input_kwh or self.accepted_solar_basis is not None:
            raise ValueError('Vypočtený kolektor nelze kombinovat s předepsaným solárním vstupem.')
        return self


class JointPortion(Model):
    duration_fraction: Number = Field(gt=0., le=1.)
    heating_fraction: Number = Field(ge=0., le=1.)
    dhw_fraction: Number = Field(ge=0., le=1.)


class JointSplitProfile(Model):
    profile_basis: Basis
    portions: list[JointPortion] = Field(min_length=2, max_length=60)

    @model_validator(mode='after')
    def partition(self):
        for field in ('duration_fraction', 'heating_fraction', 'dhw_fraction'):
            if not math.isclose(math.fsum(getattr(row, field) for row in self.portions), 1., rel_tol=0., abs_tol=1e-12):
                raise ValueError('Dílčí kroky musí rozdělit právě celou hodinu i oba odběry.')
        return self


class JointHourSplit(JointSplitProfile):
    request: JointRequest

    @model_validator(mode='after')
    def whole_hour(self):
        if self.request.duration_hours != 1. or not _subhour_control(self.request.charger):
            raise ValueError('Rozdělení hodiny vyžaduje celou hodinu a doloženou regulaci po dílčích intervalech.')
        return self


def _subhour_control(charger):
    return charger.control == 'whole_interval_heat_led_deenergize_below_minimum'


class JointSchedule(Schedule):
    collector: CollectorConnection
    initial_collector_return_c: tank.Temperature
    hours: list[JointScheduleHour] = Field(min_length=1, max_length=8760)
    source_stock_diagnostic: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    split_hours: dict[str, JointSplitProfile] = Field(default_factory=dict, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def shared_water(self):
        if self.charger.layout.store.density_kg_m3 != 1000.:
            raise ValueError('Společný kolektorový port vyžaduje vodu s hustotou 1000 kg/m³.')
        if self.split_hours and (not _subhour_control(self.charger) or set(self.split_hours) - {h.id for h in self.hours}):
            raise ValueError('Dílčí profily vyžadují existující hodiny a doloženou regulaci po dílčích intervalech.')
        return self


def joint_schedule_digest(schedule: JointSchedule) -> str:
    operands = schedule.model_dump(mode='json', exclude={'source_stock_diagnostic'})
    return hashlib.sha256(json.dumps(operands, sort_keys=True, separators=(',', ':'),
        allow_nan=False).encode('utf-8')).hexdigest()


def calculate(charger, hour):
    """Use one old state for the withdrawal and candidate charge.

    The optional solar input is already accepted heat at the tank boundary.
    This component does not calculate the collector feedback.
    """
    c = DirectCharger.model_validate(charger)
    c = DirectCharger.model_validate(c.model_dump(mode='python'))
    h = Hour.model_validate(hour)
    h = Hour.model_validate(h.model_dump(mode='python'))
    return _calculate_hour(c, h, h.start_layer_temperatures_c)


def _calculate_hour(c, h, initial_temperatures):
    _validate_available(c, h)
    off, candidate = _store_evaluators(c, h, initial_temperatures)
    solar = h.accepted_solar_input_kwh
    committed = off(solar)
    minimum = c.profile.minimum_continuous_thermal_output_kw
    mode = 'deenergized_unavailable' if h.available_power_kw == 0. else 'deenergized_below_minimum'
    if h.available_power_kw >= minimum:
        trial = candidate(solar)
        accepted = trial['heater_input_kwh']
        if accepted >= minimum:
            committed = trial
            mode = 'continuous_charge'
        elif not accepted:
            mode = 'deenergized_no_charge_request'
    return _commit(c, h, initial_temperatures, committed, mode)


def _validate_available(c, h):
    heater, = c.layout.heaters_in_priority_order
    if h.available_power_kw > heater.thermal_power_kw:
        raise ValueError('Dostupný výkon překračuje doložený tepelný příkon zásobníku.')


def _store_evaluators(c, h, initial_temperatures, *, dt=1.):
    heater, = c.layout.heaters_in_priority_order
    ports = dict(dt=dt, dhw=h.dhw_draw_kwh, circulation=0., ambient=h.ambient_c)

    def off(solar, *, trace=None):
        return tank.step(c.layout, initial_temperatures, heating=h.heating_draw_kwh,
                         available={heater.physical_source_id: 0.}, solar=solar, trace=trace, **ports)

    # H/TV withdrawals precede both heat inputs. Exclude the heater's
    # current-hour advance from H, and retain the original useful shortfall.
    draws = off(0.)

    def candidate(solar, *, layout=c.layout, trace=None):
        row = tank.step(layout, initial_temperatures, heating=draws['heating_output_kwh'],
                        available={heater.physical_source_id: h.available_power_kw * dt},
                        solar=solar, trace=trace, **ports)
        if (row['heating_output_kwh'] != draws['heating_output_kwh']
                or row['dhw_output_kwh'] != draws['dhw_output_kwh']):
            raise ArithmeticError('Přímé nabíjení změnilo již vyhodnocený odběr zásobníku.')
        return dict(row, heating_shortfall_kwh=draws['heating_shortfall_kwh'])

    return off, candidate


def calculate_joint(request):
    """Resolve both whole-hour CHP modes before committing generator inputs."""
    r = JointRequest.model_validate(request)
    r = JointRequest.model_validate(r.model_dump(mode='python'))
    return _calculate_joint_hour(r.charger, r.hour, r.collector, r.solar,
                                 r.hour.start_layer_temperatures_c, r.solar.previous_return_c,
                                 dt=r.duration_hours)


def calculate_joint_split(request):
    split = JointHourSplit.model_validate(request)
    split = JointHourSplit.model_validate(split.model_dump(mode='python'))
    r = split.request
    rows = _split_rows(r.charger, r.hour, r.collector, r.solar, r.hour.start_layer_temperatures_c,
                       r.solar.previous_return_c, split)
    result = _schedule_totals(rows)
    result['subintervals'] = result.pop('hourly')
    return dict(**result, hour_id=r.hour.id, tapping_profile_basis=split.profile_basis.model_dump(mode='json'))


def _split_rows(charger, hour, collector, solar, temperatures, collector_return, profile, *, stock=None):
    rows = []
    for i, portion in enumerate(profile.portions, 1):
        part = hour.model_copy(update=dict(
            id=str(i), heating_draw_kwh=hour.heating_draw_kwh * portion.heating_fraction,
            dhw_draw_kwh=hour.dhw_draw_kwh * portion.dhw_fraction))
        row = _calculate_joint_hour(charger, part, collector, solar, temperatures,
                                    collector_return, dt=portion.duration_fraction, source_stock=stock)
        temperatures = row['tank']['layer_temperatures_end_c']
        collector_return = row['collector']['return_c']
        rows.append(row)
    return rows


def _calculate_joint_hour(c, h, connection, solar, initial, previous_return, *, source_stock=None, dt=1.):
    from .penb_solar_shared_store import solve_collector_interval

    _validate_available(c, h)
    off, candidate = _store_evaluators(c, h, initial, dt=dt)

    def solve(evaluate_store):
        return solve_collector_interval(connection.product, connection.solar_heat_exchanger_w_k,
            c.layout.store.maximum_c, dt, previous_return, solar.incident_irradiance_w_m2,
            solar.outdoor_c, evaluate_store=evaluate_store)

    committed = solve(off)
    mode = 'deenergized_unavailable' if h.available_power_kw == 0. else 'deenergized_below_minimum'
    minimum = c.profile.minimum_continuous_thermal_output_kw
    if h.available_power_kw >= minimum:
        off_request = candidate(committed['solar_input_kwh'])['heater_input_kwh']
        heater, = c.layout.heaters_in_priority_order
        # Continue the ON calculation up to the stop temperature. The
        # original start thermostat still decides admissibility at the root.
        on_layout = c.layout.model_copy(update={'heaters_in_priority_order': [
            heater.model_copy(update={'on_c': heater.off_c})]})
        running = solve(lambda q: candidate(q, layout=on_layout))
        actual_running = candidate(running['solar_input_kwh'])
        on_valid = (running['heater_input_kwh'] >= minimum * dt
                    and actual_running['heater_input_kwh'] == running['heater_input_kwh'])
        off_valid = off_request < minimum * dt
        if on_valid == off_valid:
            raise ArithmeticError('Společný kolektor a kogenerace nemají právě jeden přípustný hodinový stav.')
        if on_valid:
            committed, mode = running, 'continuous_charge'
        elif not off_request:
            mode = 'deenergized_no_charge_request'
    stock_row = None
    if source_stock is not None:
        store_evaluator = candidate if mode == 'continuous_charge' else off
        stock_row = _trace_stock(c.layout, source_stock, committed, store_evaluator)
    result = _commit(c, h, initial, committed, mode, dt=dt)
    if stock_row is not None:
        result['source_stock_diagnostic'] = stock_row
    collector = committed['collector']
    result['collector'] = dict(collector,
        previous_return_c=previous_return,
        accepted_solar_kwh=committed['solar_input_kwh'],
        pump_runtime_h=collector['on_fraction']*dt,
        pump_kwh=connection.product.pump_w*collector['on_fraction']*dt/1000,
        controller_kwh=connection.product.controller_w*dt/1000,
        product_basis=connection.product.source_basis.model_dump(mode='json'),
        connection_basis=connection.connection_basis.model_dump(mode='json'),
        interpretation_basis=connection.interpretation_basis.model_dump(mode='json'),
        hourly_source_basis=solar.source_basis.model_dump(mode='json'))
    return result


_ORIGINS = ('chp', 'collector', 'initial', 'unattributed_ambient')
_CHP, _COLLECTOR, _INITIAL, _AMBIENT = range(len(_ORIGINS))


def _origin_values(values):
    return {name: float(value) for name, value in zip(_ORIGINS, values, strict=True)}


def _trace_stock(layout, stock, committed, store_evaluator):
    heater, = layout.heaters_in_priority_order
    trace = dict(columns={heater.physical_source_id: _CHP}, stock=stock.copy(),
        collector_column=_COLLECTOR, ambient_column=_AMBIENT, valid=True,
        **{key: np.zeros(len(_ORIGINS)) for key in
           ('charged', 'withdrawn', 'other_removed', 'heating_withdrawn', 'loss_removed')})
    replay = store_evaluator(committed['solar_input_kwh'], trace=trace)
    if any(committed.get(key) != value for key, value in replay.items()):
        raise ArithmeticError('Diagnostické sledování původu změnilo vybranou bilanci zásobníku.')
    if not trace['valid']:
        raise ValueError('Původ zásoby lze sledovat jen při nezáporné entalpii nad teplotou studené vody.')

    opening, closing = stock.sum(axis=0), trace['stock'].sum(axis=0)
    ambient_gain = trace['charged'][_AMBIENT]
    signed_loss = trace['loss_removed'].copy()
    signed_loss[_AMBIENT] -= ambient_gain
    heating, dhw = trace['heating_withdrawn'], trace['withdrawn']
    charged = trace['charged'].copy()
    charged[_AMBIENT] = 0.
    residual = opening + charged - heating - dhw - signed_loss - closing
    checks = ((charged[_CHP], replay['heater_input_kwh']),
              (charged[_COLLECTOR], replay['solar_input_kwh']),
              (float(ambient_gain), replay['ambient_heat_gain_kwh']),
              (float(heating.sum()), replay['heating_output_kwh']),
              (float(dhw.sum()), replay['dhw_output_kwh']),
              (float(signed_loss.sum()), replay['signed_loss_kwh']))
    if (np.max(np.abs(residual)) > 1e-8
            or any(not math.isclose(a, b, abs_tol=1e-8, rel_tol=1e-10) for a, b in checks)):
        raise ArithmeticError('Hodinová diagnostika původu tepla neuzavírá fyzickou bilanci.')
    stock[:] = trace['stock']
    return dict(opening_stock_kwh_by_origin=_origin_values(opening),
                closing_stock_kwh_by_origin=_origin_values(closing),
                closing_layers_kwh_by_origin=[_origin_values(layer) for layer in stock],
                charge_kwh_by_origin=_origin_values(charged),
                heating_withdrawal_kwh_by_origin=_origin_values(heating),
                dhw_withdrawal_kwh_by_origin=_origin_values(dhw),
                signed_loss_kwh_by_origin=_origin_values(signed_loss),
                ambient_heat_gain_kwh=float(ambient_gain),
                balance_residual_kwh_by_origin=_origin_values(residual),
                used_for_statutory_coverage=False)


def _commit(c, h, initial_temperatures, committed, mode, *, dt=1.):
    heater, = c.layout.heaters_in_priority_order
    for service, requested in (('heating', h.heating_draw_kwh), ('dhw', h.dhw_draw_kwh)):
        delivered = committed[f'{service}_output_kwh']
        shortfall = committed[f'{service}_shortfall_kwh']
        if not math.isclose(delivered + shortfall, requested, rel_tol=1e-10, abs_tol=1e-8):
            raise ArithmeticError(f'Odběr {service} se nerovná dodávce a nepokryté potřebě zásobníku.')
    charge = committed['heater_input_kwh']
    product = penb_chp.calculate_demand(penb_chp.DemandRequest(
        method=penb_chp.DEMAND_METHOD, role='actual', profile=c.profile,
        intervals=[penb_chp.DemandInterval(
            id=h.id, duration_hours=dt, requested_heat_kwh=charge,
            demand_basis=c.product_to_store_boundary_basis, available=charge > 0.,
            availability_basis=h.availability_basis, standby_hours=0.,
            standby_time_basis=c.control_basis)]))['intervals'][0]
    if not math.isclose(product['useful_heat_output_kwh'], charge, rel_tol=1e-12, abs_tol=1e-12):
        raise ArithmeticError('Výstup kogenerace se liší od skutečně přijatého nabití.')
    net_fuel, fuel_conversion = penb_fuel_basis.to_net(
        [product['fuel_input_kwh']], c.profile.fuel_energy_basis, c.fuel_hhv_lhv_ratio)
    capacities = c.layout.store.capacities()
    start_stock = math.fsum(float(cap) * (temperature - c.layout.cold_c)
                            for cap, temperature in zip(capacities, initial_temperatures, strict=True))
    end_stock = math.fsum(float(cap) * (temperature - c.layout.cold_c)
                          for cap, temperature in zip(capacities, committed['layer_temperatures_end_c'], strict=True))
    return dict(hour_id=h.id, source_id=heater.physical_source_id, control_mode=mode,
                heating_requested_kwh=h.heating_draw_kwh, dhw_requested_kwh=h.dhw_draw_kwh,
                tank=committed, CHP=product, CHP_charge_kwh=charge,
                CHP_fuel_lhv_kwh=float(net_fuel[0]), fuel_conversion=fuel_conversion,
                source_bases=dict(control=c.control_basis.model_dump(mode='json'),
                    product_to_store=c.product_to_store_boundary_basis.model_dump(mode='json'),
                    availability=h.availability_basis.model_dump(mode='json'),
                    **({'accepted_solar': h.accepted_solar_basis.model_dump(mode='json')}
                       if h.accepted_solar_basis is not None else {}),
                    **({'fuel_hhv_lhv': c.fuel_hhv_lhv_basis.model_dump(mode='json')}
                       if c.fuel_hhv_lhv_basis is not None else {})),
                storage_stock_start_relative_to_cold_inlet_kwh=start_stock,
                storage_stock_end_relative_to_cold_inlet_kwh=end_stock,
                current_useful_draws_are_from_precharge_state=True,
                method_normative_acceptance=False, can_issue=False)


def calculate_schedule(request):
    schedule = Schedule.model_validate(request)
    schedule = Schedule.model_validate(schedule.model_dump(mode='python'))
    temperatures = schedule.initial_layer_temperatures_c
    rows = []
    for hour in schedule.hours:
        row = _calculate_hour(schedule.charger, hour, temperatures)
        rows.append(row)
        temperatures = row['tank']['layer_temperatures_end_c']
    return _schedule_totals(rows)


def calculate_joint_schedule(request):
    schedule = JointSchedule.model_validate(request)
    schedule = JointSchedule.model_validate(schedule.model_dump(mode='python'))
    temperatures = schedule.initial_layer_temperatures_c
    previous_return = schedule.initial_collector_return_c
    stock = None
    if schedule.source_stock_diagnostic:
        layout = schedule.charger.layout
        capacities = layout.store.capacities()
        if len(temperatures) != len(capacities):
            raise ValueError('Počáteční teploty musí pokrýt právě fyzické vrstvy zásobníku.')
        initial = capacities * (np.asarray(temperatures) - layout.cold_c)
        if np.any(initial < 0.):
            raise ValueError('Počáteční vrstvy pro sledování původu vyžadují nezápornou entalpii nad teplotou studené vody.')
        stock = np.zeros((len(temperatures), len(_ORIGINS)))
        stock[:, _INITIAL] = initial
    rows = []
    for hour in schedule.hours:
        profile = schedule.split_hours.get(hour.id)
        try:
            if profile is None:
                row = _calculate_joint_hour(schedule.charger, hour, schedule.collector, hour.solar,
                                           temperatures, previous_return, source_stock=stock)
            else:
                parts = _split_rows(schedule.charger, hour, schedule.collector, hour.solar,
                                    temperatures, previous_return, profile, stock=stock)
                row = _roll_up_split_hour(hour, parts, profile, stock is not None)
        except tank.FinerStepRequired as exc:
            raise tank.FinerStepRequired(f'Hodina {hour.id}: {exc}') from exc
        rows.append(row)
        temperatures = row['tank']['layer_temperatures_end_c']
        previous_return = row['collector']['return_c']
    result = _schedule_totals(rows)
    result['physical_schedule_sha256'] = joint_schedule_digest(schedule)
    layer_delta = [end - start for start, end in zip(schedule.initial_layer_temperatures_c, temperatures, strict=True)]
    result['state_boundary_diagnostic'] = dict(
        opening_layer_temperatures_c=schedule.initial_layer_temperatures_c,
        closing_layer_temperatures_c=temperatures, layer_temperature_change_k=layer_delta,
        opening_collector_return_c=schedule.initial_collector_return_c,
        closing_collector_return_c=previous_return,
        collector_return_temperature_change_k=previous_return - schedule.initial_collector_return_c,
        net_stock_change_kwh=result['final_stock_kwh'] - result['initial_stock_kwh'],
        prescribed_opening_state=True)
    result['collector_totals'] = {key: math.fsum(row['collector'][key] for row in rows)
        for key in ('collector_kwh', 'loop_loss_kwh', 'accepted_solar_kwh', 'pump_kwh', 'controller_kwh')}
    collector = result['collector_totals']
    if not math.isclose(collector['collector_kwh']-collector['loop_loss_kwh'],
                        result['totals']['accepted_solar_input_kwh'], rel_tol=1e-10, abs_tol=1e-8):
        raise ArithmeticError('Časová řada kolektoru neodpovídá přijatému teplu zásobníku.')
    intervals = [dict(part['collector'], duration_h=part['CHP']['duration_hours'])
                 for row in rows for part in row.get('subintervals', [row])]
    auxiliary = auxiliary_equation_comparison(schedule.collector.product, intervals)
    for key, audited in (('pump_kwh', 'applied_pump_kwh'), ('controller_kwh', 'controller_kwh')):
        if not math.isclose(collector[key], auxiliary[audited], rel_tol=1e-12, abs_tol=1e-12):
            raise ArithmeticError('Pomocná elektřina kolektoru neodpovídá časové bilanci.')
    result['collector_auxiliary_equation_comparison'] = auxiliary
    if stock is not None:
        result['source_stock_diagnostic'] = _stock_totals(rows)
    return result


def _roll_up_split_hour(hour, parts, profile, trace_origins):
    first, last = parts[0], parts[-1]
    totals = _schedule_totals(parts)['totals']
    tank_totals = tank._aggregate_subintervals([
        dict(part['tank'], duration_h=part['CHP']['duration_hours']) for part in parts])
    collector = {key: math.fsum(part['collector'][key] for part in parts) for key in
                 ('collector_kwh', 'loop_loss_kwh', 'accepted_solar_kwh', 'pump_runtime_h', 'pump_kwh', 'controller_kwh')}
    collector.update(return_c=last['collector']['return_c'], previous_return_c=first['collector']['previous_return_c'])
    result = dict(hour_id=hour.id, source_id=first['source_id'], control_mode='declared_subintervals',
        heating_requested_kwh=hour.heating_draw_kwh, dhw_requested_kwh=hour.dhw_draw_kwh,
        CHP_charge_kwh=totals['CHP_charge_kwh'], CHP_fuel_lhv_kwh=totals['CHP_fuel_lhv_kwh'],
        CHP={key: totals[key] for key in ('electric_output_kwh', 'auxiliary_electricity_kwh', 'net_electric_terminal_kwh')},
        tank=tank_totals, collector=collector, subintervals=parts,
        tapping_profile_basis=profile.profile_basis.model_dump(mode='json'),
        storage_stock_start_relative_to_cold_inlet_kwh=first['storage_stock_start_relative_to_cold_inlet_kwh'],
        storage_stock_end_relative_to_cold_inlet_kwh=last['storage_stock_end_relative_to_cold_inlet_kwh'],
        method_normative_acceptance=False, can_issue=False)
    if trace_origins:
        result['source_stock_diagnostic'] = _stock_totals(parts)
    return result


def _stock_totals(rows):
    ledger = [row['source_stock_diagnostic'] for row in rows]
    totals = {key: {origin: math.fsum(row[key][origin] for row in ledger) for origin in _ORIGINS}
              for key in ('charge_kwh_by_origin', 'heating_withdrawal_kwh_by_origin',
                          'dhw_withdrawal_kwh_by_origin', 'signed_loss_kwh_by_origin')}
    opening = ledger[0]['opening_stock_kwh_by_origin']
    closing = ledger[-1]['closing_stock_kwh_by_origin']
    residuals = {origin: math.fsum((opening[origin], totals['charge_kwh_by_origin'][origin],
        -totals['heating_withdrawal_kwh_by_origin'][origin], -totals['dhw_withdrawal_kwh_by_origin'][origin],
        -totals['signed_loss_kwh_by_origin'][origin], -closing[origin])) for origin in _ORIGINS}
    if max(map(abs, residuals.values())) > 1e-7:
        raise ArithmeticError('Časová řada původu tepla neuzavírá bilanci jednotlivých zdrojů.')
    return dict(**totals, opening_stock_kwh_by_origin=opening, closing_stock_kwh_by_origin=closing,
                balance_residual_kwh_by_origin=residuals,
                ambient_heat_gain_kwh=math.fsum(row['ambient_heat_gain_kwh'] for row in ledger),
                maximum_hourly_source_balance_residual_kwh=max(
                    abs(value) for row in ledger for value in row['balance_residual_kwh_by_origin'].values()),
                convention='proportional_enthalpy_above_cold_inlet',
                used_for_statutory_coverage=False)


def _schedule_totals(rows):
    initial_stock = rows[0]['storage_stock_start_relative_to_cold_inlet_kwh']
    final_stock = rows[-1]['storage_stock_end_relative_to_cold_inlet_kwh']
    tank_totals = {key: math.fsum(row['tank'][key] for row in rows) for key in
                   ('heating_output_kwh', 'dhw_output_kwh', 'heating_shortfall_kwh',
                    'dhw_shortfall_kwh', 'signed_loss_kwh')}
    total = dict(
        heating_requested_kwh=math.fsum(row['heating_requested_kwh'] for row in rows),
        dhw_requested_kwh=math.fsum(row['dhw_requested_kwh'] for row in rows),
        CHP_charge_kwh=math.fsum(row['CHP_charge_kwh'] for row in rows),
        CHP_fuel_lhv_kwh=math.fsum(row['CHP_fuel_lhv_kwh'] for row in rows),
        accepted_solar_input_kwh=math.fsum(row['tank']['solar_input_kwh'] for row in rows),
        **tank_totals, **{key: math.fsum(row['CHP'][key] for row in rows) for key in
                       ('electric_output_kwh', 'auxiliary_electricity_kwh', 'net_electric_terminal_kwh')})
    balance = math.fsum((initial_stock, total['CHP_charge_kwh'], total['accepted_solar_input_kwh'],
                         -total['heating_output_kwh'], -total['dhw_output_kwh'],
                         -total['signed_loss_kwh'], -final_stock))
    if abs(balance) > 1e-7:
        raise ArithmeticError('Časová řada přímého nabíjení neuzavírá energetickou bilanci zásobníku.')
    return dict(hourly=rows, totals=total, initial_stock_kwh=initial_stock, final_stock_kwh=final_stock,
                storage_balance_residual_kwh=balance, full_year=len(rows) == 8760,
                method_normative_acceptance=False, can_issue=False)
