"""Read-only reconstruction of individual nodal heat balances.

This module does not assemble or solve the production matrix and never reads
reference outcomes. Signs are explicit: positive boundary/gain flows enter a
node, positive link flows run from the outside node towards the inside node.
The audit is diagnostic evidence, not an independent normative acceptance.
"""
import math
import hashlib
from pathlib import Path

import numpy as np

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def trace_hour(*, case, hour, annual_hour_index, surfaces, first, last,
               capacity, old, actual, power, fractions_internal,
               fractions_solar, fractions_hvac):
    area = math.fsum(s.area_m2 for s in surfaces)
    radiant_c = math.fsum(s.area_m2 * float(actual[end])
                        for s, end in zip(surfaces, last)) / area
    transmitted = math.fsum(s.area_m2 * s.window_solar_transmittance
                            * hour.irradiation_w_m2[s.solar_plane] for s in surfaces)
    storage = capacity * (actual - old) / 3600
    incoming_air = (fractions_internal[0] * hour.internal_gains_w
                    + fractions_solar[0] * transmitted
                    + fractions_hvac[0] * power)
    ventilation = (hour.airflow_m3_h * case.air_capacity_wh_m3k
                   * (hour.temperature_c - float(actual[0])))
    bridges = case.thermal_bridges_w_k * (hour.temperature_c - float(actual[0]))
    incoming_air += ventilation + bridges
    rows = []
    maximum_node_error = 0.
    for s, start, end in zip(surfaces, first, last):
        temperatures = actual[start:end + 1]
        # Independently recover each link from the documented input network.
        if s.kind == 'window':
            shutter=getattr(s,'thermal_shutter',None)
            extra=(shutter.additional_resistance_m2k_w if shutter is not None
                and shutter.closed_hours[annual_hour_index] else 0.)
            conductances = [1 / (s.resistance_m2k_w+extra)]
        elif s.nodal_conductance is not None:
            conductances = s.nodal_conductance.conductances_w_m2k
        else:
            conductances = [v / s.resistance_m2k_w for v in (6, 3, 3, 6)]
        links = np.array([s.area_m2 * h * (float(a) - float(b))
                          for h, a, b in zip(conductances, temperatures, temperatures[1:])])
        convective_exterior = s.area_m2 * s.hce_w_m2k * (hour.temperature_c - float(temperatures[0]))
        radiative_exterior = s.area_m2 * s.hre_w_m2k * (hour.temperature_c - float(temperatures[0])
                                  - s.sky_view * case.sky_temperature_difference_k)
        absorbed = s.area_m2 * s.solar_absorptance * hour.irradiation_w_m2[s.solar_plane]
        convective_to_air = s.area_m2 * s.hci_w_m2k * (float(temperatures[-1]) - float(actual[0]))
        radiative_interior = s.area_m2 * s.hri_w_m2k * (radiant_c - float(temperatures[-1]))
        internal_radiant = fractions_internal[1] * hour.internal_gains_w * s.area_m2 / area
        solar_radiant = fractions_solar[1] * transmitted * s.area_m2 / area
        hvac_radiant = fractions_hvac[1] * power * s.area_m2 / area
        net = np.zeros(len(temperatures))
        net[:-1] -= links
        net[1:] += links
        net[0] += convective_exterior + radiative_exterior + absorbed
        net[-1] += -convective_to_air + radiative_interior + internal_radiant + solar_radiant + hvac_radiant
        residuals = storage[start:end + 1] - net
        maximum_node_error = max(maximum_node_error, float(np.max(np.abs(residuals))))
        incoming_air += convective_to_air
        rows.append(dict(surface_id=s.id, area_m2=s.area_m2,
            node_temperature_c=temperatures.tolist(), previous_node_temperature_c=old[start:end + 1].tolist(),
            node_capacity_j_k=capacity[start:end + 1].tolist(),
            node_storage_w=storage[start:end + 1].tolist(),
            conduction_towards_inside_w=links.tolist(),
            exterior_convection_w=convective_exterior, exterior_radiation_w=radiative_exterior,
            absorbed_solar_w=absorbed, convection_to_air_w=convective_to_air,
            interior_radiation_into_surface_w=radiative_interior,
            internal_radiant_gain_w=internal_radiant, solar_radiant_gain_w=solar_radiant,
            hvac_radiant_gain_w=hvac_radiant, node_balance_residual_w=residuals.tolist()))
    air_error = float(storage[0]) - incoming_air
    maximum_node_error = max(maximum_node_error, abs(air_error))
    return dict(annual_hour_index=annual_hour_index, month=hour.month, hour_ending=hour.hour_ending,
        outdoor_c=hour.temperature_c, air_c=float(actual[0]), previous_air_c=float(old[0]),
        radiant_c=radiant_c, operative_c=(float(actual[0]) + radiant_c) / 2,
        hvac_power_w=float(power), internal_gain_w=hour.internal_gains_w,
        transmitted_solar_w=transmitted, air_storage_w=float(storage[0]),
        ventilation_into_air_w=ventilation, bridges_into_air_w=bridges,
        air_balance_residual_w=air_error, surfaces=rows,
        maximum_node_balance_error_w=maximum_node_error,
        interior_radiation_sum_w=math.fsum(s['interior_radiation_into_surface_w'] for s in rows),
        sign_convention='Boundary/gain positive into node; conduction positive outside to inside; convection positive surface to air.',
        independent_normative_acceptance=False)
