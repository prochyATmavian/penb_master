"""Compare only the two declarative blocker inventories independent of order.

Complete records, duplicate multiplicity and every other list/value remain
part of the comparison. This helper never executes a calculation or changes
the archive and does not turn a historical strict-order replay into PASS.
"""
from copy import deepcopy
import json


PATHS = (('blockers',), ('method_review', 'blockers'))


def compare_readiness(saved, current, compare_tree):
    prior, fresh = deepcopy(saved), deepcopy(current)
    changes = []
    for path in PATHS:
        left, right = prior, fresh
        for key in path:
            left, right = left[key], right[key]
        if not isinstance(left, list) or not isinstance(right, list) or any(
                not isinstance(row, dict) for row in left+right):
            raise ValueError('Readiness blocker inventories must be lists of complete records.')
        def canonical(row):
            return json.dumps(row, ensure_ascii=False, sort_keys=True,
                allow_nan=False, separators=(',', ':'))
        old, new = sorted(map(canonical, left)), sorted(map(canonical, right))
        if old != new:
            raise ValueError('Recomputed blocker records or duplicate multiplicity differ: '+'.'.join(path))
        if left != right:
            changes.append(dict(path='.'.join(path), records=len(left)))
        left.sort(key=canonical)
        right.sort(key=canonical)
    compare_tree(prior, fresh, 'pipeline_readiness')
    return dict(all_complete_blocker_records_and_multiplicities_equal=True,
        other_readiness_fields_compared_without_normalisation=True,
        blocker_order_differences=changes)
