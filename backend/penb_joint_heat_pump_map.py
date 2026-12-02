"""Select an attainable simultaneous operating point from a documented map."""

from itertools import combinations

import numpy as np


TOLERANCE = 1e-10


def _intersection(coefficients, limits, active_constraints):
    matrix = coefficients[:, active_constraints, :]
    scale = np.max(matrix, axis=2)
    matrix = matrix / scale[:, :, None]
    independent = np.abs(np.linalg.det(matrix)) > 64 * np.finfo(float).eps
    weights = np.full(matrix.shape[:2], -1.)
    target = limits[:, active_constraints] / scale
    weights[independent] = np.linalg.solve(matrix[independent], target[independent, :, None])[:, :, 0]
    return weights


def dispatch(pump, needs, budget):
    hours = np.zeros_like(budget)
    outputs = {service: np.zeros_like(budget) for service in ('heating', 'dhw')}
    electricity = np.zeros_like(budget)
    enabled = np.array([point.powered for point in pump.joint_points])
    selected = np.flatnonzero(enabled & (budget > 0.) & (needs['heating'] > 0.) & (needs['dhw'] > 0.))
    if not selected.size:
        return hours, outputs, electricity

    limits = np.column_stack((budget[selected], needs['heating'][selected], needs['dhw'][selected]))
    priority = np.asarray(pump.joint_priority)
    water_first = (priority if priority.ndim == 0 else priority[selected]) == 'dhw_first'
    powers = np.array([[(setting.heating_output_kw, setting.dhw_output_kw, setting.electricity_kw)
        for setting in pump.joint_points[i].settings] for i in selected])
    best = np.zeros((selected.size, 4))  # time, useful H, useful DHW, electricity

    def consider(weights, settings):
        admissible = np.all(weights >= -TOLERANCE, axis=1)
        weights = np.maximum(weights, 0.)
        candidate = np.column_stack((weights.sum(axis=1), np.einsum('ij,ijk->ik', weights, settings)))
        quantities = candidate[:, :3]
        admissible &= np.all(quantities <= limits + TOLERANCE, axis=1)
        # Snap roundoff at the bounds while keeping both heat outputs and the
        # shared electrical input on the same operating point and duration.
        fraction = np.divide(limits, quantities, out=np.ones_like(limits), where=quantities > limits).min(axis=1)
        candidate *= fraction[:, None]
        by_priority = np.where(water_first, candidate[:, 2] - best[:, 2], candidate[:, 1] - best[:, 1])
        by_other = np.where(water_first, candidate[:, 1] - best[:, 1], candidate[:, 2] - best[:, 2])
        better = np.zeros_like(admissible)
        for difference in (by_priority, by_other, best[:, 3] - candidate[:, 3], best[:, 0] - candidate[:, 0]):
            better |= admissible & (difference > TOLERANCE)
            admissible &= np.abs(difference) <= TOLERANCE
        best[better] = candidate[better]

    for k in range(powers.shape[1]):
        duration = np.minimum(limits[:, 0], np.min(limits[:, 1:] / powers[:, k, :2], axis=1))
        consider(duration[:, None], powers[:, k:k+1, :])

    # Time weights are duration times the barycentric coordinates of one
    # attainable setting. Bounds on duration and both outputs are linear in
    # those weights. Each optimum is at a vertex of that feasible polytope:
    # a documented node, a clipped edge or the intersection of three bounds.
    faces = sorted({face for cell in pump.interpolation_cells for count in range(2,len(cell)+1)
        for face in combinations(sorted(cell),count)})
    for face in faces:
        settings = powers[:, face, :]
        coefficients = np.concatenate((np.ones((selected.size,1,len(face))),
            np.swapaxes(settings[:, :, :2], 1, 2)), axis=1)
        for active_constraints in combinations(range(3),len(face)):
            consider(_intersection(coefficients, limits, active_constraints), settings)

    hours[selected], outputs['heating'][selected], outputs['dhw'][selected], electricity[selected] = best.T
    return hours, outputs, electricity
