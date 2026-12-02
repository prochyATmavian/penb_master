"""Proposed source/purpose/mean-time contract tests; no thermal annual run."""
from copy import deepcopy
from fractions import Fraction as F
import pytest
from pydantic import ValidationError
from backend import penb_seasonal_gas as gas, penb_systems, penb_verification_scope
from backend.penb_assessment_models import Assessment
from test_penb_seasonal_gas_acceptance import bound_case, BASIS


def evidence(purpose, operation='continuous'):
    return gas.ReferenceHeatingEvidence(method=gas.REFERENCE_METHOD, purpose=purpose,
        source_basis=BASIS, distribution_boundary='inside_system_boundary',
        distribution_boundary_basis=BASIS,
        pump_base_definition='same_documented_unregulated_equivalent_operating_mean_as_actual',
        unregulated_equivalent_operating_mean_pump_w=10./.83,
        pump_base_source_basis=BASIS, same_hydraulic_base_basis=BASIS,
        actual_control_factor=.83, actual_control_source_basis=BASIS,
        regulation_power_w=2., other_power_w=3., regulation_and_other_source_basis=BASIS,
        operating_fraction=([1.,.25,.5] if purpose=='classification' else [.5,1.,.25])+[0.]*8757,
        operation=operation, operating_time_source_basis=BASIS)


def reference_case(cfg, compiled, actual_thermal, purpose):
    thermal=deepcopy(actual_thermal);z=next(iter(cfg.zones))
    demands=[.72864,0.,1.45728] if purpose=='classification' else [0.,.72864,0.]
    for row,q in zip(thermal['hourly'][:3],demands):row['zones'][z]['power_w']=q*1000
    result=penb_systems.calculate(thermal,compiled['services'],cfg,
        reference=True,reference_purpose=purpose)
    return dict(thermal=thermal,systems=result)


@pytest.mark.parametrize('operation',['continuous','when_service_demand'])
def test_own_reference_roles_have_independent_Q_time_and_once_only_mean(operation):
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={p:evidence(p,operation) for p in ['classification','requirement']}
    expected_power=F(54,100)*F(10)/F(83,100)+F(2)+F(3)
    for purpose,mask,times,fuel in [
        ('classification',[1,0,1],[F(1),F(1,4),F(1,2)],F(3)),
        ('requirement',[0,1,0],[F(1,2),F(1),F(1,4)],F(1))]:
        case=reference_case(cfg,compiled,thermal,purpose)
        proof=gas.verify_reference(cfg,case['thermal'],case['systems'],purpose=purpose)
        active=[1,1,1] if operation=='continuous' else mask
        hourly=[expected_power*t*m/1000 for t,m in zip(times,active)]
        assert proof['status']=='accepted_bounded_component'
        assert proof['role']==purpose+'_reference'
        assert proof['fuel_LHV_kwh']==pytest.approx(float(fuel))
        assert proof['auxiliary_electricity_kwh']==pytest.approx(float(sum(hourly)))
        assert proof['operating_hours']==float(sum(t*m for t,m in zip(times,active)))
        rows=case['systems']['hourly'];assert len(rows)==8760
        for row,q,e in zip(rows[:3],[1,0,2] if purpose=='classification' else [0,1,0],hourly):
            assert row['heating_kwh']==pytest.approx(float(F(q)+e))
        assert not proof['actual_receipt_inherited'] and not proof['can_issue']


def test_H_only_systems_can_be_positive_while_whole_building_acceptance_stays_false():
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={'classification':evidence('classification')}
    cases=dict(actual=dict(thermal=thermal,systems=actual),
        reference=reference_case(cfg,compiled,thermal,'classification'))
    report=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    rows={r['id']:r for r in report['components']}
    assert rows['systems']['status']=='verified_component_for_declared_scope'
    assert 'systems_reference_requirement_heating' not in rows
    assert not report['calculation_methods_accepted'] and not report['can_issue']
    cases['reference_requirement']=cases['reference']
    pending=gas.review(cfg,cases)
    assert pending['references']['requirement']['status']=='input_context_missing'
    assert pending['combined']['status']=='method_evidence_missing'


def test_purpose_key_mismatch_and_unknown_purpose_never_inherit_actual_or_other_reference():
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={'classification':evidence('classification')}
    raw=cfg.model_dump(mode='json')
    raw['reference_heating_evidence']['classification']['purpose']='requirement'
    with pytest.raises(ValidationError,match='účelu'):Assessment.model_validate(raw)
    with pytest.raises(ValueError,match='účel'):gas.reference_input(cfg,None)
    assert gas.reference_input(cfg,'requirement')==(None,None)


