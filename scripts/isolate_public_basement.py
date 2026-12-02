"""Conditional inverse audit of two ground faces, not a PENB prediction.

Published native air/radiant temperature and power are diagnostic operands.
Outdoor elements are integrated separately with those same inner boundaries.
Two independent balances (mean radiant temperature and air heat balance)
then identify the aggregate floor and underground-wall face temperatures.
No inferred value is substituted into a production calculation.
"""
import argparse, csv, gzip, hashlib, json, sys
from pathlib import Path
import numpy as np
from scipy.linalg import lu_factor, lu_solve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_building, penb_ground_basement
from backend.penb_hourly import _nodes
from scripts.validate_public_penb_native import read_export, series


def integrate(surface, ground, zone, air, radiant, power, internal, solar):
    """Per-m² implicit heat balances, with all nodes and fluxes explicit."""
    if ground:
        r = ground['nodal_floor_resistance_m2k_w']
        rg = ground['half_metre_ground_resistance_m2k_w']
        weights = dict(I=[0, 0, 1], E=[1, 0, 0], IE=[.5, 0, .5],
                       D=[.25, .5, .25], M=[0, 1, 0])[surface.mass_class]
        capacities = np.r_[0., ground['half_metre_ground_capacity_j_m2k'],
                           np.array(weights)*surface.capacity_j_m2k]
        conduct = np.array([2/rg, 1/(r/4+rg/2), 2/r, 4/r])
        external_h = 1/ground['virtual_layer_resistance_m2k_w']
    else:
        capacities, conduct = _nodes(surface)
        external_h = surface.hce_w_m2k + surface.hre_w_m2k
    dt = capacities/3600
    matrix = np.diag(dt)
    for n, g in enumerate(conduct):
        matrix[n, n] += g; matrix[n+1, n+1] += g
        matrix[n, n+1] -= g; matrix[n+1, n] -= g
    matrix[0, 0] += external_h
    matrix[-1, -1] += surface.hci_w_m2k+surface.hri_w_m2k
    lu = lu_factor(matrix)
    total_area = sum(s.area_m2 for s in zone.surfaces)
    old = np.full(len(capacities), zone.initial_temperature_c)
    faces = []; boundary_temperatures = []
    # Native year-end December is a conditional warm-up, not the native
    # program's original hidden initialization. January startup is separate.
    indices = list(range(8760-744, 8760))+list(range(8760))
    for n, i in enumerate(indices):
        h = zone.hours[i+744]
        rhs = dt*old
        fraction = (h.internal_convective_fraction if h.internal_convective_fraction
                    is not None else zone.internal_convective_fraction)
        radiant_gain = ((1-fraction)*internal[i]
            +(1-zone.solar_convective_fraction)*solar[i]
            +(1-zone.heating_convective_fraction)*max(power[i], 0)
            +(1-zone.cooling_convective_fraction)*min(power[i], 0))/total_area
        rhs[-1] += (surface.hci_w_m2k*air[i]
                    +surface.hri_w_m2k*radiant[i]+radiant_gain)
        temperature = (ground['monthly'][h.month-1]['virtual_temperature_c']
                       if ground else h.temperature_c)
        extra = (0 if ground else surface.solar_absorptance
                 *h.irradiation_w_m2[surface.solar_plane]
                 -surface.sky_view*surface.hre_w_m2k*zone.sky_temperature_difference_k)
        rhs[0] += external_h*temperature+extra
        old = lu_solve(lu, rhs)
        if n >= 744:
            faces.append(float(old[-1])); boundary_temperatures.append(temperature)
    return np.array(faces), boundary_temperatures


