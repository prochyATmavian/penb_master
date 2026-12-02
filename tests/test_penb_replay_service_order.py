from types import SimpleNamespace
import pytest
from scripts.replay_penb_assessment import service_zones_in_physical_order
from backend.penb_recovery_binding import digest

def test_restores_frozen_reduction_order_without_changing_values_or_hashes():
    original={'zones':{'z':{'value':1.},'a':{'value':1.},'b':{'value':1e16}},'other':[1,2]}
    serialized={'zones':dict(sorted(original['zones'].items())),'other':[1,2]}
    physical=SimpleNamespace(zones=[SimpleNamespace(id=x)for x in original['zones']])
    restored=service_zones_in_physical_order(serialized,physical)
    assert list(restored['zones'])==list(original['zones'])
    assert restored==original and digest(restored)==digest(serialized)
    assert list(serialized['zones'])==['a','b','z']
    assert all(restored['zones'][key] is serialized['zones'][key]for key in restored['zones'])
    assert sum(row['value']for row in restored['zones'].values())==sum(row['value']for row in original['zones'].values())
    assert sum(row['value']for row in serialized['zones'].values())!=sum(row['value']for row in original['zones'].values())

@pytest.mark.parametrize('ids',[['a'],['a','b','foreign'],['a','a','b']])
def test_rejects_missing_foreign_or_duplicate_frozen_zone_ids(ids):
    services={'zones':{'a':{},'b':{}}}
    with pytest.raises(ValueError,match='Service zones differ'):
        service_zones_in_physical_order(services,SimpleNamespace(zones=[SimpleNamespace(id=x)for x in ids]))
