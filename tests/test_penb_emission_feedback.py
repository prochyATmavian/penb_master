"""Real native M2 + real service books: feedback and new pump operating hours.

The independent analytic circuit is not a building or vendor calibration.
Neither the thermal solver nor the service kernel is replaced by a stub.
"""
from copy import deepcopy
import math

import pytest

from backend import penb_emission_main as main
from backend.penb_assessment_calc import coupled_systems
from backend.penb_assessment_models import Generator, ZoneUse
from backend.models import Document, Room
from penb_examples import candidate
from test_penb_emission_m2 import request, BASIS
from test_penb_assessment import service_fixture


def fixture(*,outdoor=0.,embedded=.4,recovery=.5,pump_w=0.):
    physical=request().physical
    for h in physical.zones[0].hours:
        h.temperature_c=outdoor
    cfg=candidate(Document(id='analytic-feedback',name='SYNTHETIC heat-port feedback witness',
        rooms=[Room(id='Z1',name='Source-controlled analytic circuit',polygon=[(0,0),(5,0),(5,4),(0,4)])]))
    cfg.zones['Z1']=ZoneUse(profile_id='Obyt2',heating_convective_fraction=1.,hvac_gain_fraction_basis=BASIS)
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.9,distribution_efficiency=.8,
        emission_efficiency=1.,auxiliary_active_w=pump_w,recoverable_distribution_fraction=recovery)
    cfg.hot_water.enabled=False
    source=request().emission
    corrections=source.corrections.model_copy(update={'embedded_k':embedded})
    cfg.heating_emission=main.HeatingEmission(method=main.METHOD,source_basis=BASIS,zone_id='Z1',
        period_id='analytic-standard-year',corrections=corrections,nominal_useful_output_kw=1.,
        convective_fraction=1.,convective_fraction_basis=BASIS,auxiliary_absence_basis=BASIS,
        reference_policy=main.REFERENCE_POLICY,reference_policy_basis=BASIS)
    _,services,_=service_fixture()
    services['zones']={'Z1':services['zones']['z']}
    return physical,cfg,services


def test_real_paired_recoverable_feedback_conserves_emitter_distribution_and_room_ports():
    physical,cfg,services=fixture()
    before=physical.model_dump_json()
    result=coupled_systems(physical,services,cfg)
    assert physical.model_dump_json()==before
    assert result['recoverable_loss_iterations']>1
    pair=result['heating_emission_pair'];audit=result['systems']['heating_emission_audit']
    required=audit['required_emission_input_kwh']
    added=math.fsum(result['applied_recoveries_kwh']['Z1'])
    assert added>0
    # Independent steady reduction: H(Top)=100/13 W/K; gains enter air in
    # the same way as the all-convective heater.  G=Qem*(1/.8-1)*.5.
    contraction=(1/.8-1)*.5*(1+.4/21.3)
    expected_required=(100/13*21.7*8.760)/(1+contraction)
    # A-posteriori bound from the unchanged fixed-point criterion, rather
    # than an invented annual kWh/vendor acceptance tolerance.
    residual=result['maximum_recoverable_iteration_difference_kwh']
    bound=8760*residual*(1+.4/21.3)/(1-contraction)+1e-7
    assert abs(required-expected_required)<=bound
    assert result['systems']['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(required/.8/.9,abs=1e-8)
    recovered=result['systems']['recoverable_zone_kwh']['Z1']
    for i,row in enumerate(result['systems']['hourly']):
        assert recovered[i]==pytest.approx(row['heating_emission_input_kwh']*(1/.8-1)*.5,abs=1e-14)
    original=pair['physical_inputs']['original']['zones'][0]['hours']
    adjusted=pair['physical_inputs']['adjusted']['zones'][0]['hours']
    for i,(a,b) in enumerate(zip(original,adjusted)):
        x,y=deepcopy(a),deepcopy(b)
        assert y.pop('heating_setpoint_c')-x.pop('heating_setpoint_c')==pytest.approx(1.3)
        assert x==y
        assert a['internal_gains_w']==pytest.approx(result['applied_recoveries_kwh']['Z1'][(i-744)%8760]*1000)
    assert audit['emission_loss_added_as_room_gain'] is False


def test_real_pump_runtime_uses_emission_input_when_original_room_need_is_zero():
    physical,cfg,services=fixture(outdoor=21.,embedded=0.,recovery=0.,pump_w=30.)
    result=coupled_systems(physical,services,cfg)
    s=result['systems'];audit=s['heating_emission_audit']
    assert result['thermal']['annual_heating_need_kwh']==0
    # With zero original load, the1.3K actual control increment still demands
    # H*(21.3-21)=30/13 W.  This must turn on the real distribution pump.
    expected=30/13*8.760
    assert audit['required_emission_input_kwh']==pytest.approx(expected,abs=1e-7)
    assert s['auxiliary_by_end_use_kwh']['heating']==pytest.approx(30*8.760,abs=1e-8)
    assert s['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(expected/.8/.9,abs=1e-7)
    assert all(h['heating_original_M2_output_kwh']==0 for h in s['hourly'])
    assert all(h['heating_emission_input_kwh']>0 for h in s['hourly'])
