"""Room-led hydronic stove and its dedicated heating buffer."""

from hashlib import sha256
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_stratified_store15316 import Layout, _aggregate_subintervals, step


AmbientTemperature = Annotated[float, Field(ge=0., le=70.)]
MAX_ROUNDS = 64
HEAT_TOLERANCE_KWH = 1e-12


class Buffer(Model):
    source_basis: Basis
    layout: Layout
    ambient_basis: Basis
    declared_ambient_c: AmbientTemperature | Annotated[list[AmbientTemperature], Field(min_length=8760, max_length=8760)] | None = None
    ambient_zone_id: str | None = Field(default=None, min_length=1, max_length=100)
    charge_supply_c: float = Field(ge=0., le=110.)
    delivery_power_kw: float = Field(gt=0., le=1e6)
    delivery_pump_kw: float = Field(ge=0., le=1e4)
    charge_pump_kw: float = Field(ge=0., le=1e4)
    charge_control_resolution: Literal['hourly_method_A', 'thermostat_event_uniform_within_hour'] = 'hourly_method_A'
    surplus_control: Literal['limit_firing_to_available_charge', 'documented_external_heat_rejection']
    external_rejection_kw: float = Field(default=0., ge=0., le=1e6)
    external_rejection_auxiliary_kw: float = Field(default=0., ge=0., le=1e4)
    external_rejection_basis: Basis | None = None

    @model_validator(mode='after')
    def boundaries(self):
        layout = self.layout
        if len(layout.heaters_in_priority_order) != 1:
            raise ValueError('Zásobník kamen vyžaduje jeden fyzický zdroj nabíjení.')
        heater = layout.heaters_in_priority_order[0]
        if heater.serves_dhw or not heater.serves_heating or heater.thermal_power_kw <= 0.:
            raise ValueError('Zásobník kamen vyžaduje nabíjecí port pro vytápění.')
        if not layout.cold_c <= layout.heating_minimum_c <= heater.on_c <= heater.off_c:
            raise ValueError('Teploty odběru a spínání zásobníku kamen musejí mít doložené pořadí.')
        charging_temperature = heater.off_c
        if heater.heat_exchanger_w_k is not None:
            charging_temperature += 1000. * heater.thermal_power_kw / heater.heat_exchanger_w_k
        if self.charge_supply_c < charging_temperature:
            raise ValueError('K dispozici není dostatečná teplota pro doložený výkon nabíjecího portu kamen.')
        if self.declared_ambient_c is None and self.ambient_zone_id is None:
            raise ValueError('Zásobník kamen vyžaduje doloženou teplotu okolí nebo modelovanou zónu.')
        if self.ambient_zone_id is None and layout.store.recoverable_fraction:
            raise ValueError('Zásobník mimo upravované zóny nemá využitelnou ztrátu do místnosti.')
        rejection = self.surplus_control == 'documented_external_heat_rejection'
        if rejection != (self.external_rejection_kw > 0.) or rejection != (self.external_rejection_basis is not None):
            raise ValueError('Odvod přebytku vyžaduje doložený vnější jímač tepla s vlastním výkonem.')
        if not rejection and self.external_rejection_auxiliary_kw:
            raise ValueError('Pomocný příkon přebytku vyžaduje skutečný jímač tepla.')
        return self

    @property
    def ambient_temperature_mode(self):
        return 'documented_temperature_boundary' if self.declared_ambient_c is not None else 'current_native_room_air'

    def source_bases(self):
        layout = self.layout
        store = layout.store
        heater = layout.heaters_in_priority_order[0]
        yield from (self.source_basis,self.ambient_basis,layout.source_basis,layout.control_basis,
            store.source_basis,store.method_selection_basis,store.connection_basis,store.recoverable_basis,
            heater.source_basis,heater.control_basis)
        if self.external_rejection_basis is not None:
            yield self.external_rejection_basis

    def digest(self):
        return sha256(self.model_dump_json().encode()).hexdigest()


