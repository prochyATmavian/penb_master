"""Source-declared hourly PV-only electrical and useful-DHW storage physics.

Production is an immutable net-AC input.  Dispatch assumptions are explicit;
neither conservation nor this component accepts national storage weighting,
export benefit or a complete PENB. Electrical loads already contain their
served auxiliary devices. No fuel, ambient heat or central-DHW loss is added.
"""
import hashlib
import math
from pathlib import Path
import sys
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_pv_accounting

METHOD = 'source-declared-hourly-PV-only-storage-physics-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Nonnegative = Annotated[Number, Field(ge=0)]
Efficiency = Annotated[Number, Field(gt=0, le=1)]
Fraction = Annotated[Number, Field(ge=0, le=1)]
Series = Annotated[list[Nonnegative], Field(strict=True, min_length=1, max_length=8760)]
Switch = Annotated[bool, Field(strict=True)]


class Battery(Model):
    source_basis: Basis
    capacity_basis: Basis
    power_basis: Basis
    efficiencies_basis: Basis
    standing_loss_basis: Basis
    auxiliary_boundary_basis: Basis
    rated_capacity_kwh: Nonnegative
    usable_capacity_kwh: Nonnegative
    charge_power_kw: Nonnegative | None
    discharge_power_kw: Nonnegative | None
    power_limit_definition: Literal['source_declared_ac_limits', 'not_constrained_by_selected_hourly_method']
    charge_efficiency: Efficiency
    discharge_efficiency: Efficiency
    self_discharge_fraction_per_hour: Fraction
    conversion_boundary: Literal['ac_bus_to_stored_energy_and_back_to_ac_bus']
    external_auxiliary_ownership: Literal['already_embedded_in_served_end_use_loads']

    @model_validator(mode='after')
    def exact_capacity_and_power(self):
        if self.usable_capacity_kwh > self.rated_capacity_kwh:
            raise ValueError('Využitelná kapacita baterie nesmí překročit jmenovitou.')
        no_limits = self.charge_power_kw is None and self.discharge_power_kw is None
        if no_limits != (self.power_limit_definition == 'not_constrained_by_selected_hourly_method'):
            raise ValueError('Oba AC výkonové limity musí být výslovně doložené, nebo oba výslovně nepoužité zvolenou metodou.')
        if (self.charge_power_kw is None) != (self.discharge_power_kw is None):
            raise ValueError('Neúplný AC výkonový limit baterie.')
        return self


class Preheater(Model):
    source_basis: Basis
    thermal_capacity_basis: Basis
    heater_power_basis: Basis
    efficiency_basis: Basis
    standing_loss_basis: Basis
    control_basis: Basis
    usable_capacity_kwh: Nonnegative
    heater_ac_power_kw: Nonnegative
    electricity_to_stored_or_delivered_heat_efficiency: Efficiency
    standing_loss_fraction_per_hour: Fraction
    charging_permission: list[Switch] = Field(min_length=1, max_length=8760)
    output_boundary: Literal['useful_DHW_heat_only_excluding_central_tank_and_pipe_losses']
    hourly_sequence: Literal['standing_loss_then_stored_draw_then_current_PV_useful_draw_then_store']
    external_auxiliary_ownership: Literal['already_embedded_in_served_end_use_loads']
    loss_destination: Literal['outside_conditioned_system_no_recoverable_room_heat']


