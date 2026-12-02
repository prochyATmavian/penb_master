"""Bind a physical CHP/solar store diagnostic to current actual PENB operands."""

import math
from typing import Literal

from pydantic import Field, model_validator

from . import penb_chp_annual as annual
from . import penb_chp_national as national
from . import penb_chp_store_electricity as electricity
from . import penb_chp_store_port as store
from . import penb_climate, penb_solar_thermal_main, penb_stratified_store15316 as tank
from .models import Model
from .penb_assessment_models import Assessment
from .penb_normative import Basis, CZ_NREN


METHOD = 'actual-PENB-native-CHP-solar-store-diagnostic-v1'


class ProjectSplitProfile(Model):
    thermal: store.JointSplitProfile
    electrical: electricity.ElectricalSplitProfile

    @model_validator(mode='after')
    def matching_intervals(self):
        if len(self.thermal.portions) != len(self.electrical.portions):
            raise ValueError('Tepelné a elektrické odběry musí pokrývat stejné dílčí kroky.')
        return self


class ChargeByService(Model):
    heating_kwh: tank.Nonnegative
    dhw_kwh: tank.Nonnegative


class ChargeServiceEvidence(Model):
    source_basis: Basis
    boundary: Literal['controller_assigned_CHP_output_at_store_inlet']
    hours: dict[str, list[ChargeByService]] = Field(min_length=1, max_length=8760)