def _interval(design, state, ambient, available_water, requested_water, host_allowance, host_share, water_air_ratio):
    layout = design.layout
    heater = layout.heaters_in_priority_order[0]
    available_charge = min(available_water,heater.thermal_power_kw)
    rejection_power = design.external_rejection_kw
    if host_share > 0. and rejection_power >= heater.thermal_power_kw:
        # A full-size dump guarantees the same room output regardless of
        # tank acceptance. The room cap can then be imposed directly.
        requested_water = min(requested_water,max(0.,(host_allowance-available_water/water_air_ratio)/host_share))

    def run(initial, request, duration, enabled):
        return step(layout,initial,dt=duration,dhw=0.,heating=request*duration,circulation=0.,solar=0.,
            available={heater.physical_source_id:available_charge*duration if enabled else 0.},ambient=ambient)

    def rejection(charge, duration):
        rejected = max(0.,available_water*duration-charge)
        if rejection_power < heater.thermal_power_kw:
            # A direct dump can operate during burner runtime only. A
            # smaller dump and the charging port must share the water output.
            rejected = min(rejected,charge*rejection_power/(heater.thermal_power_kw-rejection_power))
        return rejected

    def calculate(request):
        layer = heater.layer-1
        if (design.charge_control_resolution == 'hourly_method_A' or not available_charge
                or state[layer] <= heater.on_c):
            result = run(state,request,1.,True)
            rejected = rejection(result['heater_input_kwh'],1.)
        else:
            # Method A on real subintervals: before the thermostat trips the
            # stored heat serves the load with the heater unavailable. Only
            # the remaining fraction of the hour is eligible for charging.
            without_charge = run(state,request,1.,False)
            if without_charge['layer_temperatures_end_c'][layer] > heater.on_c:
                result, rejected = without_charge, rejection(0.,1.)
            else:
                lower, upper = 0., 1.
                first = without_charge
                for _ in range(MAX_ROUNDS):
                    if upper-lower < 1e-9:
                        break
                    middle = (lower+upper)/2.
                    before = run(state,request,middle,False)
                    if before['layer_temperatures_end_c'][layer] <= heater.on_c:
                        upper, first = middle, before
                    else:
                        lower = middle
                if upper == 1.:
                    result, rejected = first, rejection(0.,1.)
                else:
                    second = run(first['layer_temperatures_end_c'],request,1.-upper,True)
                    result = _aggregate_subintervals([dict(duration_h=upper,**first),dict(duration_h=1.-upper,**second)])
                    rejected = rejection(0.,upper)+rejection(second['heater_input_kwh'],1.-upper)
        charge = result['heater_input_kwh']
        air = (charge+rejected)/water_air_ratio
        useful_in_host = air + host_share*result['heating_output_kwh']
        return result, rejected, air, useful_in_host

    trial = calculate(requested_water)
    if trial[3] <= host_allowance + HEAT_TOLERANCE_KWH:
        return trial

    # A discharge can trigger thermostat charging and therefore direct room
    # output in the same hour. Find the largest feasible request on that
    # single physical interval. Trials always use the same initial stock.
    lower, upper = 0., requested_water
    feasible = calculate(lower)
    if feasible[3] > host_allowance + HEAT_TOLERANCE_KWH:
        raise ArithmeticError('Kamna překročila mez tepla v místnosti i bez vodního odběru.')
    for _ in range(MAX_ROUNDS):
        if upper-lower < 1e-9:
            break
        middle = (lower+upper)/2.
        trial = calculate(middle)
        if trial[3] <= host_allowance + HEAT_TOLERANCE_KWH:
            lower, feasible = middle, trial
        else:
            upper = middle
    return feasible


