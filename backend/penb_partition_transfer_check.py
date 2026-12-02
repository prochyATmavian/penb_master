"""Independent per-face replay of the D.2 previous-surface partition operator.

The zone solver supplies room air temperature, mean radiant temperature and
HVAC power. The verifier rebuilds room-side gains from the case and advances
its own two copies of every partition from the declared initial temperatures.
It never uses the native partition temperatures or fluxes as driving inputs.
"""
from collections import Counter
import hashlib
from pathlib import Path
from time import monotonic

import numpy as np

from . import epb_building, penb_surface_lag


METHOD = 'd2-partition-transfer-replay-v1'
# Numerical agreement between two implementations, in physical units.
TEMPERATURE_TOLERANCE_K = 1e-6
POWER_TOLERANCE_W = 1e-5
FIELDS = ('surface_k', 'previous_neighbour_k', 'room_w', 'boundary_w', 'storage_w')
MASS = {'I': (0, 0, 0, 0, 1), 'E': (1, 0, 0, 0, 0),
        'IE': (.5, 0, 0, 0, .5), 'D': (.125, .25, .25, .25, .125),
        'M': (0, 0, 1, 0, 0)}


def _warmup_rooms(case):
    """Collect the room boundary histories omitted from native annual reports."""
    grounds = {z.id: penb_surface_lag._ground(z) for z in case.zones}
    rooms = {z.id: penb_surface_lag._local(z, case, grounds) for z in case.zones}
    for room in rooms.values():
        room['active_air_cuts'] = None
        room['pressure_cut_mask'] = ()
    for n in range(744):
        previous = {(copy['partition'].id, copy['side']): room['old'][copy['last']]
                    for room in rooms.values() for copy in room['copies']}
        conditions = {}
        for key, room in rooms.items():
            state, power, *_ = penb_surface_lag._hour_solution(room, case, n, {}, previous, {})
            room['old'] = state
            conditions[key] = dict(air_temperature_c=state[0],
                                   radiant_temperature_c=room['radiant'] @ state, power_w=power)
        yield conditions


class PartitionReplay:
    """Independent tridiagonal element solve, with node zero on the room side."""

    def __init__(self, case):
        zones = {z.id: z for z in case.zones}
        indexes = {key: i for i, key in enumerate(zones)}
        self.room_index = np.array([indexes[key] for p in case.partitions for key in (p.zone_a, p.zone_b)])
        self.area = np.repeat([p.area_m2 for p in case.partitions], 2)
        self.hc = np.array([getattr(p, 'hci_' + side + '_w_m2k') for p in case.partitions for side in ('a', 'b')])
        self.hr = np.array([getattr(p, 'hri_' + side + '_w_m2k') for p in case.partitions for side in ('a', 'b')])
        self.temperatures = np.repeat([(zones[p.zone_a].initial_temperature_c + zones[p.zone_b].initial_temperature_c) / 2
                                       for p in case.partitions], 2)
        self.groups = []
        for kind, size in [('window', 1), ('opaque', 4)]:
            rows, conductances, capacities = [], [], []
            for index, p in enumerate(case.partitions):
                if p.kind != kind:
                    continue
                links = np.array([1.] if size == 1 else [6., 3., 3., 6.]) / p.resistance_m2k_w
                weights = np.zeros(2) if size == 1 else np.asarray(MASS[p.mass_class])
                for side in range(2):
                    rows.append(2 * index + side)
                    conductances.append(links if side == 0 else links[::-1])
                    capacities.append((weights if side == 0 else weights[::-1])[:-1] * p.capacity_j_m2k / 3600)
            if not rows:
                continue
            rows = np.array(rows)
            g, c = np.array(conductances), np.array(capacities)
            diagonal = c + g
            diagonal[:, 1:] += g[:, :-1]
            diagonal[:, 0] += self.hc[rows] + self.hr[rows]
            # Tridiagonal elimination, factored once for repeated hourly solves.
            multiplier = np.zeros_like(g)
            for j in range(1, size):
                multiplier[:, j] = g[:, j-1] / diagonal[:, j-1]
                diagonal[:, j] -= multiplier[:, j] * g[:, j-1]
            state = np.repeat(self.temperatures[rows, None], size, axis=1)
            self.groups.append((rows, g, c, diagonal, multiplier, state))

    def step(self, air, radiant, gains_density):
        remote = self.temperatures.reshape(-1, 2)[:, ::-1].flatten()
        air, radiant, gains_density = (np.asarray(x)[self.room_index] for x in (air, radiant, gains_density))
        room_driver = self.hc * air + self.hr * radiant + gains_density
        storage, boundary = np.empty_like(remote), np.empty_like(remote)
        for rows, g, c, diagonal, multiplier, old in self.groups:
            solution = c * old
            solution[:, 0] += room_driver[rows]
            solution[:, -1] += g[:, -1] * remote[rows]
            for j in range(1, solution.shape[1]):
                solution[:, j] += multiplier[:, j] * solution[:, j-1]
            solution[:, -1] /= diagonal[:, -1]
            for j in reversed(range(solution.shape[1] - 1)):
                solution[:, j] = (solution[:, j] + g[:, j] * solution[:, j+1]) / diagonal[:, j]
            storage[rows] = np.sum(c * (solution - old), axis=1) * self.area[rows]
            boundary[rows] = g[:, -1] * (remote[rows] - solution[:, -1]) * self.area[rows]
            self.temperatures[rows] = solution[:, 0]
            old[:] = solution
        room = self.area * (self.hc * (self.temperatures - air) + self.hr * (self.temperatures - radiant))
        return np.column_stack((self.temperatures, remote, room, boundary, storage))