class Request(Model):
    method: Literal['source-declared-hourly-PV-only-storage-physics-v1']
    source_basis: Basis
    dispatch_control_basis: Basis
    interval_definition: Literal['one_hour_interval_energy_kwh']
    dispatch_order: Literal['direct_EPB_then_nonEPB_battery_remaining_EPB_then_nonEPB_PV_surplus_battery_then_DHW']
    pv_net_production_kwh: Series
    epb_electricity_kwh: dict[str, Series] = Field(min_length=1, max_length=7)
    non_epb_electricity_kwh: Series
    dhw_useful_demand_kwh: Series
    other_carriers_kwh: dict[str, dict[str, Series]] = Field(default_factory=dict)
    battery: Battery | None = None
    preheater: Preheater | None = None
    state_boundary: Literal['periodic_lowest_fixed_point', 'prescribed_initial_diagnostic']
    initial_battery_soc_kwh: Nonnegative | None = None
    initial_preheat_soc_kwh: Nonnegative | None = None
    initial_state_source_basis: Basis | None = None
    prescribed_opening_stock_origin: Literal['source_documented_PV_only', 'unknown_diagnostic'] | None = None

    @model_validator(mode='after')
    def consistent_clock_and_boundary(self):
        # Reuse only the already accepted input grammar, not its predictions.
        penb_pv_accounting.Request(method=penb_pv_accounting.METHOD,
            source_basis=self.source_basis, epb_electricity_kwh=self.epb_electricity_kwh,
            non_epb_electricity_kwh=self.non_epb_electricity_kwh,
            pv_net_production_kwh=self.pv_net_production_kwh,
            other_carriers_kwh=self.other_carriers_kwh)
        n = len(self.pv_net_production_kwh)
        if len(self.dhw_useful_demand_kwh) != n or self.preheater is not None and len(self.preheater.charging_permission) != n:
            raise ValueError('TV a řízení přebytkového ohřevu vyžadují stejnou výslovnou hodinovou osu.')
        initial = [self.initial_battery_soc_kwh, self.initial_preheat_soc_kwh,
                   self.initial_state_source_basis, self.prescribed_opening_stock_origin]
        if self.state_boundary == 'periodic_lowest_fixed_point':
            if any(v is not None for v in initial):
                raise ValueError('Periodický stav se řeší z cyklu; počáteční energii nelze zadat současně.')
        elif any(v is None for v in initial):
            raise ValueError('Diagnostika vyžaduje oba počáteční stavy, jejich původ a konkrétní zdroj.')
        else:
            if self.initial_battery_soc_kwh > (self.battery.usable_capacity_kwh if self.battery else 0.):
                raise ValueError('Počáteční energie baterie překračuje využitelnou kapacitu.')
            if self.initial_preheat_soc_kwh > (self.preheater.usable_capacity_kwh if self.preheater else 0.):
                raise ValueError('Počáteční energie předehřevu překračuje využitelnou kapacitu.')
        return self


def _snap(value, capacity):
    rounding = 64*sys.float_info.epsilon*max(1., capacity)
    if value < 0:
        if value < -rounding:
            raise ArithmeticError('Záporný fyzický stav akumulace.')
        value = 0.
    if value > capacity:
        if value-capacity > rounding:
            raise ArithmeticError('Stav překračuje využitelnou kapacitu akumulace.')
        value = capacity
    return value


def _sum(values):
    try:
        value = math.fsum(values)
    except OverflowError as error:
        raise ValueError('Součet akumulace překročil konečný číselný rozsah.') from error
    if not math.isfinite(value):
        raise ValueError('Součet akumulace není konečný.')
    return value


def _periodic(map_end, capacity):
    """Lowest fixed point of a monotone nonexpansive bounded annual map.

    Battery dispatch precedes DHW, so the battery map is independent; after
    solving it the thermal map has fixed electrical inputs. Bisection avoids
    an arbitrary12-year limit for small annual charging/retention losses.
    """
    if capacity == 0:
        return 0., dict(map_evaluations=0, boundary_residual_kwh=0., selected='lowest_fixed_point')
    end0 = map_end(0.)
    if end0 == 0:
        return 0., dict(map_evaluations=1, boundary_residual_kwh=0., selected='lowest_fixed_point')
    low, high = 0., capacity
    calls = 1
    for _ in range(90):
        mid = low+(high-low)/2
        end = map_end(mid); calls += 1
        if end > mid:
            low = mid
        else:
            high = mid
        if high-low <= 64*sys.float_info.epsilon*max(1., capacity):
            break
    end = map_end(high); calls += 1
    residual = abs(end-high)
    if residual > 512*sys.float_info.epsilon*max(1., capacity):
        raise ArithmeticError('Periodická akumulace se neuzavřela; výchozí energie nesmí zakrýt chybějící bilanci.')
    return high, dict(map_evaluations=calls, boundary_residual_kwh=residual,
                     selected='lowest_fixed_point')