def dispatch(design, source, *, air_limit, water_need, host_allowance, host_share, ambient):
    heater = design.layout.heaters_in_priority_order[0]
    nominal_water = source.water_exchanger.nominal_water_output_kw
    ratio = nominal_water/source.nominal_room_output_kw
    periods = tuple(zip(ambient, air_limit*ratio, np.minimum(water_need,design.delivery_power_kw),
        host_allowance,host_share,strict=True))
    if len(periods) != 8760:
        raise ValueError('Zásobník kamen vyžaduje úplnou hodinovou časovou osu.')

    def run(initial, keep):
        state = initial
        rows = []
        for operands in periods:
            row = _interval(design,state,*operands,ratio)
            state = row[0]['layer_temperatures_end_c']
            if keep:
                rows.append(row)
        return np.asarray(state), rows

    initial = np.array([design.layout.cold_c if layer < heater.layer else heater.off_c
        for layer in range(1,len(design.layout.store.layers_bottom_to_top)+1)])
    for _ in range(MAX_ROUNDS):
        end, _ = run(initial,False)
        if np.max(np.abs(end-initial)) < 1e-8:
            break
        initial = end
    else:
        raise ArithmeticError('Zásobník kamen nedosáhl periodického ročního stavu.')
    end, records = run(initial,True)
    store_rows = [row for row, _, _, _ in records]
    air = np.array([room for _, _, room, _ in records])
    rejected = np.array([dump for _, dump, _, _ in records])
    charged = np.array([row['heater_input_kwh'] for row in store_rows])
    served = np.array([row['heating_output_kwh'] for row in store_rows])
    recovery = np.array([row['recoverable_to_room_kwh'] for row in store_rows])
    charge_aux = charged/nominal_water*design.charge_pump_kw
    delivery_aux = served/design.delivery_power_kw*design.delivery_pump_kw
    reject_aux = rejected/design.external_rejection_kw*design.external_rejection_auxiliary_kw if design.external_rejection_kw else np.zeros_like(air)
    audit = dict(method=design.layout.method, source_basis=design.source_basis.model_dump(mode='json'),
        design_sha256=design.digest(), storage_id=design.layout.store.physical_store_id,
        ambient_zone_id=design.ambient_zone_id, ambient_temperature_mode=design.ambient_temperature_mode,
        surplus_control=design.surplus_control, charge_control_resolution=design.charge_control_resolution,
        hours_with_thermostat_substep=sum('subintervals' in row for row in store_rows),
        hours=len(records), initial_layer_temperatures_c=initial.tolist(), final_layer_temperatures_c=end.tolist(),
        charged_water_kwh=float(charged.sum()), delivered_water_kwh=float(served.sum()), rejected_water_kwh=float(rejected.sum()),
        signed_storage_loss_kwh=sum(row['signed_loss_kwh'] for row in store_rows), recoverable_loss_kwh=float(recovery.sum()),
        stored_energy_change_kwh=float(design.layout.store.capacities() @ (end-initial)),
        maximum_first_law_residual_kwh=max(abs(row['balance_residual_kwh']) for row in store_rows),
        auxiliary_by_port_kwh=dict(charge=float(charge_aux.sum()), delivery=float(delivery_aux.sum()), rejection=float(reject_aux.sum())))
    return air, served, charged+rejected, charge_aux+delivery_aux+reject_aux, recovery, audit


def indoor_recovery_designs(configuration):
    by_zone = {}
    for use in configuration.zones.values():
        heating = use.future_fitout.services.get('heating') if use.future_fitout is not None else None
        for source in heating.local_supplemental_heating if heating is not None else ():
            buffer = source.water_exchanger.buffer if source.water_exchanger is not None else None
            if buffer is not None and buffer.ambient_zone_id and buffer.layout.store.recoverable_fraction:
                by_zone.setdefault(buffer.ambient_zone_id,[]).append(buffer)
    return by_zone


def route_negative_recovery(zone, gains, designs):
    from .penb_local_cold_main import digest
    from .penb_signed_room_heat import Port, bind

    values = np.asarray(gains)
    if not np.any(values < 0.):
        return values
    watts = 1000.*np.minimum(values,0.)
    recipe = digest(sorted(buffer.digest() for buffer in designs))
    bind(zone,Port(method='source-owned-signed-room-system-heat-v1',source_basis=designs[0].ambient_basis,
        physical_recipient_zone_id=zone['id'],role='actual',source_recipe_sha256=recipe,
        source_result_sha256=digest(dict(recipe=recipe,zone=zone['id'],net_service_heat_w=watts.tolist())),
        calendar='hourly_nonleap_local_standard_time_no_DST',warmup='repeat_final_744_hours_of_same_year',
        convective_w=(.4*watts).tolist(),radiant_w=(.6*watts).tolist()))
    return np.maximum(values,0.)