class CHPResourceSplit(Model):
    source_basis: Basis
    thermal_fuel_fraction: national.Shares
    fuel_carrier: Literal['gas', 'fuel_oil', 'wood', 'pellets'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    fuel_carrier_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    export_evidence: national.CHPExportEvidence | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def carrier_evidence(self):
        if (self.fuel_carrier is None) != (self.fuel_carrier_basis is None):
            raise ValueError('Pro vážení paliva doložte energonositel i jeho zdroj.')
        if self.export_evidence is not None and self.fuel_carrier is None:
            raise ValueError('Zohlednění doloženého přetoku vyžaduje doložený energonositel kogenerace.')
        return self


class CollectorServiceAllocation(Model):
    source_basis: Basis
    boundary: Literal['controller_assigned_collector_heat_at_store_inlet']
    default_service: Literal['heating', 'dhw']
    hours: dict[str, list[Literal['heating', 'dhw']]] = Field(default_factory=dict, max_length=8760)

    def services_for(self, hour_id, count):
        return self.hours.get(hour_id, [self.default_service] * count)


class Design(Model):
    source_basis: Basis
    physical_input_sha256: annual.Digest
    services_sha256: annual.Digest
    configuration_sha256: annual.Digest
    charger: store.DirectCharger
    collector: store.CollectorConnection
    initial_layer_temperatures_c: list[tank.Temperature] | None = Field(
        default=None, min_length=1, max_length=10, exclude_if=lambda value: value is None)
    method_a_initialization: tank.MethodAInitialization | None = Field(
        default=None, exclude_if=lambda value: value is None)
    initial_collector_return_c: tank.Temperature
    initial_stock_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    available_power_kw: list[tank.Nonnegative] = Field(min_length=annual.YEAR, max_length=annual.YEAR)
    availability_basis: Basis
    electrical_service_priority: list[annual.ElectricUse] = Field(min_length=6, max_length=6)
    electrical_priority_basis: Basis
    collector_auxiliary_service: Literal['heating', 'dhw']
    collector_auxiliary_basis: Basis
    trace_heat_origins: bool = Field(default=False, strict=True)
    split_hours: dict[str, ProjectSplitProfile] = Field(default_factory=dict, exclude_if=lambda value: not value)
    charge_service_evidence: ChargeServiceEvidence | None = Field(default=None, exclude_if=lambda value: value is None)
    chp_resource_split: CHPResourceSplit | None = Field(default=None, exclude_if=lambda value: value is None)
    collector_service_allocation: CollectorServiceAllocation | None = Field(
        default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def charge_service_clock(self):
        evidence = self.charge_service_evidence
        if evidence is None and self.chp_resource_split is not None:
            raise ValueError('Rozdělení paliva vyžaduje doložený rozpis nabíjení po službách.')
        if self.chp_resource_split is not None and self.chp_resource_split.fuel_carrier is not None:
            compatible = {'NG': {'gas'}, 'OI': {'fuel_oil'}, 'BM': {'wood', 'pellets'}}
            if self.chp_resource_split.fuel_carrier not in compatible.get(self.profile.fuel_code, set()):
                raise ValueError('Doložený energonositel neodpovídá palivu výrobku kogenerace.')
        for assignment in (evidence, self.collector_service_allocation):
            if assignment is None:
                continue
            for hour_id, portions in assignment.hours.items():
                if (len(hour_id) > 4 or not hour_id.isascii() or not hour_id.isdecimal()
                        or hour_id.startswith('0') or not 1 <= int(hour_id) <= annual.YEAR):
                    raise ValueError('Rozpis přiřazení tepla musí odkazovat na existující hodinu nativního roku.')
                profile = self.split_hours.get(hour_id)
                if len(portions) != (len(profile.thermal.portions) if profile else 1):
                    raise ValueError('Rozpis přiřazení tepla musí pokrýt všechny kroky příslušné hodiny.')
        return self

    @model_validator(mode='after')
    def opening_state(self):
        if self.method_a_initialization is not None:
            if self.initial_layer_temperatures_c is not None or self.initial_stock_basis is not None:
                raise ValueError('Počáteční stav musí mít jediný zdroj teplot vrstev.')
        elif self.initial_layer_temperatures_c is None or self.initial_stock_basis is None:
            raise ValueError('Doložte počáteční teploty vrstev nebo jejich odvození podle metody A.')
        return self

    @model_validator(mode='after')
    def native_split_hours(self):
        if not self.split_hours:
            return self
        if self.split_hours.keys() - {str(i) for i in range(1, annual.YEAR + 1)}:
            raise ValueError('Dílčí profily musí odkazovat na existující hodiny nativního roku.')
        if not store._subhour_control(self.charger):
            raise ValueError('Dílčí profily vyžadují doloženou regulaci kogenerace po dílčích intervalech.')
        return self

    @property
    def role(self):
        return 'actual'

    @property
    def profile(self):
        return self.charger.profile


def _check_configuration(design, case, services, configuration, initial_temperatures):
    c = configuration
    if set(c.zones) != set(services['zones']):
        raise ValueError('Společný zásobník vyžaduje úplný seznam skutečných zón.')
    if not any(use.heating_enabled for use in c.zones.values()) or any(
        use.cooling_enabled or use.mechanical_ventilation for use in c.zones.values()
    ) or any(hour.cooling_enabled or hour.mechanical_airflow_m3_h for zone in case.zones for hour in zone.hours):
        raise ValueError('Společný zásobník vyžaduje vytápěné zóny bez chlazení a mechanického větrání.')

    layout = design.charger.layout
    heater, = layout.heaters_in_priority_order
    if not heater.serves_heating or not heater.serves_dhw:
        raise ValueError('Přímý zdroj musí být připojen k odběrům vytápění i teplé vody.')
    if design.profile.location != 'EXT' or layout.store.recoverable_fraction:
        raise ValueError('Diagnostika vyžaduje venkovní CHP a zásobník bez návratu ztrát do zóny.')
    if len(initial_temperatures) != len(layout.store.layers_bottom_to_top):
        raise ValueError('Počáteční teploty musí pokrýt právě vrstvy fyzického zásobníku.')
    if any(not layout.cold_c <= value <= layout.store.maximum_c for value in initial_temperatures):
        raise ValueError('Počáteční teploty musí ležet ve fyzickém rozsahu zásobníku.')
    if any(value > heater.thermal_power_kw for value in design.available_power_kw):
        raise ValueError('Hodinový dostupný výkon překračuje připojený výkon nabíjení CHP.')

    h, w = c.heating, c.hot_water
    if not w.enabled or (w.hot_c, w.cold_c) != (layout.required_dhw_c, layout.cold_c):
        raise ValueError('Zásobník musí převzít skutečnou přípravu TV se shodnými teplotami.')
    if w.storage_l or w.recoverable_loss_fraction or h.recoverable_distribution_fraction:
        raise ValueError('Zásobník nesmí zdvojit jinou akumulaci TV ani ignorovat návrat ztrát.')
    if w.pipe_length_m * w.pipe_loss_wh_m_day and w.pipe_loss_operation != 'draw_hours':
        raise ValueError('Trvalé ztráty TV vyžadují samostatný vratný port cirkulace.')
    if any(generator.auxiliary_active_w or generator.auxiliary_input or generator.seasonal_heat_pump
           or generator.seasonal_gas_heating for generator in (h, w.generator)):
        raise ValueError('Převzaté vytápění a TV nesmí obsahovat souběžný zdrojový model ani další pomocný příkon.')
    if any((c.heating_supply, c.shared_heating_dhw_supply, c.dedicated_dhw_supply, c.heating_circuits,
            c.heating_emission, c.heating_emissions_by_zone, c.heating_emission_factor, c.dhw_distribution,
            c.stratified_dhw_store, c.combined_stratified_store, c.seasonal_heat_pump_evidence,
            c.shared_constant_gas_evidence, c.pv.capacity_kwp, c.pv.battery_kwh, c.pv.immersion_kw,
            c.pv.normative_production, c.pv.battery_subsystem, c.pv.thermal_preheater, c.pv.export_credit)):
        raise ValueError('Podrobná soustava nebo další zdroj vyžadují vlastní vazbu společného zásobníku.')


def prepare(design: Design | dict, *, case, thermal: dict, services: dict, configuration: Assessment):
    """Derive thermal and electrical schedules from bound actual-project operands."""
    d = Design.model_validate(design.model_dump(mode='python') if isinstance(design, Design) else design)
    if not isinstance(configuration, Assessment) or annual.digest(
        configuration.model_dump(mode='json')
    ) != d.configuration_sha256:
        raise ValueError('Konfigurace PENB neodpovídá doloženému zadání společného zásobníku.')
    c = Assessment.model_validate(configuration.model_dump(mode='python'))
    case = annual._current_case(d, case, thermal, services, 'actual')
    initialization = d.method_a_initialization
    initial_temperatures = initialization.temperatures(d.charger.layout) if initialization else d.initial_layer_temperatures_c
    initial_basis = initialization.source_basis if initialization else d.initial_stock_basis
    _check_configuration(d, case, services, c, initial_temperatures)
    zone_ids = [zone.id for zone in case.zones]
    zone_services = [services['zones'][zone_id] for zone_id in zone_ids]
    if any(any(annual._vector(service.get('mechanical_flow_m3_h'), 'Průtok VZT')) for service in zone_services):
        raise ValueError('Nativní podklady obsahují mechanické větrání.')
    draws = [annual._vector(service.get('dhw_l'), 'Odběr TV') for service in zone_services]
    lighting = [annual._vector(service.get('lighting_kwh'), 'Osvětlení') for service in zone_services]
    equipment = annual._vector(services.get('other_electricity_kwh'), 'Elektřina mimo EPB')
    weather = penb_solar_thermal_main.collector_weather(c, d.collector.product)
    if any([hour.temperature_c for hour in zone.hours[annual.WARMUP:]] != weather['outdoor'] for zone in case.zones):
        raise ValueError('Kolektor a nativní tepelná bilance musí používat stejný venkovní teplotní profil.')
    weather_basis = Basis(
        title='MPO – hodinová klimatická data a ozáření roviny kolektoru',
        edition='ENB2023',
        sha256=annual.digest(weather['source']),
        locator=penb_climate.SOURCE,
    )

    heat_efficiency = c.heating.distribution_efficiency * c.heating.emission_efficiency
    water = c.hot_water
    pipe = water.pipe_length_m * water.pipe_loss_wh_m_day / 24000
    thermal_hours, electric_hours = [], []
    electrical_profiles = {hour_id: profile.electrical for hour_id, profile in d.split_hours.items()}
    collector_assignment = d.collector_service_allocation
    for i, row in enumerate(thermal['hourly']):
        powers = {zone_id: row['zones'][zone_id]['power_w'] for zone_id in zone_ids}
        if min(powers.values()) < 0:
            raise ValueError('Nativní tepelná bilance obsahuje nepodporovanou potřebu chlazení.')
        if any(power > 0 and not c.zones[zone_id].heating_enabled for zone_id, power in powers.items()):
            raise ValueError('Nativní potřeba vytápění odkazuje na zónu bez připojeného vytápění.')
        hour_id = str(i + 1)
        draw = math.fsum(series[i] for series in draws)
        water_need = draw * 4.18 * (water.hot_c - water.cold_c) / 3600
        if draw > 0:
            water_need += pipe
        thermal_hours.append(store.JointScheduleHour(
            id=hour_id, available_power_kw=d.available_power_kw[i], availability_basis=d.availability_basis,
            ambient_c=weather['outdoor'][i], heating_draw_kwh=math.fsum(powers.values()) / 1000 / heat_efficiency,
            dhw_draw_kwh=water_need, solar=store.CollectorWeather(
                incident_irradiance_w_m2=weather['irradiance'][i], outdoor_c=weather['outdoor'][i],
                source_basis=weather_basis),
        ))
        recipient = d.collector_auxiliary_service
        if collector_assignment is not None:
            profile = electrical_profiles.get(hour_id)
            recipients = collector_assignment.services_for(hour_id, len(profile.portions) if profile else 1)
            recipient = recipients[0]
            if profile is not None:
                portions = []
                for portion, service in zip(profile.portions, recipients, strict=True):
                    if portion.collector_auxiliary_service not in (None, service):
                        raise ValueError(f'Hodina {hour_id}: elektrický rozpis odporuje doložené službě kolektoru.')
                    portions.append(portion.model_copy(update={'collector_auxiliary_service': service}))
                electrical_profiles[hour_id] = profile.model_copy(update={'portions': portions})
        electric_hours.append(electricity.Hour(
            hour_id=hour_id, service_load_kwh={use: math.fsum(series[i] for series in lighting) if use == 'lighting' else 0.
                                              for use in d.electrical_service_priority},
            non_epb_load_kwh=equipment[i], collector_auxiliary_service=recipient,
        ))
    request = electricity.Request(
        schedule=store.JointSchedule(
            charger=d.charger, collector=d.collector, initial_layer_temperatures_c=initial_temperatures,
            initial_collector_return_c=d.initial_collector_return_c, hours=thermal_hours,
            source_stock_diagnostic=d.trace_heat_origins,
            split_hours={hour_id: profile.thermal for hour_id, profile in d.split_hours.items()},
        ),
        electricity=electricity.Electricity(
            method=electricity.METHOD, load_basis=d.source_basis,
            load_boundary='service_loads_before_chp_and_without_chp_or_collector_auxiliaries',
            electrical_service_priority=d.electrical_service_priority, priority_basis=d.electrical_priority_basis,
            collector_auxiliary_service_basis=(collector_assignment.source_basis if collector_assignment is not None
                                               else d.collector_auxiliary_basis), hours=electric_hours,
            split_hours=electrical_profiles,
        ),
    )
    design_payload = d.model_dump(mode='json')
    return request, dict(
        design_sha256=annual.digest(design_payload), physical_input_sha256=d.physical_input_sha256,
        services_sha256=d.services_sha256, configuration_sha256=d.configuration_sha256,
        native_thermal_sha256=annual.digest(thermal), weather=weather['source'],
        thermal_zone_ids=zone_ids,
        initial_stock_basis=initial_basis.model_dump(mode='json'),
        stock_boundary=('method_a_declared_heater_setpoints' if initialization else
                        'declared_opening_stock_no_cyclic_year_claim'),
        heating_boundary='native_room_need_after_aggregate_emission_and_distribution',
        dhw_boundary='native_tapping_need_plus_aggregate_draw_hour_pipe_loss',
        tank_ambient_boundary='outdoor_air_without_room_loss_feedback',
        generator_boundary='direct_CHP_and_solar_only_no_backup',
        **({'split_hour_profiles_sha256': annual.digest(design_payload['split_hours'])}
           if d.split_hours else {}),
    )


def calculate(design: Design | dict, *, case, thermal: dict, services: dict, configuration: Assessment):
    """Run once and report any shortfall separately from the committed deliveries."""
    design = Design.model_validate(design)
    request, source_binding = prepare(design, case=case, thermal=thermal, services=services, configuration=configuration)
    committed = store.calculate_joint_schedule(request.schedule)
    result = electricity.allocate_committed(request, committed)
    ports = {
        service: {
            'required_kwh': math.fsum(getattr(hour, field) for hour in request.schedule.hours),
            'delivered_kwh': committed['totals'][service + '_output_kwh'],
            'unmet_kwh': math.fsum(row['tank'][service + '_shortfall_kwh'] for row in committed['hourly']),
        }
        for service, field in (('heating', 'heating_draw_kwh'), ('dhw', 'dhw_draw_kwh'))
    }
    for service, port in ports.items():
        annual._close(port['required_kwh'], port['delivered_kwh'] + port['unmet_kwh'], service)
        if 'source_stock_diagnostic' in committed:
            by_origin = committed['source_stock_diagnostic'][f'{service}_withdrawal_kwh_by_origin']
            annual._close(port['delivered_kwh'], math.fsum(by_origin.values()), service + ' / původ tepla')
            port['physical_withdrawal_kwh_by_origin'] = by_origin
    output = dict(method=METHOD, source_binding=source_binding, thermal_service_ports=ports, physical_result=result,
                  actual_only=True, method_normative_acceptance=False, can_issue=False)
    solar = None
    if design.collector_service_allocation is not None:
        solar = _collector_charge_by_service(design.collector_service_allocation, committed)
        output['collector_charge_service_output'] = solar
    if design.charge_service_evidence is not None:
        charge = _charge_service_output(design.charge_service_evidence, committed)
        output['CHP_charge_service_output'] = charge
        auxiliary = _auxiliary_service_electricity(charge, result)
        output['CHP_auxiliary_service_electricity'] = auxiliary
        if design.chp_resource_split is not None:
            fuel = _allocate_fuel_resources(design.chp_resource_split, charge, committed)
            output['CHP_fuel_resources'] = fuel
            destinations = _electricity_fuel_destinations(fuel, result)
            output['CHP_electricity_fuel_destinations'] = destinations
            if design.chp_resource_split.fuel_carrier is not None:
                output['CHP_working_energy_subtotals'] = _energy_subtotals(
                    design.chp_resource_split, fuel, destinations, auxiliary, result, solar=solar)
    return output


def _charge_service_output(evidence, committed):
    hourly = {}
    for row in committed['hourly']:
        hour_id = row['hour_id']
        parts = row.get('subintervals', [row])
        declared = evidence.hours.get(hour_id)
        if declared is None:
            if any(part['CHP_charge_kwh'] > 0. for part in parts):
                raise ValueError(f'Hodina {hour_id}: chybí doložený rozpis skutečného nabíjení po službách.')
            continue
        for i, (part, service) in enumerate(zip(parts, declared, strict=True), 1):
            charge = part['CHP_charge_kwh']
            total = math.fsum((service.heating_kwh, service.dhw_kwh))
            label = f'Hodina {hour_id}, krok {i}: rozpis výstupu kogenerace na vstupu zásobníku'
            if bool(charge) != bool(total):
                raise ValueError(label + ' musí respektovat stav vypnutí zdroje.')
            annual._close(charge, total, label)
        hourly[hour_id] = [service.model_dump(mode='json') for service in declared]
    return dict(hourly=hourly, boundary=evidence.boundary,
        totals={key: math.fsum(part[key] for rows in hourly.values() for part in rows)
                for key in ('heating_kwh', 'dhw_kwh')},
        evidence_sha256=annual.digest(evidence.model_dump(mode='json')),
        source_basis=evidence.source_basis.model_dump(mode='json'))


def _allocate_fuel_resources(policy, charge, committed):
    """Separate thermal fuel from electrical-production fuel before export accounting."""
    hourly = {}
    fractions = policy.thermal_fuel_fraction
    for i, row in enumerate(committed['hourly']):
        hour_id = row['hour_id']
        if hour_id not in charge['hourly']:
            continue  # The verified charge book permits omission only while deenergized.
        a_q = fractions[i] if isinstance(fractions, list) else fractions
        allocations = []
        for part, service in zip(row.get('subintervals', [row]), charge['hourly'][hour_id], strict=True):
            fuel = part['CHP_fuel_lhv_kwh']
            heat = math.fsum(service.values())
            if not heat and fuel:
                raise ValueError(f'Hodina {hour_id}: palivo bez výstupu vyžaduje doložené rozdělení pohotovosti.')
            thermal_fuel = fuel * a_q
            heating_fuel = thermal_fuel * (service['heating_kwh'] / heat) if heat else 0.
            allocations.append(dict(heating_fuel_lhv_kwh=heating_fuel,
                dhw_fuel_lhv_kwh=thermal_fuel - heating_fuel,
                electricity_production_fuel_lhv_kwh=fuel - thermal_fuel))
        hourly[hour_id] = allocations
    keys = ('heating_fuel_lhv_kwh', 'dhw_fuel_lhv_kwh', 'electricity_production_fuel_lhv_kwh')
    totals = {key: math.fsum(part[key] for parts in hourly.values() for part in parts) for key in keys}
    annual._close(committed['totals']['CHP_fuel_lhv_kwh'], math.fsum(totals.values()), 'Rozdělení paliva kogenerace')
    return dict(hourly=hourly, totals=totals, source_basis=policy.source_basis.model_dump(mode='json'),
        policy_sha256=annual.digest(policy.model_dump(mode='json')),
        charge_evidence_sha256=charge['evidence_sha256'],
        accounting_boundary='gross_fuel_resources_before_electricity_destination_and_export')


def _electricity_fuel_destinations(fuel, electrical):
    keys = ('EPB_self_use', 'non_EPB_self_use', 'physical_grid_export', 'unassigned_zero_NET')
    hourly = {}
    for row in electrical['hourly']:
        hour_id = row['hour_id']
        if hour_id not in fuel['hourly']:
            continue
        allocations = []
        for port, resource in zip(row.get('subintervals', [row]), fuel['hourly'][hour_id], strict=True):
            value = resource['electricity_production_fuel_lhv_kwh']
            net = port['usable_NET_electricity_kwh']
            destinations = [port[key + '_kwh'] for key in keys[:3]]
            annual._close(net, math.fsum(destinations), 'Rozdělení využitelné elektřiny kogenerace')
            shares = [value * (amount / net) if net else 0. for amount in destinations]
            shares.append(0. if net else value)
            annual._close(value, math.fsum(shares), 'Rozdělení paliva pro výrobu elektřiny')
            allocations.append(dict(zip(keys, shares, strict=True)))
        hourly[hour_id] = allocations
    totals = {key: math.fsum(part[key] for parts in hourly.values() for part in parts) for key in keys}
    annual._close(fuel['totals']['electricity_production_fuel_lhv_kwh'], math.fsum(totals.values()),
                  'Roční rozdělení paliva pro výrobu elektřiny')
    return dict(hourly_fuel_lhv_kwh=hourly, totals_fuel_lhv_kwh=totals,
                electricity_input_sha256=electrical['electricity_input_sha256'],
                statutory_destination_allocation_complete=False)


def _auxiliary_service_electricity(charge, electrical):
    gross_product = electrical['electrical_output_boundary'] == 'gross_product_output_with_separate_auxiliary'
    hourly = {}
    for row in electrical['hourly']:
        hour_id = row['hour_id']
        if hour_id not in charge['hourly']:
            continue
        allocations = []
        for port, service in zip(row.get('subintervals', [row]), charge['hourly'][hour_id], strict=True):
            external = port['external_generator_auxiliary_kwh']
            imported = port['generator_auxiliary_grid_input_kwh']
            indexed = external if gross_product else imported
            if imported > indexed:
                raise ValueError(f'Hodina {hour_id}: odběr pomocné elektřiny ze sítě převyšuje vstup zdroje.')
            heat = math.fsum(service.values())
            if not heat and indexed:
                raise ValueError(f'Hodina {hour_id}: pomocná energie bez výstupu vyžaduje pravidlo pohotovosti.')
            fraction = service['heating_kwh'] / heat if heat else 0.
            allocations.append({key: dict(heating=value*fraction, dhw=value*(1.-fraction))
                                for key, value in (('indexed', indexed), ('grid', imported),
                                                   ('own', indexed-imported))})
        hourly[hour_id] = allocations
    totals = {key: {use: math.fsum(part[key][use] for parts in hourly.values() for part in parts)
                   for use in ('heating', 'dhw')} for key in ('indexed', 'grid', 'own')}
    annual._close(electrical['totals']['generator_auxiliary_grid_input_kwh'],
                  math.fsum(totals['grid'].values()), 'Pomocná elektřina kogenerace ze sítě')
    index_key = 'external_generator_auxiliary_kwh' if gross_product else 'generator_auxiliary_grid_input_kwh'
    annual._close(electrical['totals'][index_key], math.fsum(totals['indexed'].values()),
                  'Vykázaná pomocná elektřina kogenerace')
    return dict(hourly_kwh=hourly, totals_kwh=totals, charge_evidence_sha256=charge['evidence_sha256'],
                electrical_output_boundary=electrical['electrical_output_boundary'])


def _collector_charge_by_service(allocation, committed):
    hourly = {}
    for row in committed['hourly']:
        parts = row.get('subintervals', [row])
        hour_id = row['hour_id']
        services = allocation.services_for(hour_id, len(parts))
        hourly[hour_id] = [dict(service=service, heat_kwh=part['collector']['accepted_solar_kwh'])
                           for service, part in zip(services, parts, strict=True)]
    totals = {service: math.fsum(part['heat_kwh'] for parts in hourly.values() for part in parts
                                 if part['service'] == service) for service in ('heating', 'dhw')}
    annual._close(math.fsum(totals.values()), committed['totals']['accepted_solar_input_kwh'],
                  'Solární teplo přiřazené službám na vstupu zásobníku')
    return dict(hourly=hourly, totals_kwh=totals, boundary=allocation.boundary,
                assignment_sha256=annual.digest(allocation.model_dump(mode='json')),
                source_basis=allocation.source_basis.model_dump(mode='json'))


def _energy_subtotals(policy, fuel, destinations, auxiliary, electrical, *, solar=None):
    by_destination = destinations['totals_fuel_lhv_kwh']
    if by_destination['unassigned_zero_NET']:
        raise ValueError('Vážená bilance vyžaduje pravidlo pro palivo přidělené nulovému čistému výstupu CHP.')
    excluded_fuel = math.fsum((by_destination['non_EPB_self_use'], by_destination['physical_grid_export']))
    retained_fuel = math.fsum((fuel['totals']['heating_fuel_lhv_kwh'], fuel['totals']['dhw_fuel_lhv_kwh'],
                              by_destination['EPB_self_use']))
    annual._close(electrical['store']['totals']['CHP_fuel_lhv_kwh'], retained_fuel + excluded_fuel,
                  'Vstupní palivo a výroba mimo hodnocené služby')
    gross_electricity = math.fsum(electrical['service_totals']['electrical_load_by_service_kwh'].values())
    aux = auxiliary['totals_kwh']
    indexed_electricity = gross_electricity + math.fsum(aux['indexed'].values())
    own_electricity = electrical['totals']['EPB_self_use_kwh'] + math.fsum(aux['own'].values())
    imported_electricity = electrical['totals']['EPB_grid_input_kwh'] + math.fsum(aux['grid'].values())
    annual._close(indexed_electricity, imported_electricity + own_electricity, 'Elektřina hodnocených služeb')
    fuel_factor, grid_factor = CZ_NREN[policy.fuel_carrier], CZ_NREN['electricity']
    step_a = math.fsum((retained_fuel * fuel_factor, imported_electricity * grid_factor))
    index_weighted = math.fsum((retained_fuel * fuel_factor, indexed_electricity * grid_factor,
                               -own_electricity * grid_factor))
    annual._close(step_a, index_weighted, 'Dvě cesty výpočtu primární energie kogenerace')
    exported = electrical['totals']['physical_grid_export_kwh']
    grid_step_a_credit = by_destination['physical_grid_export'] * fuel_factor
    grid_step_b_credit = exported * grid_factor if policy.export_evidence is not None else grid_step_a_credit
    step_b = math.fsum((step_a, grid_step_a_credit, -grid_step_b_credit))
    direct_step_b = math.fsum((electrical['store']['totals']['CHP_fuel_lhv_kwh'] * fuel_factor,
        imported_electricity * grid_factor, -by_destination['non_EPB_self_use'] * fuel_factor, -grid_step_b_credit))
    annual._close(step_b, direct_step_b, 'Dvě cesty započtení přetoku kogenerace')
    return dict(fuel_carrier=policy.fuel_carrier, fuel_carrier_basis=policy.fuel_carrier_basis.model_dump(mode='json'),
        retained_fuel_lhv_kwh=retained_fuel, excluded_fuel_lhv_kwh=excluded_fuel,
        indexed_electricity_kwh=indexed_electricity, imported_epb_electricity_kwh=imported_electricity,
        own_epb_electricity_kwh=own_electricity, fuel_and_electricity_delivered_subtotal_kwh=retained_fuel+indexed_electricity,
        nonrenewable_primary_step_A_subtotal_kwh=step_a,
        nonrenewable_primary_step_B_subtotal_kwh=step_b,
        physical_grid_export_kwh=exported, grid_step_A_credit_kwh=grid_step_a_credit,
        grid_step_B_credit_kwh=grid_step_b_credit,
        export_evidence_sha256=(annual.digest(policy.export_evidence.model_dump(mode='json'))
                                if policy.export_evidence is not None else None),
        source_review=national.SOURCE_REVIEW, includes_solar_heat_in_delivered_subtotal=False,
        **(dict(solar_thermal_delivered_kwh=solar['totals_kwh'],
                delivered_including_solar_thermal_kwh=math.fsum(
                    (retained_fuel, indexed_electricity, *solar['totals_kwh'].values()))) if solar is not None else {}),
        includes_optional_step_B_credit=policy.export_evidence is not None,
        method_normative_acceptance=False, can_issue=False)


def calculate_reference_cases(design, compiled, configuration):
    """Run the existing reference service method with the physical tank volume."""
    from . import penb_reference_calculation as refs
    from .penb_assessment_calc import coupled_systems, reference_plan
    from .penb_project_adapter import reference_service_flows

    if not configuration.hot_water.enabled or configuration.hot_water.storage_l:
        raise ValueError('Referenční náhrada vyžaduje přípravu TV s jediným skutečným fyzickým zásobníkem.')
    plan = reference_plan(compiled, configuration)
    references = refs.build_references(compiled, configuration,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)
    reference_configuration = configuration.model_copy(deep=True)
    product = design.charger.layout.store
    reference_configuration.hot_water.storage_l = float(product.volumes().sum())
    services = reference_service_flows(compiled['services'])
    actual_zones = {zone.id: zone for zone in compiled['actual'].zones}
    output = {}
    for role in ('classification', 'requirement'):
        reference = references[role]
        if reference is None:
            continue
        calculation = coupled_systems(reference['case'], services, reference_configuration,
                                      is_reference=True, reference_purpose=role)
        thermal, systems = calculation['thermal'], calculation['systems']
        zones = []
        for zone in thermal['zones']:
            zone_id = zone['id']
            actual_zone = actual_zones[zone_id]
            if actual_zone.unconditioned or max(actual_zone.heating_capacity_w, actual_zone.cooling_capacity_w) <= 0.:
                continue
            meta = services['zones'][zone_id]
            area = (configuration.document_data.zone_reference_areas_m2[zone_id]
                    if configuration.document_data is not None else meta['area_m2'])
            zones.append(dict(id=zone_id, residential=meta['residential'], reference_area_m2=area,
                              reference_heating_need_kwh=zone['annual_heating_need_kwh']))
        primary = refs.primary_for_reference(reference, zones, systems['reference_primary_accounting_kwh'])
        output[role] = dict(physical_input_sha256=thermal['input_sha256'],
            annual_heating_need_kwh=thermal['annual_heating_need_kwh'],
            annual_delivered_kwh=systems['annual_delivered_kwh'],
            annual_nonrenewable_primary_kwh=systems['annual_nonrenewable_primary_kwh'],
            nonrenewable_primary_reference_kwh=primary['nonrenewable_primary_reference_kwh'],
            reference_dhw_storage_loss_kwh=systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'])
    return dict(cases=output, reference_physical_store_volume_l=reference_configuration.hot_water.storage_l,
                physical_store_sha256=annual.digest(product.model_dump(mode='json')),
                dhw_storage_loss_source=dict(url='https://e-sbirka.gov.cz/sb/2020/264',
                    locator='Příloha č. 1, tabulka 1, příprava teplé vody, Q_W,st,R',
                    modeled_boundary='one_direct_dhw_withdrawal_volume'),
                reference_loss_assigned_to='dhw', actual_sources_inherited=False,
                combined_heating_storage_reference_treatment_verified=False, can_issue=False)


def compare_working_indicators(actual, references, area_m2):
    """Compare complete modeled carrier subtotals with the separate working reference roles."""
    subtotals = actual.get('CHP_working_energy_subtotals', {})
    if 'delivered_including_solar_thermal_kwh' not in subtotals:
        return None
    if not math.isfinite(area_m2) or area_m2 <= 0:
        raise ValueError('Srovnání ukazatelů vyžaduje kladnou energeticky vztažnou plochu.')
    values = dict(delivered=subtotals['delivered_including_solar_thermal_kwh'],
                  nonrenewable_primary=subtotals.get('nonrenewable_primary_step_B_subtotal_kwh',
                                                    subtotals['nonrenewable_primary_step_A_subtotal_kwh']))
    comparisons = {}
    for role, case in references['cases'].items():
        benchmark = dict(delivered=case['annual_delivered_kwh'],
                         nonrenewable_primary=case['nonrenewable_primary_reference_kwh'])
        comparisons[role] = {
            key: dict(actual_kwh_m2_year=values[key]/area_m2, reference_kwh_m2_year=benchmark[key]/area_m2,
                      difference_kwh_m2_year=(values[key]-benchmark[key])/area_m2)
            for key in values
        }
    return dict(energy_reference_area_m2=area_m2, cases=comparisons,
                actual_unmet_thermal_need_kwh={key: port['unmet_kwh']
                                              for key, port in actual['thermal_service_ports'].items()},
                includes_optional_step_B_credit=subtotals.get('includes_optional_step_B_credit', False), can_issue=False)
