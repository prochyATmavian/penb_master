"""All printed cells jointly compatible is not a recovered original project."""
import pytest
from backend.penb_discrepancy_review import run,interval
from backend.penb_normative import CZ_NREN


def test_joint_witness_is_strictly_inside_printed_intervals_and_never_used_as_input():
    import json
    from backend.penb_discrepancy_review import DATA
    r=run();assert r['simultaneous_rounding_feasible'] and r['rounding_boundaries_excluded']
    data=json.loads((DATA/'trnava-input.json').read_text());target=json.loads((DATA/'trnava-expected.json').read_text())
    witness=r['feasibility_witness_not_original_data']
    for carrier,uses in data['supplied_annual_ledger_mwh'].items():
        for use,value in uses.items():
            lo,hi=interval(value);n=witness[carrier][use]
            assert lo<n<hi if lo<hi else n==lo
    for kind,weights in [('delivered',dict.fromkeys(witness,1)),('primary',CZ_NREN)]:
        for use,value in target[kind+'_by_use'].items():
            n=sum(weights[c]*row[use] for c,row in witness.items());lo,hi=interval(value)
            assert lo<n<hi
        n=sum(weights[c]*sum(row.values()) for c,row in witness.items());lo,hi=interval(target[kind+'_total'])
        assert lo<n<hi
    assert r['strict_mismatches_preserved'] and not r['causal_rounding_proven'] and not r['witness_used_in_energy_engine']
