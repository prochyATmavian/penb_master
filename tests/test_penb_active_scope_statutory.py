"""Source-specific CHP statutory accounts and bounded active method guards.

The physical source uses a real native fixture; changed declarations,
resource books and unsupported scopes must fail without vendor fitting.
"""
from copy import deepcopy
import pytest
from test_penb_active_scope import load_main
from backend import penb_active_systems,penb_pipeline_sources
from backend import penb_active_scope as candidate


@pytest.fixture(scope='module')
def case():
    cfg,compiled,cases,doc,index,files=load_main()
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    proof=candidate.binding.evaluate(cfg,compiled,cases['actual'])
    assert proof['verified'],proof
    return cfg,compiled,cases,doc,index,files,active,proof


def test_current_same_hour_NET_energy_criterion_and_statutory_ownuse_identity(case):
    *_,active,proof=case
    review=candidate._chp_selected_statutory_rule(active,'actual',case[2]['actual'],proof)
    assert review['verified'],review
    assert review['criterion_is_not_a_Czech_default']
    assert review['same_hour_NET_energy_criterion_recomputed']
    assert review['statutory_delivered_to_primary_identity_recomputed']
    assert review['used_output_hours']+review['unused_no_resource_hours']==8760
    assert review['maximum_criterion_roundoff']<1e-14
    assert review['maximum_statutory_identity_roundoff_kwh']<1e-10
    assert not review['whole_PENB_accepted'] and not review['can_issue']


@pytest.mark.parametrize('change,reason',[
    ('criterion','unreviewed_on_site_CHP_allocation_criterion'),
    ('fractions','declared_CHP_fractions_do_not_match_current_same_hour_NET_output_energy_criterion'),
    ('auxiliary','declared_CHP_product_and_indexed_auxiliary_boundaries_differ'),
    ('delivered_rule','unreviewed_Czech_statutory_delivered_rule'),
    ('standby','positive_zero_output_CHP_standby_needs_its_own_source_criterion_proof')])
def test_unselected_or_wrong_source_operands_are_not_approved(case,change,reason):
    active=case[-2].model_copy(deep=True);calculated=deepcopy(case[2]['actual']);policy=active.chp_national['actual']
    if change=='criterion':policy.allocation_criterion='arbitrary_user_selected_half_or_other_criterion'
    elif change=='fractions':policy.a_W=.5;policy.a_Q=.5
    elif change=='auxiliary':policy.generator_auxiliary_boundary='NET_production_internal_aux_already_counted_only_terminal_deficit_is_external'
    elif change=='delivered_rule':policy.national_delivered_rule='allocated_unique_carrier_inputs_excluding_export_production_resources'
    else:
        physical=calculated['systems']['CHP_annual_physical']['series']
        physical['useful_heat_output_kwh'][0]=physical['usable_NET_electricity_kwh'][0]=0.
        physical['fuel_input_lhv_kwh'][0]=1.
    review=candidate._chp_selected_statutory_rule(active,'actual',calculated,case[-1])
    assert not review['verified'] and reason in review['reasons']


@pytest.mark.parametrize('change,match',[
    ('DEL','same-hour own-generated'),('outside','excluded production'),('StepB','optional StepB')])
def test_criterion_does_not_approve_a_changed_statutory_energy_book(case,change,match):
    calculated=deepcopy(case[2]['actual']);account=calculated['systems']['CHP_national_accounting']
    if change=='DEL':account['delivered_carrier_end_use_series_kwh']['electricity']['lighting'][0]+=.001
    elif change=='outside':account['series']['excluded_CHP_fuel_lhv_kwh'][0]+=.001
    else:account['series']['nonrenewable_primary_kwh'][0]+=.001
    with pytest.raises(ValueError,match=match):candidate._chp_selected_statutory_rule(case[-2],'actual',calculated,case[-1])


def test_real_method_overlay_only_replaces_blanket_default_gate_for_the_selected_rule(case):
    cfg,compiled,cases,doc,index,files,active,proof=case
    with penb_pipeline_sources.restore(index,files):
        result=candidate.report(cfg,compiled,system_cases=cases,source_document=doc)
    rows={r['id']:r for r in result['components']}
    assert rows['CHP_Czech_allocation_choice_actual']['status']==candidate.PASS
    assert rows['humidity']['status'] not in candidate.ACCEPTED
    assert rows['systems']['status'] not in candidate.ACCEPTED
    assert 'humidity' in rows['systems']['reason']
    assert 'CHP_Czech_allocation_choice_actual' not in rows['systems']['reason']
    assert not result['can_issue']


def test_gaps_passes_optional_report_arguments_by_keyword(case,monkeypatch):
    cfg,compiled,cases,doc,index,files,active,proof=case
    called=[]
    original=candidate.report
    def only_two_positional(configuration,compiled,**kwargs):
        called.append(kwargs)
        return original(configuration,compiled,**kwargs)
    monkeypatch.setattr(candidate,'report',only_two_positional)
    with penb_pipeline_sources.restore(index,files):
        gaps=candidate.gaps(cfg,compiled,system_cases=cases,source_document=doc)
    assert called and called[0]['system_cases'] is cases
    assert called[0]['source_document'] is doc
    assert 'CHP_Czech_allocation_choice_actual' not in {r['id'] for r in gaps}
    assert 'humidity' in {r['id'] for r in gaps}


@pytest.mark.parametrize('gain',[.5,-.5])
def test_nonzero_direct_AHU_gain_port_requires_its_separate_document_attribution(gain):
    from types import SimpleNamespace
    z=SimpleNamespace(zone_id='Z1',additional_room_convective_gain_w=[0.]*8760)
    active=SimpleNamespace(ahu={'actual':SimpleNamespace(zones=[z])})
    assert candidate._unattributed_direct_AHU_gain_ports(active)==[]
    z.additional_room_convective_gain_w[0]=gain
    assert candidate._unattributed_direct_AHU_gain_ports(active)==['actual:Z1']
    z.additional_room_convective_gain_w[1]=-gain
    assert sum(z.additional_room_convective_gain_w)==0.
    assert candidate._unattributed_direct_AHU_gain_ports(active)==['actual:Z1']
