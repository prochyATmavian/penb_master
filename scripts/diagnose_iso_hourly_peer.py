"""Output-blind comparison input adapter for an independent public ISO solver.

Run with .venv-penb (Python 3.12); never imports the RE:BUILD thermal solver.
The upstream source remains unmodified. Adapters supply weather, schedules,
and the explicitly prescribed floor conductances, not reference results.
"""
import argparse
import gzip
import hashlib
import inspect
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PEER = ROOT / 'validation/penb/pybuildingenergy-2.1.0/source/src'
sys.path.insert(0, str(PEER))
from pybuildingenergy.source import utils as peer
from pybuildingenergy.source import generate_profile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(input_path, out):
    if out.exists():
        raise ValueError('Use a new destination; prior evidence is immutable.')
    out.mkdir(parents=True)
    raw = json.loads(gzip.decompress(input_path.read_bytes()))
    hs = raw['hours']
    idx = pd.date_range('2008-12-01', periods=len(hs), freq='h')
    weather = pd.DataFrame(index=idx)
    weather['T2m'] = [h['temperature_c'] for h in hs]
    weather['WS10m'] = 0.0
    weather['RH'] = 50.0  # not consumed by the sensible balance
    weather['day of year'] = idx.dayofyear
    weather['hour of day'] = idx.hour
    weather['WD10m'] = 0.0
    weather['SP'] = 101325.0
    for plane in ['NV', 'EV', 'SV', 'WV', 'HOR']:
        values = [h['irradiation_w_m2'][plane] for h in hs]
        weather['I_sol_tot_' + plane] = values
        weather['I_sol_dir_w_' + plane] = values
        weather['I_sol_dif_' + plane] = 0.0
    weather['G(h)'] = weather['I_sol_tot_HOR']
    weather['Gb(n)'] = 0.0
    weather['Gd(h)'] = weather['I_sol_tot_HOR']
    # These are explicit test profiles, not generated occupancy/weather defaults.
    profiles = pd.DataFrame(index=idx)
    profiles['heating_profile'] = [int(h['heating_setpoint_c'] == 20) for h in hs]
    profiles['cooling_profile'] = 1.0
    profiles['ventilation_profile'] = 1.0
    profiles['occupancy_profile'] = 0.0
    profiles['appliances_profile'] = 1.0
    profiles['lighting_profile'] = 0.0
    profiles['comfort_profile'] = 1.0

    surfaces = []
    for s in raw['surfaces']:
        horizontal = s['id'] in ['floor', 'roof']
        azimuth = {'NV': 0, 'EV': 90, 'SV': 180, 'WV': 270, 'HOR': 0}[s['solar_plane']]
        rsi = 1 / (s['hci_w_m2k'] + s['hri_w_m2k'])
        rse = 1 / (s['hce_w_m2k'] + s['hre_w_m2k'])
        t = dict(name=s['id'], type='transparent' if s['kind'] == 'window' else 'opaque',
                 boundary='OUTDOORS', area=s['area_m2'],
                 sky_view_factor=s['sky_view'],
                 u_value=1 / (s['resistance_m2k_w'] + rsi + rse),
                 solar_absorptance=s['solar_absorptance'],
                 thermal_capacity=s['capacity_j_m2k'],
                 construction_class='class_' + s['mass_class'].lower(),
                 orientation=dict(azimuth=azimuth, tilt=0 if horizontal else 90),
                 name_adj_zone=None, height=2.7, length=s['area_m2'] / 2.7,
                 convective_heat_transfer_coefficient_internal=s['hci_w_m2k'],
                 radiative_heat_transfer_coefficient_internal=s['hri_w_m2k'],
                 convective_heat_transfer_coefficient_external=s['hce_w_m2k'],
                 radiative_heat_transfer_coefficient_external=s['hre_w_m2k'])
        if s['kind'] == 'window':
            t.update(g_value=s['window_solar_transmittance'],
                     solar_transmittance_correction_factor=1.0,
                     frame_area_fraction=0.0, shading=False, width=s['area_m2'] / 2.7)
        surfaces.append(t)
    building = dict(building=dict(name=raw['name'], azimuth_relative_to_true_north=0,
        latitude=39.76, longitude=-104.86, exposed_perimeter=28, height=2.7,
        wall_thickness=.1, n_floors=1, building_type_class='Residential_apartment',
        adj_zones_present=False, number_adj_zone=0, net_floor_area=raw['floor_area_m2'],
        construction_class='class_i', construction_year='2010-today', country='USA', volume=129.6),
        building_surface=surfaces,
        building_parameters=dict(
            temperature_setpoints=dict(heating_setpoint=20.0, heating_setback=10.0,
                cooling_setpoint=27.0, cooling_setback=27.0, units='degC'),
            system_capacities=dict(heating_capacity=raw['heating_capacity_w'],
                cooling_capacity=raw['cooling_capacity_w'], units='W'),
            internal_gains=[dict(name=n, full_load=(hs[0]['internal_gains_w']/raw['floor_area_m2']
                if n=='appliances' else 0), weekday=[1.0]*24, weekend=[1.0]*24)
                for n in ['occupants','appliances','lighting']],
            construction=dict(wall_thickness=.1, thermal_bridge_heat_W_K=0.0),
            ventilation=dict(components=[dict(name='infiltration',ventilation_type='constant_ach',
                air_changes_per_hour=hs[0]['airflow_m3_h']/129.6)])),
        units=dict(area='m2', u_value='W/m2K', thermal_capacity='J/m2K'))
    # Upstream overrides declared zero capacities with 45 kW during warmup.
    # Its documented no-system sentinel is the only input route that keeps
    # this prescribed free-floating month free floating too. Setpoints are
    # inactive when a service has zero available power; no equation changes.
    if raw['heating_capacity_w'] == 0:
        building['building_parameters']['temperature_setpoints'].update(
            heating_setpoint=-999.0, heating_setback=-999.0)
    if raw['cooling_capacity_w'] == 0:
        building['building_parameters']['temperature_setpoints'].update(
            cooling_setpoint=999.0, cooling_setback=999.0)
    if len({h['internal_gains_w'] for h in hs}) != 1 or len({h['airflow_m3_h'] for h in hs}) != 1:
        raise ValueError('This adapter requires the constant ISO test gain and airflow.')

    original_network = peer.ISO52016.Conductance_node_of_element
    explicit = {s['id']: s.get('nodal_conductance') for s in raw['surfaces']}
    networks = {}
    def source_network(self, obj, **kwargs):
        result = original_network(obj, **kwargs)
        for i, surf in enumerate(obj['building_surface']):
            override = explicit[surf['name']]
            if override:
                result.h_pli_eli[:, i] = override['conductances_w_m2k']
            networks[surf['name']] = result.h_pli_eli[:, i].tolist()
        return result

    upstream_type = peer._single_zone_opaque_surface_iso_type
    def source_type(surface):
        # Upstream interprets sky_view=0 as ground despite OUTDOORS.
        # Preserve the declared ISO test boundary, without epsilon sky gain.
        return 'OP' if surface['name'] == 'floor' else upstream_type(surface)

    class SourceProfiles:
        def __init__(self, **kwargs): pass
        def generate(self): return profiles.copy()

    # Observe upstream states without altering its thermal equations. The
    # progress callback occurs once after every completed timestep.
    node_rows = []
    class ObserverProgress:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def set_postfix(self, *args, **kwargs): pass
        def update(self, *args, **kwargs):
            f = inspect.currentframe().f_back
            loc = f.f_locals
            if 'Tstepi' not in loc or 'Theta_curr_state' not in loc:
                return
            n = int(loc['Tstepi'])
            if n < 744: return
            nodes = loc['nodes']
            temperatures = np.asarray(loc['Theta_curr_state'])
            nodal = {}
            for i, surf in enumerate(loc['building_object']['building_surface']):
                first = 1 + int(nodes.PlnSum[i])
                nodal[surf['name']] = temperatures[first:first+int(nodes.Pln[i])].tolist()
            node_rows.append(dict(hour=n-744, nodes=nodal,
                air_c=float(temperatures[0]), internal_gain_w=float(loc['int_gains']),
                transmitted_solar_w=float(loc['Phi_sol_dir_zt_t']),
                hve_w_k=float(loc['H_ve_nat']), heating_setpoint_c=float(loc['Theta_H_set']),
                cooling_setpoint_c=float(loc['Theta_C_set']),
                hvac_w=float(loc['Phi_HC_nd_act'][n])))

    with patch.object(peer.ISO52016, 'Weather_data_bui', return_value=SimpleNamespace(simulation_df=weather)), \
         patch.object(peer, 'Calculation_ISO_52010', return_value=SimpleNamespace(sim_df=weather)), \
         patch.object(generate_profile, 'HourlyProfileGenerator', SourceProfiles), \
         patch.object(generate_profile, 'get_country_code_from_latlon', return_value='US'), \
         patch.object(peer.ISO52016, 'Conductance_node_of_element', source_network), \
         patch.object(peer, '_single_zone_opaque_surface_iso_type', source_type), \
         patch.object(peer, 'tqdm', ObserverProgress):
        result = peer.ISO52016.Temperature_and_Energy_needs_calculation(building,
            weather_source='epw', path_weather_file='unused-source-weather',
            c_int_per_A_us=raw['air_furniture_capacity_j_m2k'],
            f_int_c=raw['internal_convective_fraction'], f_sol_c=raw['solar_convective_fraction'],
            f_H_c=raw['heating_convective_fraction'], f_C_c=raw['cooling_convective_fraction'],
            delta_Theta_er=raw['sky_temperature_difference_k'], warmup_hours=744)
    if result is None:
        raise RuntimeError('Independent solver did not complete.')
    hourly = result[0]
    if len(hourly) != 8760 or len(node_rows) != 8760 or [r['hour'] for r in node_rows] != list(range(8760)):
        raise ArithmeticError('Missing or duplicate peer hours.')
    hourly.to_csv(out/'hourly.csv', index_label='time_start')
    (out/'nodes.json.gz').write_bytes(gzip.compress(json.dumps(node_rows, separators=(',',':')).encode(), mtime=0))
    (out/'adapted-input.json').write_text(json.dumps(building, indent=2)+'\n')
    metadata=dict(input_sha256=digest(input_path), adapter_sha256=digest(Path(__file__)),
        peer_utils_sha256=digest(Path(peer.__file__)),
        peer_package='pybuildingenergy2.1.0', peer_source_modified=False,
        source_url='https://github.com/EURAC-EEBgroup/pyBuildingEnergy',
        imports_production_solver=False, expected_results_read=False,
        source_input_transcription_shared=True, validates_source_transcription=False,
        input_adapters=['Exact input weather series without solar retransposition',
            'Exact thermostat profiles', 'Explicit h1 floor-network input from Table23/24 footnotea',
            'Declared OUTDOORS floor preserved despite upstream legacy sky=0 convention',
            'Zero available capacity uses upstream no-system thermostat sentinel to prevent forced warmup heating/cooling'],
        hours_compared=len(hourly), networks=networks,
        annual_heating_kwh=float(hourly['Q_H'].sum()/1000),
        annual_cooling_kwh=float(hourly['Q_C'].sum()/1000),
        normative_acceptance=False)
    (out/'summary.json').write_text(json.dumps(metadata, indent=2)+'\n')
    print(json.dumps(metadata))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args()
    run(args.input.resolve(), args.output.resolve())
