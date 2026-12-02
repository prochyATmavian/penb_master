"""Observe nodal errors without changing the solved physics or source data."""
import copy

import pytest
from fastapi.testclient import TestClient

from backend import penb_hourly as hourly, penb_analytical_checks as analytical
from test_penb_hourly import case


def test_all_analytic_controls_and_gain_splits_match_scalar_heat_balance():
    result=analytical.run()
    assert result['executed_cases']==12 and result['passed_cases']==12
    assert result['all_passed'] and result['hours_per_case']==8760
    assert not result['numerical_limits_are_normative_tolerances']
    assert not result['can_issue'] and not result['full_czech_penb_validated']
    assert result['independently_published_acceptance_cases']==0


def test_nodal_trace_does_not_change_physics_and_exposes_both_control_regimes():
    raw=case('BEST600')
    model=hourly.HourlyZone.model_validate(raw)
    original=hourly.calculate(model)
    # Two days give distinct weather, solar and heating/cooling conditions.
    hours=list(range(72,96))+list(range(4944,4968))
    traced=hourly.calculate(model,trace_hours=hours)
    trace=traced.pop('nodal_trace')
    assert traced==original
    assert len(trace)==48
    assert any(t['hvac_power_w']>0 for t in trace)
    assert any(t['hvac_power_w']<0 for t in trace)
    assert max(t['maximum_node_balance_error_w'] for t in trace)<1e-7
    for t,index in zip(trace,hours):
        assert t['annual_hour_index']==index
        assert t['operative_c']==pytest.approx(original['hourly'][index]['operative_temperature_c'],abs=1e-12)
        assert abs(t['interior_radiation_sum_w'])<1e-8
        assert {s['surface_id'] for s in t['surfaces']}=={s.id for s in model.surfaces}
        for s in t['surfaces']:
            size=2 if next(v for v in model.surfaces if v.id==s['surface_id']).kind=='window' else 5
            assert len(s['node_temperature_c'])==size
            assert len(s['node_balance_residual_w'])==size
            assert len(s['conduction_towards_inside_w'])==size-1


@pytest.mark.parametrize('invalid', [[-1],[8760],[True],[1.0],[0,0],list(range(49)),{0},None])
def test_invalid_trace_selection_rejected_before_solving(invalid,monkeypatch):
    data=hourly.HourlyZone.model_validate(analytical.case_data('opaque','free'))
    def forbidden(*a,**k):raise AssertionError('Must reject before matrix decomposition')
    monkeypatch.setattr(hourly,'lu_factor',forbidden)
    with pytest.raises(ValueError,match='48'):hourly.calculate(data,trace_hours=invalid)


def test_flux_trace_is_sensitive_to_an_independent_link_error(monkeypatch):
    data=hourly.HourlyZone.model_validate(analytical.case_data('opaque','free'))
    original=hourly.trace_hour
    # Deliberately corrupt an input network *only to the independent observer*.
    # Its recomputed balance must catch it even when the matrix itself closes.
    def corrupted(**kwargs):
        changed=copy.deepcopy(kwargs['surfaces'])
        changed[0].resistance_m2k_w*=2
        return original(**dict(kwargs,surfaces=changed))
    monkeypatch.setattr(hourly,'trace_hour',corrupted)
    with pytest.raises(ArithmeticError,match='audit uzlů'):hourly.calculate(data,trace_hours=[0])


def test_scalar_oracle_does_not_use_production_matrix_or_nodal_builder(monkeypatch):
    data=analytical.case_data('window','limited',radiant=True)
    def forbidden(*a,**k):raise AssertionError('Oracle called the production solver')
    monkeypatch.setattr(hourly,'calculate',forbidden)
    monkeypatch.setattr(hourly,'_nodes',forbidden)
    reference=analytical.scalar_reference(data)
    assert len(reference)==8760
    assert max(r['power_w'] for r in reference)==80
    assert min(r['power_w'] for r in reference)==-30


def test_api_trace_selection_and_json_types_preserve_default_response():
    from backend.app import app
    data=analytical.case_data('opaque','ideal',radiant=True)
    client=TestClient(app,base_url='http://127.0.0.1')
    original=client.post('/api/penb/hourly-zone',json=data)
    assert original.status_code==200
    selected=client.post('/api/penb/hourly-zone?trace_hours=0&trace_hours=8759',json=data)
    assert selected.status_code==200,selected.text
    body=selected.json();traces=body.pop('nodal_trace')
    assert [t['annual_hour_index'] for t in traces]==[0,8759]
    assert body==original.json()
    assert client.post('/api/penb/hourly-zone?trace_hours=0&trace_hours=0',json=data).status_code==422
    assert client.post('/api/penb/hourly-zone?trace_hours=-1',json=data).status_code==422
