"""Printed38a: temperature equality does not change actual air/water flow."""
import pytest
from backend import penb_active_recirculation_main as main
from backend.penb_detailed_heat_recovery import FrostProtection
from test_penb_ahu_recirculation import request
from test_penb_detailed_ahu_core import BASIS


def test_equal_temperature_frost_core_preserves_minimum_flow_water_and_heat():
    value=request(preheated_outdoor_temperature_c=10.,
        operating_sensible_recovery_effectiveness=1.,
        actual_after_recovery=dict(temperature_c=20.,humidity_ratio_kg_kg=.002))
    frost=FrostProtection.model_validate(dict(method='DIRECT',source_basis=BASIS,
        minimum_exhaust_leaving_temperature_c=0.,direct_lower_outdoor_limit_c=-12.,
        direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.2,
        direct_effectiveness_at_minus7=.4))
    mix,book=main.frost_mixture(frost,value,k=0,outdoor_c=10.,total=100.,eta=1.,operation=1.)
    # Printed38a selects .25, independently of the equal20C temperatures.
    assert mix['actual_outdoor_fraction']==.25
    assert book['actual_core_supply_and_extract_m3_h']==25.
    assert book['actual_recirculated_flow_m3_h']==75.
    assert mix['attained_mixture_humidity_ratio_kg_kg']==pytest.approx(.005,abs=1e-15)
    assert book['recovered_sensible77_kwh']==pytest.approx(1.204*.000279*25.*10.)
    assert book['recirculated_sensible79_kwh']==pytest.approx(1.204*.000279*75.*10.)
    assert book['actual_electricity90_kwh']==0.
    assert not mix['requirements']
    assert abs(mix['water_balance_residual_kg_h'])<1e-12