def _battery_cycle(c, epb, initial, *, capture=False):
    b = c.battery
    capacity = b.usable_capacity_kwh if b else 0.
    eta_c, eta_d = (b.charge_efficiency, b.discharge_efficiency) if b else (1., 1.)
    self_loss = b.self_discharge_fraction_per_hour if b else 0.
    max_c = b.charge_power_kw if b and b.charge_power_kw is not None else math.inf
    max_d = b.discharge_power_kw if b and b.discharge_power_kw is not None else math.inf
    state = initial
    unknown = initial if c.prescribed_opening_stock_origin == 'unknown_diagnostic' else 0.
    rows = []
    for pv, load, other in zip(c.pv_net_production_kwh, epb, c.non_epb_electricity_kwh):
        start = state
        standing = state*self_loss
        unknown_standing = standing*(unknown/state) if state else 0.
        state = _snap(state-standing, capacity); unknown = max(0., unknown-unknown_standing)
        direct_epb = min(pv, load)
        direct_other = min(pv-direct_epb, other)
        surplus = max(0., pv-direct_epb-direct_other)
        remaining_epb, remaining_other = load-direct_epb, other-direct_other
        output = min(remaining_epb+remaining_other, max_d, state*eta_d)
        unknown_fraction = unknown/state if state else 0.
        battery_epb = min(output, remaining_epb)
        battery_other = output-battery_epb
        state = _snap(state-output/eta_d, capacity)
        unknown = max(0., unknown-output/eta_d*unknown_fraction)
        charge = min(surplus, max_c, max(0., capacity-state)/eta_c)
        state = _snap(state+charge*eta_c, capacity)
        if capture:
            rows.append(dict(pv_net_production_kwh=pv,epb_electricity_gross_kwh=load,
                non_epb_electricity_gross_kwh=other,pv_epb_direct_kwh=direct_epb,
                pv_non_epb_direct_kwh=direct_other,battery_epb_delivered_kwh=battery_epb,
                battery_non_epb_delivered_kwh=battery_other,
                grid_epb_kwh=remaining_epb-battery_epb,grid_non_epb_kwh=remaining_other-battery_other,
                battery_soc_start_kwh=start,battery_soc_kwh=state,battery_charge_ac_kwh=charge,
                battery_discharge_ac_kwh=output,battery_charge_loss_kwh=charge*(1-eta_c),
                battery_discharge_loss_kwh=output/eta_d-output,battery_self_discharge_loss_kwh=standing,
                battery_unknown_opening_stock_kwh=unknown,
                battery_unknown_opening_stock_epb_delivered_kwh=battery_epb*unknown_fraction,
                battery_unknown_opening_stock_non_epb_delivered_kwh=battery_other*unknown_fraction,
                battery_unknown_opening_stock_loss_kwh=unknown_standing+(output/eta_d-output)*unknown_fraction,
                pv_surplus_after_battery_kwh=surplus-charge))
    return (state, rows) if capture else state


def _thermal_cycle(c, electrical_rows, initial, *, capture=False):
    p = c.preheater
    capacity = p.usable_capacity_kwh if p else 0.
    eta = p.electricity_to_stored_or_delivered_heat_efficiency if p else 1.
    standing_fraction = p.standing_loss_fraction_per_hour if p else 0.
    power = p.heater_ac_power_kw if p else 0.
    permission = p.charging_permission if p else [False]*len(electrical_rows)
    state = initial
    unknown = initial if c.prescribed_opening_stock_origin == 'unknown_diagnostic' else 0.
    rows = []
    for electrical, need, allowed in zip(electrical_rows, c.dhw_useful_demand_kwh, permission):
        start = state
        standing = state*standing_fraction
        unknown_standing = standing*(unknown/state) if state else 0.
        state = _snap(state-standing, capacity); unknown = max(0., unknown-unknown_standing)
        stored_delivery = min(state, need)
        unknown_delivered = stored_delivery*(unknown/state) if state else 0.
        state = _snap(state-stored_delivery, capacity); unknown = max(0., unknown-unknown_delivered)
        remaining = need-stored_delivery
        available = min(electrical['pv_surplus_after_battery_kwh'], power) if allowed else 0.
        # Fresh PV may cover this hour's useful draw; only the excess is stored.
        heat = min(available*eta, remaining+max(0., capacity-state))
        direct_delivery = min(heat, remaining)
        stored_charge = heat-direct_delivery
        input_ac = heat/eta
        state = _snap(state+stored_charge, capacity)
        if capture:
            rows.append(dict(preheat_soc_start_kwh=start,preheat_soc_kwh=state,
                immersion_ac_kwh=input_ac,immersion_conversion_loss_kwh=input_ac-heat,
                preheat_stored_charge_kwh=stored_charge,preheat_standing_loss_kwh=standing,
                preheat_from_existing_store_kwh=stored_delivery,preheat_from_current_PV_kwh=direct_delivery,
                preheat_delivered_kwh=stored_delivery+direct_delivery,
                remaining_dhw_useful_kwh=remaining-direct_delivery,
                preheat_unknown_opening_stock_kwh=unknown,
                preheat_unknown_opening_stock_delivered_kwh=unknown_delivered,
                preheat_unknown_opening_stock_loss_kwh=unknown_standing,
                preheat_charging_permitted=allowed,
                grid_export_kwh=electrical['pv_surplus_after_battery_kwh']-input_ac))
    return (state, rows) if capture else state


