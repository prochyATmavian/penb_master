import pytest
from backend import penb_vendor_transfer as transfer
from test_epb_building import BASIS


def network(**updates):
    return dict(source_basis=BASIS,outdoor_conductance_w_k=100,ground_conductance_w_k=20,
        indoor_buffer_conductance_w_k=50,buffer_outdoor_conductance_w_k=150,**updates)


def test_proxy_matches_independent_two_resistance_circuit_and_keeps_normative_todo():
    r=transfer.calculate(network())
    # Two resistances in series: 1/50 + 1/150 = 1/37.5 K/W.
    assert r['buffer_conductance_w_k']==pytest.approx(37.5)
    assert r['total_transmission_w_k']==pytest.approx(157.5)
    assert r['reduction_b']==pytest.approx(.75)
    assert not r['normative_acceptance'] and not r['can_issue']
    assert not r['development_blocking'] and r['standard_verification']=='TODO'


@pytest.mark.parametrize('hiu,hue,expected_b',[(50,0,0),(0,50,1),(50,50,.5)])
def test_buffer_endpoints_are_finite_and_total_does_not_double_apply_b(hiu,hue,expected_b):
    c=network();c.update(indoor_buffer_conductance_w_k=hiu,buffer_outdoor_conductance_w_k=hue)
    r=transfer.calculate(c)
    assert r['reduction_b']==expected_b
    assert r['buffer_conductance_w_k']==pytest.approx(hiu*expected_b)
    assert r['total_transmission_w_k']==pytest.approx(120+hiu*expected_b)


@pytest.mark.parametrize('hiu,hue',[(0,0),(-1,1),(float('inf'),1),(1,float('nan'))])
def test_missing_or_nonphysical_network_is_not_replaced_by_a_default_reduction(hiu,hue):
    c=network();c.update(indoor_buffer_conductance_w_k=hiu,buffer_outdoor_conductance_w_k=hue)
    with pytest.raises(ValueError):transfer.calculate(c)


def test_http_proxy_contract_is_explicit_and_does_not_run_or_modify_a_project():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1') as client:
        schema=client.get('/api/penb/schema').json()
        assert not schema['vendor_transfer_proxy']['development_blocking']
        response=client.post('/api/penb/vendor-transfer-proxy',json=network())
        assert response.status_code==200,response.text
        assert response.json()['total_transmission_w_k']==157.5
        invalid=network();invalid['buffer_outdoor_conductance_w_k']=-1
        assert client.post('/api/penb/vendor-transfer-proxy',json=invalid).status_code==422
