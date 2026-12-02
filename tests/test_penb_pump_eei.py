"""The EU reference expression takes watts, not EN's surrounding kW variable."""
import math
import pytest
from backend.penb_distribution import Pump,Hour,Circuit,calculate
from test_penb_distribution import circuit,BASIS


def test_wet_rotor_eei_uses_watts_and_propagates_to_circuit_without_double_conversion():
    raw=circuit().model_dump(mode='json');p=raw['pump']
    p.update(design_flow_m3_h=1.2,design_pressure_kpa=30,design_electric_kw=None,
        eei_estimation=dict(method='EN15316-3:2017-wet-rotor-EEI',source_basis=BASIS,energy_efficiency_index=.2))
    c=Circuit.model_validate(raw);r=calculate(Hour(circuit=c,emitter_input_kwh=1,zone_air_c={'z':20}))
    pref=17+17*(1-math.exp(-3));rated=pref/1000*.8
    assert c.pump.design_electric_kw==pytest.approx(rated)
    assert r['pump_calculation']['hydraulic_power_w']==pytest.approx(10)
    assert r['pump_calculation']['reference_power_w']==pytest.approx(pref)
    assert r['auxiliary_electricity_kwh']==pytest.approx(rated*(.9*.05/1.2+.1))
    p['design_electric_kw']=.04
    with pytest.raises(ValueError,match='odporuje'):Pump.model_validate(p)
    p.update(design_electric_kw=None,design_pressure_kpa=.001)
    with pytest.raises(ValueError,match='1 až 2500'):Pump.model_validate(p)
