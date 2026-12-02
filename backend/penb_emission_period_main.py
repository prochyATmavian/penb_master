"""Explicit EN15316-2 monthly emission, never a fallback for singular Eq20.

The original hourly M2 need is aggregated over complete calendar months.
Eq1/2/8–12 apply once to the WHOLE emission stage. Proportional disaggregation
only transports monthly energy through a fixed linear gas conversion; it is
not a prediction of hourly embedded losses or a modified hourly Eq20.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import math
from pathlib import Path
import numpy as np

from . import epb_building as m2, penb_emission15316 as emission
from . import penb_emission_m2 as bridge

METHOD = 'CSN-EN15316-2:2018-project-monthly-heating-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
ALLOCATION = 'proportional_to_original_hourly_need_for_linear_monthly_accounting_only'


def validate_linear_scope(c):
    """No time-dependent downstream method may consume allocated heat as physics."""
    g = c.heating
    if (g.kind != 'boiler' or g.carrier != 'gas' or g.emission_efficiency != 1 or g.seasonal_heat_pump is not None
            or getattr(g, 'seasonal_gas_heating', None) is not None
            or g.auxiliary_active_w != 0 or g.auxiliary_input is not None
            or g.recoverable_distribution_fraction != 0
            or g.fuel_energy_basis != 'net_calorific_value' or g.fuel_hhv_lhv_ratio is not None):
        raise ValueError('Monthly emission requires fixed linear net-gas generation/distribution, no auxiliaries or recovered heat.')
    for key in ('heating_supply', 'shared_heating_dhw_supply', 'dedicated_dhw_supply',
            'shared_constant_gas_evidence', 'dhw_distribution', 'active_systems',
            'local_heating_generators', 'cooling_storage'):
        if getattr(c, key, None):
            raise ValueError('Monthly emission linear scope excludes '+key+'.')
    if getattr(c, 'heating_circuits', None):
        raise ValueError('Monthly emission does not feed allocated loads into hourly distribution circuits.')
    if c.pv.capacity_kwp or c.pv.battery_kwh or c.pv.immersion_kw or any(
            getattr(c.pv, key, None) for key in ('normative_production', 'accounting_evidence',
                'grid_export_evidence', 'battery_subsystem', 'thermal_preheater')):
        raise ValueError('Monthly emission excludes PV/storage and cases requiring hourly coupled energy accounting.')
    water = c.hot_water
    if water.enabled and (water.recoverable_loss_fraction or water.generator.seasonal_heat_pump is not None):
        raise ValueError('Monthly emission excludes DHW recovered heat or time-dependent heat pumps.')
    for use in c.zones.values():
        if any(getattr(use, key, None) for key in ('humidity', 'humidity_control',
                'humidification', 'dehumidification', 'active_ahu_supply')):
            raise ValueError('Monthly emission excludes active air treatment and humidity control.')


def prepare_request(case, configuration):
    from . import penb_emission_main as main
    spec = configuration.heating_emission
    if spec is None or spec.method != METHOD:
        raise ValueError('Monthly emission needs an explicit distinct source-selected method.')
    validate_linear_scope(configuration)
    if (len(case.zones) != 1 or case.partitions or case.internal_masses or case.air_links
            or case.thermal_links or case.external_unconditioned or case.directed_airflow is not None):
        raise ValueError('Monthly emission requires one physical heating zone without additional networks.')
    z = case.zones[0]
    if (z.id != spec.zone_id or z.unconditioned or z.ground is not None
            or z.cooling_capacity_w != 0 or any(h.cooling_enabled for h in z.hours)
            or any(s.boundary != 'outdoors' for s in z.surfaces)
            or z.heating_capacity_w != spec.nominal_useful_output_kw*1000.
            or z.heating_convective_fraction != spec.convective_fraction):
        raise ValueError('Monthly emission physical boundary, source emitter or zone inventory differs.')
    for key in ('pressure_infiltration', 'ventilation_heat_recovery', 'reference_ventilation_recovery',
            'ventilation_supply_profile', 'passive_balanced_heat_recovery', 'active_ahu_supply'):
        if getattr(z, key, None) is not None:
            raise ValueError('Monthly emission selected physical scope excludes '+key+'.')
    if z.warmup_hours != 744 or len(z.hours) != 9504:
        raise ValueError('Monthly emission needs the complete native8760+744 source clock.')
    annual = z.hours[744:]
    if any((h.month, h.hour_ending) != (d.month, d.hour+1) for h, d in zip(annual,
            (datetime(2001, 1, 1)+timedelta(hours=i) for i in range(8760)))):
        raise ValueError('Monthly aggregation requires the canonical calendar, not sample order alone.')
    if any(a.model_dump(mode='json') != b.model_dump(mode='json')
            for a, b in zip(z.hours[:744], annual[-744:])):
        raise ValueError('Monthly source warmup must repeat the same year final744 hours.')
    periods = []
    for month in range(1, 13):
        positions = [i for i, h in enumerate(annual) if h.month == month]
        targets = {annual[i].heating_setpoint_c for i in positions}
        if len(targets) != 1:
            raise ValueError('Monthly emission currently requires a constant source setpoint within each month; no inferred schedule average.')
        periods.append(dict(month=month, hours=len(positions),
            initial_indoor_temperature_c=next(iter(targets)),
            mean_outdoor_temperature_c=math.fsum(annual[i].temperature_c for i in positions)/len(positions)))
    return dict(method=METHOD, configuration_emission_sha256=emission.digest(spec),
        original_physical_input_sha256=bridge.native_sha(case), periods=periods,
        main_implementation_sha256=main.IMPLEMENTATION_SHA256)


def build_book(case, thermal, configuration, origin):
    from . import penb_emission_main as main
    spec = configuration.heating_emission
    request = prepare_request(case, configuration)
    main._check_native(case, thermal, spec.zone_id)
    heat = [max(row['zones'][spec.zone_id]['power_w'], 0.)/1000. for row in thermal['hourly']]
    periods = []; rows = []; offset = 0
    delta = spec.corrections.period_increment()
    for meta in request['periods']:
        count = meta['hours']; values = heat[offset:offset+count]
        need = math.fsum(values)
        calc = emission.calculate_period(dict(method='CSN-EN15316-2:2018-monthly-or-annual-heating-Eq1-15',
            source_basis=spec.source_basis, corrections=spec.corrections,
            initial_indoor_temperature_c=meta['initial_indoor_temperature_c'],
            mean_outdoor_temperature_c=meta['mean_outdoor_temperature_c'],
            useful_heat_out_kwh=need, interval_hours=count, auxiliaries=[]))
        denominator = calc['equivalent_indoor_temperature_c']-meta['mean_outdoor_temperature_c']
        factor = calc['required_emission_input_kwh']/need if need else 1.
        periods.append({**meta, 'increment_k':delta,
            'equivalent_indoor_temperature_c':calc['equivalent_indoor_temperature_c'],
            'temperature_difference_k':denominator, 'original_M2_output_kwh':need,
            'emission_loss_kwh':calc['emission_loss_kwh'],
            'required_emission_input_kwh':calc['required_emission_input_kwh'],
            'demand_factor':factor})
        for i, q in enumerate(values, offset+1):
            required = q*factor
            # Diagnostic partition of the linear Eq8 sum, not separate Eq20.
            embedded = q*spec.corrections.embedded_k/denominator if q and spec.corrections.embedded_k else 0.
            rows.append(dict(hour_of_year=i, month=meta['month'], original_M2_output_kwh=q,
                required_emission_input_kwh=required, emission_loss_kwh=required-q,
                embedded_loss_kwh=embedded))
        offset += count
    totals = {key:math.fsum(row[key] for row in rows) for key in rows[0] if key.endswith('_kwh')}
    return dict(method=METHOD, input_sha256=emission.digest(request),
        physical_inputs=dict(original=case.model_dump(mode='json')),
        thermal_results=dict(original=thermal),
        source_receipt=dict(native_M2_calls=1, native_engine=m2.VERSION,
            native_implementation_sha256=m2.IMPLEMENTATION_SHA256,
            emission_implementation_sha256=emission.IMPLEMENTATION_SHA256,
            orchestrator_implementation_sha256=IMPLEMENTATION_SHA256,
            original_physical_input_sha256=bridge.native_sha(case)),
        project_binding=dict(method=METHOD, configuration_emission_sha256=emission.digest(spec),
            original_physical_input_sha256=bridge.native_sha(case),
            origin_before_service_recoveries_sha256=bridge.native_sha(origin),
            native_results_sha256=dict(original=emission.digest(thermal)),
            orchestrator_implementation_sha256=IMPLEMENTATION_SHA256,
            main_implementation_sha256=main.IMPLEMENTATION_SHA256),
        emission=dict(method=METHOD, calculation_interval='calendar_month',
            allocation=ALLOCATION, hourly_embedded_loss_prediction=False,
            periods=periods, hourly=rows, totals=totals), whole_PENB_accepted=False, can_issue=False)


def service_input(thermal, configuration, book):
    spec = configuration.heating_emission
    try:
        case = m2.Building.model_validate(book['physical_inputs']['original'])
        binding = book['project_binding']
        # No recovered-gain transformation is allowed in this finite linear route.
        if binding['origin_before_service_recoveries_sha256'] != bridge.native_sha(case):
            raise ValueError('Monthly emission cannot use unreviewed recovered room heat.')
        expected = build_book(case, thermal, configuration, case)
        if emission.digest(expected) != emission.digest(book):
            raise ValueError('Monthly emission book differs from its exact current source/native operands.')
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Incomplete monthly emission source book.') from exc
    totals = book['emission']['totals']; need = totals['original_M2_output_kwh']
    required = totals['required_emission_input_kwh']
    from . import penb_emission_main as main
    audit = dict(method=METHOD, source_norm_sha256=emission.SOURCE_SHA256,
        implementation_sha256=IMPLEMENTATION_SHA256, physical_input_sha256=bridge.native_sha(case),
        configuration_emission_sha256=emission.digest(spec), zone_id=spec.zone_id,
        role='actual', period_id=spec.period_id, original_need_kwh=need,
        required_emission_input_kwh=required, emission_loss_kwh=totals['emission_loss_kwh'],
        embedded_loss_kwh=totals['embedded_loss_kwh'], equivalent_efficiency=need/required if required else None,
        totals=dict(totals), periods=book['emission']['periods'], calculation_interval='calendar_month',
        allocation=ALLOCATION, hourly_embedded_loss_prediction=False, native_M2_calls=1,
        original_target_attainment=main._attainment(case, thermal),
        legacy_eta_replaced=True, legacy_eta_em_used=False, emission_loss_added_as_room_gain=False,
        whole_PENB_accepted=False, can_issue=False)
    return dict(emitter_input_kwh={spec.zone_id:[r['required_emission_input_kwh'] for r in book['emission']['hourly']]}, audit=audit)


def coupled_systems(case, services, configuration, *, recovery_audit, progress=None):
    prepare_request(case, configuration)
    if progress:progress(0)
    before = bridge.native_sha(case)
    thermal = m2.calculate(case, include_hourly=True)
    if bridge.native_sha(case) != before:
        raise ValueError('Monthly native M2 calculation changed its physical source.')
    book = build_book(case, thermal, configuration, case)
    port = service_input(thermal, configuration, book)
    from . import penb_systems
    systems = penb_systems.calculate(thermal, services, configuration,
        reference=False, reference_purpose=None, heating_emission=book)
    gains = {z.id:np.zeros(8760) for z in case.zones}
    if any(any(v != 0 for v in values) for values in systems['recoverable_zone_kwh'].values()):
        raise ValueError('Monthly emission received unsupported nonzero recovered room heat.')
    return dict(thermal=thermal, systems=systems, physical_input=case,
        internal_gain_recovery_audit=recovery_audit(case, case, gains),
        applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()}, recoverable_loss_iterations=1,
        maximum_recoverable_iteration_difference_kwh=0., heating_emission_pair=book,
        heating_emission_audit=port['audit'])
