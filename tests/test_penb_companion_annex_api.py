"""Independent source-component heat balance through the actual HTTP router.

Authored product operands, not a copied norm example or vendor calibration.
"""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend import penb_local_generation15316 as local
from scripts.penb_six_methods_test_api import app
from test_penb_local_generator_interval15316 import interval,profile,minimum,BASIS


def authored_component_case():
    p=profile(control='modulating',burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,
        standby_auxiliary_kw=0.,useful_auxiliary_heat_fraction=0.)
    p['method']=local.PROFILE_METHOD_TR
    p['formula_policy']['modulation_losses']='component_losses_at_current_input_TR_B3'
    p['loss_factors'].update(envelope_loss_percent=10.,envelope_location_factor=1.,pilot_loss_percent=0.)
    # At 10kW, 20K: qflow*.34*20 = 500W. Flow is an independent operand.
    p['loss_factors']['ventilation'].update(mode='interlocked',
        specific_flow_m3_h_per_kw=500./(.34*20.*10.))
    p['minimum']=minimum(fuel_input_kw=5.,chimney_loss_on_percent=25.,
        burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,minimum_ventilation_flow_fraction=.4)
    return interval(profile=p,required_useful_heat_kwh=4.4625)


def test_source_component_witness_reaches_HTTP_without_interpolating_total_loss_fraction():
    payload=authored_component_case();before=deepcopy(payload)
    response=TestClient(app).post('/api/penb/extended-methods/calculate',
        json=dict(operation='local_generator_interval',payload=payload))
    assert response.status_code==200,response.text
    out=response.json();p=out['ports']
    # Independent balance at 7.5kW: 7.5 - 7.5*.225 - 1 - .5*.7.
    expected_useful=7.5-1.6875-1.-.35
    assert expected_useful==pytest.approx(4.4625,abs=1e-14)
    assert out['average_fuel_input_kw']==pytest.approx(7.5,abs=1e-9)
    assert p['fuel_input_kwh']==pytest.approx(7.5,abs=1e-9)
    assert p['thermal_loss_kwh']==pytest.approx(3.0375,abs=1e-9)
    assert p['useful_heat_delivered_kwh']==pytest.approx(expected_useful,abs=1e-12)
    assert abs(p['energy_balance_residual_kwh'])<1e-9
    assert payload==before
    assert not out['whole_PENB_accepted'] and not out['can_issue']


@pytest.mark.parametrize('change',['missing_minimum_flow','mismatched_policy'])
def test_companion_method_rejects_implicit_flow_and_silent_old_policy(change):
    payload=authored_component_case()
    if change=='missing_minimum_flow':payload['profile']['minimum'].pop('minimum_ventilation_flow_fraction')
    else:payload['profile']['formula_policy']['modulation_losses']='total_corrected_ON_endpoints'
    response=TestClient(app).post('/api/penb/extended-methods/calculate',
        json=dict(operation='local_generator_interval',payload=payload))
    assert response.status_code==422,response.text
