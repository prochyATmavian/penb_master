"""Independently check a one-zone dry AHU heater from a current raw PENB run."""
import argparse
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import penb_active_systems, penb_pipeline, penb_pipeline_checkpoint


def review(payload):
    """Check only the dry sensible port, separately from thermal/plant proof."""
    compiled = payload['compiled']
    active = penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    services = compiled['pipeline_active_original_services']['zones']
    cases = payload['calculated']['cases']
    results = {}
    for role, key in (('actual', 'actual'), ('classification', 'reference'),
                      ('requirement', 'reference_requirement')):
        row = cases[key]
        profile = active.ahu[role]
        design, = profile.zones
        if (profile.central_groups or profile.moisture_network or design.cooling_coil is not None
                or design.humidifier is not None or design.steam_generation is not None
                or design.heating_coil is None or any(design.additional_room_convective_gain_w)):
            raise ValueError('Tato kontrola připouští jediný suchý ohřívač bez centrální sítě.')
        reference_annual_coefficient = None
        if role != 'actual':
            reference_annual_coefficient = 0. if services[design.zone_id]['residential'] else .30
            if design.reference_annual_heating_recovery_efficiency != reference_annual_coefficient:
                raise ValueError('Jiný deklarovaný roční referenční činitel zpětného získávání tepla.')
        zone, = row['physical_input'].zones
        assert zone.id == design.zone_id
        actual = row['current_ahu_result']['zones'][zone.id]
        q = services[zone.id]['mechanical_flow_m3_h']
        assert len(actual['hourly']) == len(q) == 8760
        rho = 1.204 * (1. - .00651 * design.site_altitude_m / 293.) ** 4.255
        residuals = dict(before_coils_c=0., supply_c=0., requested_kwh=0., served_kwh=0.)
        annual_heat = []
        for i, (flow, weather, room, measured) in enumerate(zip(q, zone.hours[744:],
                row['thermal']['hourly'], actual['hourly'], strict=True)):
            if measured['hour_of_year'] != i+1:
                raise ValueError('Jiný časový index ve výstupu VZT.')
            outdoor = weather.temperature_c
            indoor = room['zones'][zone.id]['air_temperature_c']
            inlet = outdoor + (indoor-outdoor) * design.sensible_recovery_efficiency * design.recovery_operation_fraction[i]
            rise = design.supply_fan_temperature_rise_k[i]
            capacity = rho * flow * .000279
            request = capacity * max(0., design.supply_target_temperature_c[i]-rise-inlet)
            coil = design.heating_coil
            fluid_limit = capacity * max(0., coil.maximum_fluid_inlet_c[i]-inlet) * coil.temperature_efficiency
            heat = min(request, fluid_limit, coil.available_useful_capacity_kw[i])
            supply = inlet + rise + heat/capacity if flow else outdoor
            errors = dict(before_coils_c=measured['before_coils_temperature_c']-inlet if flow else 0.,
                supply_c=measured['supply_temperature_c']-supply,
                requested_kwh=measured['requested_heating_kwh']-request,
                served_kwh=measured['served_heating_kwh']-heat)
            for name, error in errors.items():
                if not math.isfinite(error) or abs(error) > 1e-8:
                    raise ValueError(f'{role}, hodina {i+1}, {name}: odchylka {error}')
                residuals[name] = max(residuals[name], abs(error))
            annual_heat.append(heat)
        total = math.fsum(annual_heat)
        if not math.isclose(total, actual['annual']['served_heating_kwh'], abs_tol=1e-8, rel_tol=1e-12):
            raise ValueError(f'{role}: rozdíl v ročním teple ohřívače.')
        results[role] = dict(hours=len(annual_heat), maximum_absolute_errors=residuals, useful_heat_kwh=total,
            selected_hourly_sensible_recovery=design.sensible_recovery_efficiency,
            declared_annual_reference_recovery=reference_annual_coefficient,
            hourly_reference_recovery_method_verified=False)
    return dict(verified_dry_sensible_ahu_heater=results, independent_vendor_run=False,
        whole_room_thermal_model_verified=False, fan_electricity_and_generator_verified=False, can_issue=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoint', type=Path)
    args = parser.parse_args()
    print(json.dumps(review(penb_pipeline_checkpoint.load(args.checkpoint,
        implementation=penb_pipeline.implementation())), ensure_ascii=False, indent=2))