def calculate(request: Request):
    c = Request.model_validate(request.model_dump(mode='python') if isinstance(request, Request) else request)
    n = len(c.pv_net_production_kwh)
    zero_storage = ((c.battery is None or c.battery.usable_capacity_kwh == 0) and
        (c.preheater is None or c.preheater.heater_ac_power_kw == 0) and
        c.state_boundary == 'periodic_lowest_fixed_point')
    if zero_storage:
        # Exact legacy structure, values and floating arithmetic are preserved.
        return penb_pv_accounting.calculate(penb_pv_accounting.Request(method=penb_pv_accounting.METHOD,
            source_basis=c.source_basis,epb_electricity_kwh=c.epb_electricity_kwh,
            non_epb_electricity_kwh=c.non_epb_electricity_kwh,
            pv_net_production_kwh=c.pv_net_production_kwh,other_carriers_kwh=c.other_carriers_kwh))
    epb = [_sum(values) for values in zip(*c.epb_electricity_kwh.values())]
    if any(not math.isfinite(v) for v in epb):
        raise ValueError('Součet elektrických účelů překročil konečný rozsah.')
    periodic = c.state_boundary == 'periodic_lowest_fixed_point'
    if periodic:
        initial_b, b_solver = _periodic(lambda start:_battery_cycle(c,epb,start),
            c.battery.usable_capacity_kwh if c.battery else 0.)
    else:
        initial_b = c.initial_battery_soc_kwh
        b_solver = dict(map_evaluations=0,selected='prescribed_initial_diagnostic',boundary_residual_kwh=None)
    final_b, battery_rows = _battery_cycle(c,epb,initial_b,capture=True)
    if periodic:
        initial_t, t_solver = _periodic(lambda start:_thermal_cycle(c,battery_rows,start),
            c.preheater.usable_capacity_kwh if c.preheater else 0.)
    else:
        initial_t = c.initial_preheat_soc_kwh
        t_solver = dict(map_evaluations=0,selected='prescribed_initial_diagnostic',boundary_residual_kwh=None)
    final_t, thermal_rows = _thermal_cycle(c,battery_rows,initial_t,capture=True)
    rows=[]; max_e=max_t=0.
    service_grid={use:[] for use in c.epb_electricity_kwh}
    service_direct={use:[] for use in c.epb_electricity_kwh}
    service_battery={use:[] for use in c.epb_electricity_kwh}
    for h,(b,t) in enumerate(zip(battery_rows,thermal_rows)):
        row=dict(hour_of_year=h+1,**b,**t)
        electric_loss=_sum(row[k] for k in ['battery_charge_loss_kwh',
            'battery_discharge_loss_kwh','battery_self_discharge_loss_kwh'])
        e_error=abs(_sum([row['pv_net_production_kwh'],row['grid_epb_kwh'],row['grid_non_epb_kwh'],
            -row['epb_electricity_gross_kwh'],-row['non_epb_electricity_gross_kwh'],
            -row['immersion_ac_kwh'],-row['grid_export_kwh'],-electric_loss,
            row['battery_soc_start_kwh'],-row['battery_soc_kwh']]))
        t_error=abs(_sum([row['immersion_ac_kwh'], -row['immersion_conversion_loss_kwh'],
            -row['preheat_delivered_kwh'],-row['preheat_standing_loss_kwh'],
            row['preheat_soc_start_kwh'],-row['preheat_soc_kwh']]))
        bound=512*sys.float_info.epsilon*max(1.,row['pv_net_production_kwh'],epb[h],
            row['non_epb_electricity_gross_kwh'],row['battery_soc_start_kwh'],row['preheat_soc_start_kwh'])
        if not math.isfinite(e_error+t_error) or max(e_error,t_error)>bound:
            raise ArithmeticError('Neuzavřená elektrická nebo tepelná bilance akumulace.')
        max_e,max_t=max(max_e,e_error),max(max_t,t_error)
        row.update(electric_balance_error_kwh=e_error,thermal_balance_error_kwh=t_error)
        rows.append(row)
        share_direct=row['pv_epb_direct_kwh']/epb[h] if epb[h] else 0.
        share_battery=row['battery_epb_delivered_kwh']/epb[h] if epb[h] else 0.
        for use,loads in c.epb_electricity_kwh.items():
            direct=loads[h]*share_direct;battery=loads[h]*share_battery
            service_direct[use].append(direct);service_battery[use].append(battery)
            service_grid[use].append(max(0.,loads[h]-direct-battery))
    keys=[key for key in rows[0] if key.endswith('_kwh') and
        not key.endswith('soc_kwh') and not key.endswith('soc_start_kwh') and
        'stock_kwh' not in key and 'balance_error' not in key]
    try:
        totals={key:_sum(row[key] for row in rows) for key in keys}
    except OverflowError as error:
        raise ValueError('Součty akumulace překročily konečný číselný rozsah.') from error
    if not all(math.isfinite(v) for v in totals.values()):
        raise ValueError('Součty akumulace nejsou konečné.')
    monthly = None
    if n == 8760:
        from .penb_hourly import MONTH_HOURS
        monthly = [];start = 0
        for month,length in enumerate(MONTH_HOURS,1):
            end = start+length
            monthly.append(dict(month=month,**{key:_sum(row[key] for row in rows[start:end]) for key in keys},
                initial_battery_soc_kwh=rows[start]['battery_soc_start_kwh'],
                final_battery_soc_kwh=rows[end-1]['battery_soc_kwh'],
                initial_preheat_soc_kwh=rows[start]['preheat_soc_start_kwh'],
                final_preheat_soc_kwh=rows[end-1]['preheat_soc_kwh']))
            start = end
    return dict(method=METHOD,intervals=n,full8760hour_year=n==8760,
        hourly=rows,series={key:[row[key] for row in rows] for key in keys},
        period_totals=totals,annual_physical_totals=totals if n==8760 else None,monthly=monthly,
        service_grid_kwh=service_grid,service_pv_direct_kwh=service_direct,
        service_battery_delivered_kwh=service_battery,
        state_boundary=c.state_boundary,periodic_state=periodic,
        initial_battery_soc_kwh=initial_b,final_battery_soc_kwh=final_b,
        battery_stock_change_kwh=final_b-initial_b,
        initial_preheat_soc_kwh=initial_t,final_preheat_soc_kwh=final_t,
        preheat_stock_change_kwh=final_t-initial_t,
        prescribed_opening_stock_origin=c.prescribed_opening_stock_origin,
        battery_state_solver=b_solver,preheater_state_solver=t_solver,
        maximum_electric_balance_error_kwh=max_e,maximum_thermal_balance_error_kwh=max_t,
        battery_charged_from_grid_kwh=0.,external_auxiliary_added_by_component_kwh=0.,
        central_DHW_loss_or_fuel_recalculated=False,
        unchanged_other_carriers_kwh=c.other_carriers_kwh,
        export_benefit_kwh=0.,optional_export_benefit_applied=False,
        electrical_storage_loss_allocation_to_statutory_services_accepted=False,
        normative_state_boundary_accepted=False,statutory_accounting_accepted=False,
        chosen_dispatch_is_not_inferred_national_default=True,
        whole_PENB_accepted=False,can_issue=False,
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        implementation_sha256=IMPLEMENTATION_SHA256,
        sources=dict(source_basis=c.source_basis.model_dump(mode='json'),
            dispatch_control_basis=c.dispatch_control_basis.model_dump(mode='json'),
            battery=c.battery.model_dump(mode='json') if c.battery else None,
            preheater=c.preheater.model_dump(mode='json') if c.preheater else None,
            initial_state_source_basis=c.initial_state_source_basis.model_dump(mode='json') if c.initial_state_source_basis else None))


def contract():
    return dict(request=Request.model_json_schema(),method=METHOD,
        upstream='Immutable net AC PV production and served EPB/nonEPB electric loads.',
        downstream='remaining_dhw_useful_kwh is useful heat only; caller recomputes its one source without duplicating fuel, ambient heat or central-DHW losses.',
        zero_storage='Exact existing penb_pv_accounting.calculate result and numerical behavior.',
        state_selection='Lowest periodic fixed point, or separately labelled prescribed-initial diagnostic.',
        statutory_storage_weighting_and_export_acceptance=False,can_issue=False)
