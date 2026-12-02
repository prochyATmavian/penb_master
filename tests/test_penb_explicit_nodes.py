"""Actual floor resistance network, degeneracies and independent steady U."""
import pytest
from backend import penb_hourly as h
from test_penb_hourly import case
from test_epb_building import BASIS


def test_explicit_network_preserves_resistance_and_capacity_without_hidden_fit():
    raw=case()['surfaces'][0]
    conductance=[.04,30.,30.,60.]
    raw.update(resistance_m2k_w=sum(1/v for v in conductance),
        nodal_conductance=dict(conductances_w_m2k=conductance,source_basis=BASIS))
    s=h.HourlySurface.model_validate(raw)
    capacity,actual=h._nodes(s)
    assert actual.tolist()==conductance
    assert capacity.sum()==pytest.approx(s.capacity_j_m2k)
    assert 1/sum(1/v for v in actual)==pytest.approx(1/s.resistance_m2k_w)
    raw['resistance_m2k_w']=2
    with pytest.raises(ValueError,match='Odpor'):h.HourlySurface.model_validate(raw)


@pytest.mark.parametrize('values',[[0,1,1,1],[-1,1,1,1],[float('nan'),1,1,1],[1,2,3]])
def test_invalid_node_network_is_rejected(values):
    with pytest.raises(ValueError):h.NodalConductance(conductances_w_m2k=values,source_basis=BASIS)