def _case_scope(case):
    if case.partition_coupling != 'annex_d_previous_surface' or case.surface_boundary_iteration is not None:
        return 'Requires the previous-hour neighbouring surface without within-hour iteration.'
    if not case.partitions:
        return 'No interzone partitions.'
    if case.external_unconditioned or case.directed_airflow or any(z.signed_room_system_heat for z in case.zones):
        return 'This replay does not cover external buffers, directed air networks or separate signed room heat ports.'
    return None


def _room_inputs(case):
    face_area = {z.id: sum(s.area_m2 for s in z.surfaces) for z in case.zones}
    for p in [*case.partitions, *case.internal_masses]:
        face_area[p.zone_a] += p.area_m2
        face_area[p.zone_b] += p.area_m2
    solar = {z.id: [(s.solar_plane, s.area_m2 * s.window_solar_transmittance)
                     for s in z.surfaces if s.boundary == 'outdoors' and s.window_solar_transmittance]
             for z in case.zones}

    def inputs(n, rooms):
        air, radiant, gains = [], [], []
        for z in case.zones:
            h = z.hours[n]
            room = rooms[z.id]
            air.append(room['air_temperature_c'])
            radiant.append(room['radiant_temperature_c'])
            f = z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction
            sunlight = sum(area * h.irradiation_w_m2[plane] for plane, area in solar[z.id])
            power = room['power_w']
            hvac_fraction = z.heating_convective_fraction if power >= 0 else z.cooling_convective_fraction
            gains.append(((1-f)*h.internal_gains_w + (1-z.solar_convective_fraction)*sunlight +
                          (1-hvac_fraction)*power) / face_area[z.id])
        return air, radiant, gains
    return inputs


def _observations(contacts, expected):
    by_side = {}
    for contact in contacts:
        for row in contact['copies']:
            key = (contact['id'], row['side'])
            if key in by_side or expected.get(key) != row['zone_id']:
                raise ValueError('Duplicated partition side or incorrect receiving zone.')
            # Test the published into-zone flow and independently compare the
            # local-copy field that feeds the contact report.
            if contact['into_' + row['side'] + '_w'] != row['into_room_w']:
                raise ValueError('The published partition flow differs from the receiving side.')
            by_side[key] = (row['own_surface_temperature_c'], row['previous_neighbour_surface_c'],
                            row['into_room_w'], row['incoming_boundary_w'], row['storage_change_w'])
    if by_side.keys() != expected.keys():
        raise ValueError('The hourly partition inventory is incomplete.')
    return np.array([by_side[key] for key in expected])


def verify(case):
    start = monotonic()
    digest = hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    report = dict(method=METHOD, input_sha256=digest,
                  verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  transfer_verified=False, full_penb_verified=False)
    reason = _case_scope(case)
    if reason:
        return dict(report, status='outside_scope', reason=reason)
    thermal = epb_building.calculate(case, include_hourly=True)
    if thermal['input_sha256'] != digest or len(thermal['hourly']) != 8760 or len(thermal['partition_hourly']) != 8760:
        raise ValueError('Native annual run has a different input identity or incomplete hourly output.')
    replay = PartitionReplay(case)
    inputs = _room_inputs(case)
    for n, rooms in enumerate(_warmup_rooms(case)):
        replay.step(*inputs(n, rooms))
    expected = {(p.id, side): getattr(p, 'zone_' + side) for p in case.partitions for side in ('a', 'b')}
    maximum = np.zeros((len(expected), len(FIELDS)))
    for n, (zone_hour, contacts) in enumerate(zip(thermal['hourly'], thermal['partition_hourly'])):
        delta = np.abs(replay.step(*inputs(n + 744, zone_hour['zones'])) - _observations(contacts, expected))
        if not np.isfinite(delta).all():
            raise ValueError('Non-finite value in the partition replay.')
        np.maximum(maximum, delta, out=maximum)
    maximum_by_field = maximum.max(axis=0)
    passed = bool(np.all(maximum_by_field <= [TEMPERATURE_TOLERANCE_K]*2 + [POWER_TOLERANCE_W]*3))
    by_id = {z.id: z for z in case.zones}
    mixed = [p for p in case.partitions if by_id[p.zone_a].unconditioned != by_id[p.zone_b].unconditioned]
    return dict(report, status='verified' if passed else 'failed', transfer_verified=passed,
                engine_sha256=thermal['implementation_sha256'], zones=len(by_id), partitions=len(case.partitions),
                partition_types=dict(Counter(p.kind for p in case.partitions)), heated_unheated=len(mixed),
                heated_unheated_types=dict(Counter(p.kind for p in mixed)),
                warmup_hours=744, compared_hours=8760, side_hours=maximum.shape[0]*8760,
                temperature_tolerance_k=TEMPERATURE_TOLERANCE_K, power_tolerance_w=POWER_TOLERANCE_W,
                maximum_errors=dict(zip(FIELDS, maximum_by_field.tolist())),
                per_side=[dict(partition=key[0], side=key[1], zone=zone, errors=dict(zip(FIELDS, row.tolist())))
                          for (key, zone), row in zip(expected.items(), maximum)],
                annual_heating_kwh=thermal['annual_heating_need_kwh'], elapsed_seconds=round(monotonic()-start, 2))