def run(base, own_result, export, output):
    output.mkdir(parents=True, exist_ok=False)
    raw = json.loads(gzip.decompress(base.read_bytes()))
    model = epb_building.Building.model_validate(raw)
    if len(model.zones) != 1 or model.partitions or model.internal_masses:
        raise ValueError('This inverse audit requires one zone without hidden inner faces')
    z = model.zones[0]; annual = z.hours[744:]
    data = read_export(export)
    own = json.loads(gzip.decompress(own_result.read_bytes()))
    summaries = {}
    for mode in ['own_self_check', 'native_conditional']:
        if mode == 'own_self_check':
            trace = [h['zones'][z.id] for h in own['hourly']]
            air = np.array([h['air_temperature_c'] for h in trace])
            radiant = np.array([h['radiant_temperature_c'] for h in trace])
            power = np.array([h['power_w'] for h in trace])
        else:
            air = np.array(series(data, 'Z1', 'theta_int_a_ztc_t (3)', '°C'))
            radiant = np.array(series(data, 'Z1', 'theta_int_r_mn_ztc_t (3)', '°C'))
            power = np.array(series(data, 'Z1', 'Phi_HC_ld_un_ztc_t', 'W'))
        internal = np.array([h.internal_gains_w for h in annual])
        solar = np.array([sum(s.area_m2*s.window_solar_transmittance
                         *h.irradiation_w_m2[s.solar_plane]
                         for s in z.surfaces if s.boundary == 'outdoors') for h in annual])
        temperatures = {}; ground_faces = {}
        for s in z.surfaces:
            g = penb_ground_basement.element(z.ground, s.ground_role) if s.boundary == 'ground' else None
            face, _ = integrate(s, g, z, air, radiant, power, internal, solar)
            temperatures[s.id] = face
            if g:
                if s.ground_role in ground_faces:
                    raise ValueError('This diagnostic requires one aggregate face per ground role')
                ground_faces[s.ground_role] = s
        floor, wall = [ground_faces[k] for k in ['floor', 'wall']]
        atotal = sum(s.area_m2 for s in z.surfaces)
        hc_total = sum(s.area_m2*s.hci_w_m2k for s in z.surfaces)
        outside = [s for s in z.surfaces if s.boundary != 'ground']
        radiant_target = atotal*radiant-sum(s.area_m2*temperatures[s.id] for s in outside)
        previous_air = np.r_[air[-1], air[:-1]]
        storage_air = z.floor_area_m2*z.air_furniture_capacity_j_m2k*(air-previous_air)/3600
        fractions = np.array([h.internal_convective_fraction if h.internal_convective_fraction
                            is not None else z.internal_convective_fraction for h in annual])
        convective_gains = (fractions*internal+z.solar_convective_fraction*solar
                            +z.heating_convective_fraction*np.maximum(power, 0)
                            +z.cooling_convective_fraction*np.minimum(power, 0))
        outside_air = np.array([h.temperature_c for h in annual])
        natural = np.array([h.airflow_m3_h for h in annual])
        mechanical = np.array([h.mechanical_airflow_m3_h for h in annual])
        if z.ventilation_heat_recovery:
            recovery = z.ventilation_heat_recovery
            extract = previous_air if recovery.extract_temperature_basis == 'previous_hour_air' else air
            supply = outside_air+recovery.sensible_efficiency*(extract-outside_air)
        else:
            supply = outside_air
        ventilation = z.air_capacity_wh_m3k*(natural*(outside_air-air)+mechanical*(supply-air))
        bridges = z.thermal_bridges_w_k*(outside_air-air)
        air_target = (storage_air-convective_gains-ventilation-bridges+hc_total*air
                      -sum(s.area_m2*s.hci_w_m2k*temperatures[s.id] for s in outside))
        determinant = floor.area_m2*wall.area_m2*(wall.hci_w_m2k-floor.hci_w_m2k)
        if abs(determinant) < 1e-10:
            raise ValueError('The two ground-face balances are not identifiable')
        inferred_floor = ((wall.hci_w_m2k*radiant_target-air_target)
                          /(floor.area_m2*(wall.hci_w_m2k-floor.hci_w_m2k)))
        inferred_wall = ((air_target-floor.hci_w_m2k*radiant_target)
                         /(wall.area_m2*(wall.hci_w_m2k-floor.hci_w_m2k)))
        rows = []
        for i, h in enumerate(annual):
            rows.append(dict(hour=i+1, month=h.month, air_c=air[i], radiant_c=radiant[i],
                floor_inferred_c=inferred_floor[i], floor_current_c=temperatures[floor.id][i],
                wall_inferred_c=inferred_wall[i], wall_current_c=temperatures[wall.id][i]))
        with (output/(mode+'.csv')).open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
        months = []
        for m in range(1, 13):
            selected = np.array([h.month == m for h in annual])
            row = dict(month=m, hours=int(selected.sum()))
            for role, inferred, surface in [('floor', inferred_floor, floor), ('wall', inferred_wall, wall)]:
                diff = inferred-temperatures[surface.id]
                row.update({role+'_inferred_c':float(inferred[selected].mean()),
                    role+'_current_c':float(temperatures[surface.id][selected].mean()),
                    role+'_mean_difference_k':float(diff[selected].mean()),
                    role+'_rms_difference_k':float(np.sqrt(np.mean(diff[selected]**2)))})
            months.append(row)
        summaries[mode] = dict(monthly=months,
            initialization_limitation='Year-end December trace used as warm-up; exclude initial January from strict self-check')
        if mode == 'own_self_check':
            error = max(abs(inferred_floor[744:]-temperatures[floor.id][744:]).max(),
                        abs(inferred_wall[744:]-temperatures[wall.id][744:]).max())
            summaries[mode]['maximum_face_difference_after_January_k'] = float(error)
            if error > 1e-5:
                raise ArithmeticError('Inverse-balance self-check failed: '+str(error))
    report = dict(schema='conditional-ground-faces-1', results=summaries,
        native_outputs_used_as_operands=True, independent_prediction=False,
        does_not_identify_unique_native_ground_network=True,
        normative_method_accepted=False, production_modified=False, can_issue=False,
        inputs_sha256={str(p.resolve().relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in [base, own_result, export, Path(__file__)]})
    (output/'diagnostic.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(report['results'], ensure_ascii=False))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', type=Path, required=True)
    p.add_argument('--own-result', type=Path, required=True)
    p.add_argument('--export', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args(); run(a.base, a.own_result, a.export, a.output)