def test_mean_base_control_and_unspecified_regulation_inheritance_are_checked():
    cfg,compiled,thermal,actual=bound_case()
    for key,value in [('unregulated_equivalent_operating_mean_pump_w',10.),
        ('actual_control_factor',.54),('regulation_power_w',3.),('other_power_w',4.)]:
        cfg.reference_heating_evidence={'classification':evidence('classification').model_copy(update={key:value})}
        with pytest.raises(ValueError,match='aritmetikou'):gas.reference_input(cfg,'classification')
    cfg.reference_heating_evidence={'classification':evidence('classification')}
    cfg.heating.auxiliary_input.pump_power_basis='unregulated_rated'
    with pytest.raises(ValueError,match='jmenovitého'):gas.reference_input(cfg,'classification')


def test_reference_mean_basis_cannot_bind_an_unused_generator_or_arbitrary_control_factor():
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={'classification':evidence('classification')}
    cfg.heating_supply=object()
    with pytest.raises(ValueError,match='souhrnné větvi'):
        gas.reference_input(cfg,'classification')
    cfg.heating_supply=None
    cfg.reference_heating_evidence['classification'].actual_control_factor=.2
    cfg.heating.auxiliary_input.pump_control_factor=.2
    with pytest.raises(ValueError,match='A.31'):
        gas.reference_input(cfg,'classification')


def test_outside_boundary_missing_temporal_and_invalid_series_are_precise_failures():
    cfg,compiled,thermal,actual=bound_case();raw=evidence('classification').model_dump(mode='json')
    for key,value in [('distribution_boundary','outside_system_boundary'),('operating_fraction',[float('nan')])]:
        changed=dict(raw);changed[key]=value
        with pytest.raises(ValidationError):gas.ReferenceHeatingEvidence.model_validate(changed)
    del raw['operating_time_source_basis']
    with pytest.raises(ValidationError,match='operating_time_source_basis'):
        gas.ReferenceHeatingEvidence.model_validate(raw)
    cfg.reference_heating_evidence={'classification':evidence('classification').model_copy(update=dict(operating_fraction=[1.,1.]))}
    with pytest.raises(ValueError,match='délce'):reference_case(cfg,compiled,thermal,'classification')


def test_ref_result_tampering_wrong_binding_and_actual_receipt_do_not_promote():
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={'classification':evidence('classification')}
    case=reference_case(cfg,compiled,thermal,'classification')
    corrupt=deepcopy(case['systems']);corrupt['hourly'][0]['heating_kwh']+=.1
    corrupt['accepted_bounded_component']=True
    with pytest.raises(ValueError,match='aritmetikou'):
        gas.verify_reference(cfg,case['thermal'],corrupt,purpose='classification')
    corrupt=deepcopy(case['systems']);corrupt['reference_heating_input_audit']['purpose']='requirement'
    with pytest.raises(ValueError,match='účel'):
        gas.verify_reference(cfg,case['thermal'],corrupt,purpose='classification')
    with pytest.raises(ValueError,match='účel'):
        gas.verify_reference(cfg,case['thermal'],actual,purpose='classification')


def test_reference_proof_does_not_require_or_copy_actual_acceptance_receipt():
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={'classification':evidence('classification')}
    case=reference_case(cfg,compiled,thermal,'classification')
    actual['hourly'][0]['heating_kwh']+=.1
    review=gas.review(cfg,dict(actual=dict(thermal=thermal,systems=actual),reference=case))
    assert review['actual']['status']=='method_evidence_missing'
    assert review['references']['classification']['status']=='verified_component_for_declared_scope'
    assert review['combined']['status']=='method_evidence_missing'


def test_None_reference_input_preserves_numeric_payload_with_explicit_fan_purpose_metadata():
    cfg,compiled,thermal,actual=bound_case()
    assert cfg.reference_heating_evidence is None
    a=penb_systems.calculate(thermal,compiled['services'],cfg,reference=True)
    b=penb_systems.calculate(thermal,compiled['services'],cfg,reference=True,reference_purpose='classification')
    # New VZT audit discloses the caller's supplied purpose even when flow is
    # zero. This single metadata field may differ; every other field, all
    # hourly data and all arithmetic outputs must remain exactly identical.
    assert set(a['reference_ventilation_fan_audit'])==set(b['reference_ventilation_fan_audit'])
    normalized=deepcopy(b)
    for zid, audit in a['reference_ventilation_fan_audit'].items():
        assert audit['purpose'] is None
        assert b['reference_ventilation_fan_audit'][zid]['purpose']=='classification'
        normalized['reference_ventilation_fan_audit'][zid]['purpose']=None
    assert a==normalized and 'reference_heating_input_audit' not in a
    assert 'reference_heating_evidence' not in cfg.model_dump(mode='json')
