"""Independent case-readiness aggregator guards, not a whole-PENB norm PASS.

The positive aggregate fixture deliberately stubs method inventory, section E
and service feedback with labelled aggregation operands. Its geometry/config/EVP witness and
reference constructions are real typed compiler products, and its hourly
ledgers are labelled fabricated aggregation operands. It executes no annual
solver and cannot establish the pending real source-HTTP D0 acceptance.
"""
from copy import deepcopy
import hashlib

import pytest

from backend import penb_completion as completion
from backend import penb_section_e_acceptance as section_e
from backend import penb_assessment_calc as calc
from backend import penb_verification_scope as scope
from backend import penb_active_scope as current_scope
from backend import penb_reference_area_binding as evp
from backend import penb_reference_calculation as refs
from backend.penb_requirements import Route
from test_penb_reference_area_binding import original_case, BASIS
from test_penb_lighting_acceptance import raw_case


def physical_sha(case):
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def fabricated_aggregate_case(case):
    """8760 prescribed zero-load rows; this is explicitly not a solver run."""
    uses={use:0. for use in ('heating','cooling','ventilation','humidity','dhw','lighting')}
    return dict(physical_input=case,
        thermal=dict(input_sha256=physical_sha(case),
            zones=[dict(id=zone.id,annual_heating_need_kwh=0.) for zone in case.zones],
            hourly=[dict(zones={z.id:dict(power_w=0., air_temperature_c=20.,
                radiant_temperature_c=20., operative_temperature_c=20.) for z in case.zones}) for _ in range(8760)]),
        systems=dict(hourly=[dict(hour_of_year=i+1, delivered_kwh=0., nonrenewable_primary_kwh=0.) for i in range(8760)],
            carriers={'natural_gas':0., 'electricity':0.},
            end_uses=uses,
            auxiliary_by_end_use_kwh={'heating':0.,'dhw':0.},
            reference_primary_accounting_kwh=dict(uses,auxiliary=0.),
            zones={zone.id:dict(residential=True,cooling_kwh=0.) for zone in case.zones},
            carrier_end_uses_kwh={'natural_gas':{'heating':0.},'electricity':{'heating':0.}},
            monthly=[dict(month=i+1,delivered_kwh=0.,nonrenewable_primary_kwh=0.,carriers={},end_uses={},carrier_end_uses_kwh={})
                for i in range(12)],
            annual_delivered_kwh=0.,annual_nonrenewable_primary_kwh=0.,annual_primary_before_export_kwh=0.,
            export_credit_kwh=0.,primary_carrier_end_uses_kwh={}))


@pytest.fixture
def aggregate(original_case, monkeypatch):
    doc, cfg, compiled, source = deepcopy(original_case)
    from test_penb_reference_area_binding import RAW
    source.write_bytes(RAW)
    cfg.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=BASIS, purpose='new_building_from_2022', exemptions_claimed=False)
    compiled['configuration_sha256'] = evp.digest(cfg.model_dump(mode='json'))
    compiled['energy_reference_area_binding'] = evp.observe(doc, compiled, cfg)
    assert compiled['energy_reference_area_binding']['energy_reference_area_verified']
    compiled['energy_reference_area_verified'] = True
    compiled['input_review'] = {'calculation':{'ready_for_working_preview':True}}
    reference = refs.build_references(compiled, cfg, requirement_regime='nzeb_2022')
    cases = {'actual':fabricated_aggregate_case(compiled['actual'])}
    bindings = {}
    for purpose, key in [('classification','reference'),('requirement','reference_requirement')]:
        row = reference[purpose]
        cases[key] = fabricated_aggregate_case(row['case'])
        bindings[purpose] = dict(purpose=purpose, case_key=key,
            thermal_input_sha256=row['thermal_input_sha256'],
            thermal_result_input_sha256=cases[key]['thermal']['input_sha256'],
            parameters=row['audit']['parameters'], audit=row['audit'],
            nonrenewable_primary_reference_kwh=0.)
    calculated = dict(cases=cases, reference_plan=calc.reference_plan(compiled, cfg),
        reference_calculations=bindings)
    area=compiled['energy_reference_area_m2']
    envelope_actual=calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    envelopes={purpose:calc.envelope_indicator(compiled,row['case'],configuration=cfg,
        reference_u=row['limits'],reference_bridge_delta_u=row['audit']['parameters']['thermal_bridge_delta_u_w_m2k'])
        for purpose,row in reference.items()}
    actual_u=envelope_actual['mean_u_w_m2k']
    classification_u=envelopes['classification']['mean_u_w_m2k']
    calculated.update(energy_reference_area_m2=area,envelope_actual=envelope_actual,
        envelope_elements=deepcopy(compiled['envelope']),
        reference_value_audit=deepcopy(reference['classification']['audit']['reference_value_audit']),
        envelope_reference=deepcopy(envelopes['classification']),indicators={'actual':calc.classification(
            cases['actual']['systems'],cases['reference']['systems'],area,
            reference_primary=0.,mean_u_actual=actual_u,mean_u_reference=classification_u)})
    calculated.update(envelope_references_by_purpose=envelopes,
        requirement_indicators=dict(nonrenewable_primary=dict(actual=0.,reference=0.),
            delivered=dict(actual=0.,reference=0.),mean_u=dict(actual=actual_u,reference=envelopes['requirement']['mean_u_w_m2k'])))
    protocol = dict(sections=[dict(id=x, data_available=x!='K', reason=None,
        calculation_validated=False) for x in 'ABCDEFGHIJK'],
        signature_block=dict(specialist='', authorization_number='', signature=''))
    ids = set(completion.BASE_COMPONENTS) | {'reference_internal_aggregate_requirement', 'systems_reference_requirement_heating'}
    reviewed = dict(physical={'physical_input_known':True}, components=[dict(id=id_,
        applicability='present', status='verified_component_for_declared_scope', reason='TEST AGGREGATOR METHOD ROW ONLY') for id_ in sorted(ids)])
    gaps = [dict(id='enex', scope='integration', status='deferred', development_blocking=False,
        reason='User deferred ENEX XSD/import; not a calculation or document readiness requirement.')]
    # Mock the actual orchestration boundary, not a private closed evaluator.
    # The separately pinned legacy-preservation dependency must remain real
    # in its own tests; synthetic approved rows must never enter that proof.
    monkeypatch.setattr(current_scope, 'report', lambda *args, **kwargs:deepcopy(reviewed))
    monkeypatch.setattr(current_scope, 'gaps', lambda *args, **kwargs:deepcopy(gaps))
    # Explicit aggregation-only stub: independent real section-E annual tests
    # live with its evaluator; these zero-load rows are not a thermal solve.
    def aggregate_section_E_only(case,attribution,*,configuration,compiled):
        assert configuration is cfg
        assert compiled is compiled_context
        return dict(reporting_convention_verified=True,reasons=[],
            scope='TEST AGGREGATOR REPORTING ROW ONLY')
    compiled_context=compiled
    monkeypatch.setattr(section_e, 'evaluate', aggregate_section_E_only)
    # Zero-load rows deliberately do not model generation or room recovery.
    # Production recovery_binding performs a fresh full source-book check;
    # its independent integration/mutation tests are in test_penb_recovery_binding.
    from backend import penb_recovery_binding
    def identity_aggregation_only(configuration,compiled,case,**kwargs):
        physical=case.get('physical_input');base=compiled.get('actual')
        verified=(physical is not None and base is not None
            and physical.model_dump_json()==base.model_dump_json()
            and physical_sha(physical)==case.get('thermal',{}).get('input_sha256'))
        return dict(verified=verified,reasons=[] if verified else ['TEST AGGREGATOR physical identity mismatch'])
    monkeypatch.setattr(penb_recovery_binding,'evaluate',identity_aggregation_only)
    return dict(doc=doc,cfg=cfg,compiled=compiled,calculated=calculated,protocol=protocol,
        reviewed=reviewed,gaps=gaps)


def check(a):
    return completion.evaluate(a['cfg'],a['compiled'],a['calculated'],a['protocol'],source_document=a['doc'])


def blocker_ids(result):
    return {b['id'] for b in result['blockers']}


def test_aggregator_accepts_complete_prescribed_context_with_empty_K_and_deferred_ENEX(aggregate):
    # This tests Boolean orchestration only, NOT a simulated/validated PENB.
    row = check(aggregate)
    assert row['can_generate_complete_unsigned_penb'], row
    assert not row['can_issue']
    assert row['rendered_pdf_verified'] is False
    assert row['deferred_integrations'][0]['id'] == 'enex'
    assert row['specialist_signature_is_not_a_calculation_blocker']


def test_full_A_J_cannot_hide_current_unverified_method_or_forged_cached_PASS(aggregate):
    a=aggregate
    for key in ('full_czech_penb_validated','calculation_methods_accepted','used_method_chain_and_document_complete'):
        a['compiled'][key]=True; a['calculated'][key]=True
    a['calculated']['verification_gaps']=[]
    row=next(r for r in a['reviewed']['components'] if r['id']=='ground')
    row.update(status='method_evidence_missing', reason='TEST: current selected ground method remains unverified')
    result=check(a)
    assert not result['can_generate_complete_unsigned_penb']
    assert 'ground' in blocker_ids(result)


def test_complete_PDF_or_protocol_flags_do_not_approve_methods(aggregate):
    aggregate['protocol']['calculation_acceptance_status']='verified'
    aggregate['protocol']['can_generate_complete_unsigned_penb']=True
    aggregate['protocol']['rendered_pdf_verified']=True
    aggregate['gaps'].append(dict(id='lighting', scope='engine', reason='TEST current unsupported positive-D method'))
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


@pytest.mark.parametrize('mutation', ['configuration','actual_hash','actual_physical','EVP_scalar','EVP_witness','source_revision'])
def test_current_model_configuration_and_EVP_context_drift_blocks(aggregate,mutation):
    a=aggregate
    if mutation=='configuration':a['cfg'].heating.performance+=.01
    elif mutation=='actual_hash':a['calculated']['cases']['actual']['thermal']['input_sha256']='f'*64
    elif mutation=='actual_physical':
        a['calculated']['cases']['actual']['physical_input']=a['compiled']['actual'].model_copy(deep=True)
        p=a['calculated']['cases']['actual']['physical_input'];p.zones[0].thermal_bridges_w_k+=1.
        a['calculated']['cases']['actual']['thermal']['input_sha256']=physical_sha(p)
    elif mutation=='EVP_scalar':a['compiled']['energy_reference_area_m2']=80.
    elif mutation=='EVP_witness':
        a['compiled']['energy_reference_area_binding']['energy_reference_area_source_verified']=False
    else:a['doc'].revision+=1
    assert not check(a)['can_generate_complete_unsigned_penb']


@pytest.mark.parametrize('purpose',['classification','requirement'])
def test_reference_purpose_drift_blocks(aggregate,purpose):
    aggregate['calculated']['reference_calculations'][purpose]['purpose']='wrong'
    result=check(aggregate)
    assert not result['can_generate_complete_unsigned_penb']
    assert 'reference_binding_'+purpose in blocker_ids(result)


def test_calculated_plan_cannot_suppress_current_newbuilding_requirement(aggregate):
    a=aggregate
    a['calculated']['reference_plan']['requirement_applicable']=False
    a['calculated']['cases'].pop('reference_requirement')
    a['calculated']['reference_calculations'].pop('requirement')
    a['reviewed']['components']=[r for r in a['reviewed']['components'] if 'requirement' not in r['id']]
    assert not check(a)['can_generate_complete_unsigned_penb']


def test_reference_input_drift_cannot_hide_behind_matching_cached_thermal_result_hash(aggregate):
    a=aggregate
    row=a['calculated']['cases']['reference']; row['physical_input']=row['physical_input'].model_copy(deep=True)
    row['physical_input'].zones[0].thermal_bridges_w_k+=1.
    sha=physical_sha(row['physical_input']);row['thermal']['input_sha256']=sha
    a['calculated']['reference_calculations']['classification']['thermal_result_input_sha256']=sha
    assert not check(a)['can_generate_complete_unsigned_penb']


@pytest.mark.parametrize('key',['actual','reference','reference_requirement'])
def test_duplicate_system_hour_cannot_pass_as_full8760_calendar(aggregate,key):
    aggregate['calculated']['cases'][key]['systems']['hourly'][10]['hour_of_year']=10
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


@pytest.mark.parametrize('key',['actual','reference','reference_requirement'])
def test_negative_carrier_ledger_cannot_be_canceled_by_positive_carrier(aggregate,key):
    row=aggregate['calculated']['cases'][key]['systems'];row['carriers']={'natural_gas':-1.,'electricity':1.}
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


def test_missing_hour_or_nonfinite_energy_blocks(aggregate):
    aggregate['calculated']['cases']['actual']['thermal']['hourly'].pop()
    assert not check(aggregate)['can_generate_complete_unsigned_penb']
    aggregate['calculated']['cases']['actual']['systems']['carriers']['natural_gas']=float('nan')
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


def test_service_ledger_disagreement_with_unchanged_annual_total_blocks(aggregate):
    system=aggregate['calculated']['cases']['reference']['systems']
    system.update(annual_delivered_kwh=2.,carriers={'electricity':2.},
        end_uses={'heating':1.,'lighting':1.},
        carrier_end_uses_kwh={'electricity':{'heating':0.,'lighting':2.}})
    system['hourly'][0]['delivered_kwh']=2.
    assert 'energy_ledger_reference' in blocker_ids(check(aggregate))


def test_moved_monthly_energy_with_unchanged_annual_total_blocks(aggregate):
    system=aggregate['calculated']['cases']['reference']['systems']
    system.update(annual_delivered_kwh=2.,carriers={'electricity':2.},end_uses={'heating':2.},
        carrier_end_uses_kwh={'electricity':{'heating':2.}})
    system['hourly'][0]['delivered_kwh']=2.
    entry=dict(delivered_kwh=2.,carriers={'electricity':2.},end_uses={'heating':2.},
        carrier_end_uses_kwh={'electricity':{'heating':2.}})
    system['monthly'][0].update(entry)
    assert 'energy_ledger_reference' not in blocker_ids(check(aggregate))
    system['monthly'][0]=dict(month=1,delivered_kwh=0.,carriers={},end_uses={},carrier_end_uses_kwh={})
    system['monthly'][1].update(entry)
    assert 'energy_ledger_reference' in blocker_ids(check(aggregate))


def test_double_export_credit_blocks_primary_energy(aggregate):
    system=aggregate['calculated']['cases']['actual']['systems']
    system.update(annual_primary_before_export_kwh=2.,export_credit_kwh=3.,
        annual_nonrenewable_primary_kwh=-1.,primary_carrier_end_uses_kwh={'electricity':{'heating':2.}})
    system['hourly'][0]['nonrenewable_primary_kwh']=-1.
    system['monthly'][0]['nonrenewable_primary_kwh']=-1.
    assert 'primary_energy_ledger_actual' not in blocker_ids(check(aggregate))
    system['export_credit_kwh']=6.
    assert 'primary_energy_ledger_actual' in blocker_ids(check(aggregate))


def test_classification_cannot_use_requirement_envelope_as_classification_reference(aggregate):
    indicators=aggregate['calculated']['indicators']['actual']
    indicators['mean_u']['reference']=.5
    assert 'classification_ledger_binding' in blocker_ids(check(aggregate))


def test_requirement_cannot_use_classification_envelope_as_requirement_reference(aggregate):
    aggregate['calculated']['requirement_indicators']['mean_u']['reference']=.4
    result=blocker_ids(check(aggregate))
    assert 'requirement_indicator_binding' in result
    assert 'classification_ledger_binding' not in result


def test_changed_reference_primary_operands_cannot_keep_old_indicator(aggregate):
    system=aggregate['calculated']['cases']['reference_requirement']['systems']
    system['reference_primary_accounting_kwh']['lighting']=1.
    result=blocker_ids(check(aggregate))
    assert 'reference_primary_requirement' in result
    assert 'reference_primary_classification' not in result


def test_consistently_changed_requirement_envelope_still_fails_physical_binding(aggregate):
    calculated=aggregate['calculated']
    envelope=calculated['envelope_references_by_purpose']['requirement']
    envelope['mean_u_w_m2k']+=.1
    envelope['htr_w_k']=envelope['area_m2']*envelope['mean_u_w_m2k']
    calculated['requirement_indicators']['mean_u']['reference']=envelope['mean_u_w_m2k']
    ids=blocker_ids(check(aggregate))
    assert 'envelope_binding_requirement' in ids
    assert 'requirement_indicator_binding' not in ids


def test_changed_construction_with_unchanged_envelope_totals_fails_binding(aggregate):
    envelope=aggregate['calculated']['envelope_references_by_purpose']['requirement']
    envelope['elements'][0]['u_assessed_w_m2k']+=.1
    ids=blocker_ids(check(aggregate))
    assert 'envelope_binding_requirement' in ids
    assert 'requirement_indicator_binding' not in ids


def test_protocol_construction_cannot_reference_a_different_material(aggregate):
    envelope=aggregate['calculated']['envelope_actual']
    envelope['elements'][0]['construction']='another-material'
    assert 'envelope_binding_actual' in blocker_ids(check(aggregate))


def test_report_geometry_inventory_cannot_change_an_opening_classification(aggregate):
    aggregate['calculated']['envelope_elements'][0]['construction_kind']='unexpected-kind'
    assert 'envelope_inventory_binding' in blocker_ids(check(aggregate))


def test_protocol_required_u_cannot_override_recomputed_reference_selection(aggregate):
    audit=aggregate['calculated']['reference_value_audit']
    ident=aggregate['calculated']['envelope_elements'][0]['id']
    audit.setdefault(ident,{})['required_un20_w_m2k']=.001
    assert 'envelope_reference_value_binding' in blocker_ids(check(aggregate))


@pytest.mark.parametrize('section',['A','E','H','I','J'])
def test_missing_actual_protocol_section_data_blocks(aggregate,section):
    next(r for r in aggregate['protocol']['sections'] if r['id']==section)['data_available']=False
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


def test_missing_K_inventory_or_filled_signature_is_not_a_valid_unsigned_document(aggregate):
    aggregate['protocol']['sections'].pop()
    assert not check(aggregate)['can_generate_complete_unsigned_penb']
    aggregate['protocol']['signature_block']['specialist']='Invented specialist'
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


def test_deferred_calculation_issue_cannot_be_misclassified_as_ENEX_TODO(aggregate):
    aggregate['gaps'].append(dict(id='ground', scope='engine', status='deferred',
        development_blocking=False, reason='A method cannot be waived by a development flag.'))
    assert not check(aggregate)['can_generate_complete_unsigned_penb']


def test_rendered_pdf_structure_never_promotes_method_readiness(tmp_path):
    from reportlab.pdfgen.canvas import Canvas
    pdf=tmp_path/'text-bearing.pdf';c=Canvas(str(pdf));c.drawString(50,700,'TEST structure only; no verified PENB calculation');c.save()
    readiness={'status':'incomplete_unsigned_working_document','can_generate_complete_unsigned_penb':False}
    result=completion.verify_rendered_pdf(pdf,readiness)
    assert result['calculation_readiness_status']=='incomplete_unsigned_working_document'
    assert result['calculation_methods_not_promoted_by_pdf_check']
    assert result['visual_appearance_verified_for_this_file'] is False
    assert not result['can_issue']
    assert readiness['can_generate_complete_unsigned_penb'] is False


def test_prepare_document_state_recomputes_fresh_protocol_and_cannot_use_cached_acceptance(aggregate,monkeypatch):
    from backend import penb_assessment,penb_document
    a=aggregate;template=deepcopy(a['protocol'])
    monkeypatch.setattr(penb_document,'prepare',lambda result,cfg:deepcopy(template))
    a['gaps'].append(dict(id='thermal',scope='engine',reason='Current selected equations not verified.'))
    result={'protocol':dict(can_generate_complete_unsigned_penb=True), 'full_czech_penb_validated':True}
    protocol,readiness=penb_assessment.prepare_document_state(result,a['cfg'],a['compiled'],a['calculated'],a['doc'])
    assert not readiness['can_generate_complete_unsigned_penb']
    assert not protocol['can_generate_complete_unsigned_penb']
    assert all(r['calculation_validated'] is False for r in protocol['sections'])


def test_real_scoped_hook_does_not_use_forged_lighting_audit(original_case):
    # Actual component functions, no monkeypatched applicability/status rows.
    from backend import penb_lighting,penb_normative
    doc,cfg,compiled,source=deepcopy(original_case)
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='new_building_from_2022',exemptions_claimed=False)
    basis=penb_normative.Basis.model_validate(BASIS)
    cfg.zones['z'].lighting_hourly=penb_lighting.ProjectLighting(parameters=penb_lighting.Parameters(
        source_basis=basis,specific_power_w_m2_lx=.032,light_source_factor=1.7,maintenance_factor=1,
        constant_illuminance_factor=1,occupancy_control_factor=1,occupancy_dependency='standard_piecewise',
        daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0,emergency_charging_power_w=0),
        daylight_basis=basis,unshaded_daylight_factor_percent=1,shading_multiplier=1,
        absence_method='profile_occupancy')
    from backend.penb_project_adapter import compile_project
    compiled=compile_project(doc,cfg)
    compiled['lighting_audit']['z']['complete_component_verified']=True
    report=scope.report(cfg,compiled)
    lighting=next(r for r in report['components'] if r['id']=='lighting')
    assert lighting['status']=='method_evidence_missing'
    assert report['lighting_acceptance']['conditional_boundary_arithmetic_verified']
    assert not report['lighting_acceptance']['normative_no_daylight_component_verified']


def test_real_scoped_D0_hook_verifies_component_without_promoting_complete_PENB(raw_case):
    _,cfg,compiled,_=deepcopy(raw_case)
    row=scope.report(cfg,compiled)
    lighting=next(x for x in row['components'] if x['id']=='lighting')
    assert lighting['status']=='verified_component_for_declared_scope'
    assert row['lighting_acceptance']['normative_no_daylight_component_verified']
    assert not row['calculation_methods_accepted'] and not row['can_issue']


def test_protocol_content_readiness_is_not_method_acceptance():
    rows=[dict(id=x,data_available=x!='K') for x in 'ABCDEFGHIJK']
    row=scope.document_readiness(rows)
    assert row['can_render_complete_working_document']
    assert row['calculation_acceptance_status']=='not_established_for_complete_used_method_chain'
    assert not row['data_completeness_is_method_acceptance']


def test_prepare_document_state_positive_aggregate_leaves_A_J_K_unendorsed(aggregate,monkeypatch):
    from backend import penb_assessment,penb_document
    a=aggregate;template=deepcopy(a['protocol'])
    monkeypatch.setattr(penb_document,'prepare',lambda result,cfg:deepcopy(template))
    protocol,readiness=penb_assessment.prepare_document_state({},a['cfg'],a['compiled'],a['calculated'],a['doc'])
    assert readiness['can_generate_complete_unsigned_penb']
    for row in protocol['sections']:
        assert row['calculation_validated'] is (row['id'] not in 'AJK')
    assert not readiness['can_issue']


@pytest.mark.parametrize('key',['actual','reference','reference_requirement'])
@pytest.mark.parametrize('value',[True,1.0])
def test_system_clock_requires_exact_integer_not_bool_or_float(aggregate,key,value):
    aggregate['calculated']['cases'][key]['systems']['hourly'][0]['hour_of_year']=value
    result=check(aggregate)
    assert not result['can_generate_complete_unsigned_penb']
    assert 'annual_calendar_'+key in blocker_ids(result)


@pytest.mark.parametrize('key',['actual','reference','reference_requirement'])
def test_bound_physical_warmup_calendar_is_checked_independently(aggregate,key):
    physical=aggregate['calculated']['cases'][key]['physical_input']
    physical.zones[0].hours[0].month=1 # mandatory preceding744h are December
    result=check(aggregate)
    assert not result['can_generate_complete_unsigned_penb']
    assert 'annual_calendar_'+key in blocker_ids(result)


@pytest.mark.parametrize('field',['month','hour_ending'])
def test_physical_calendar_bool_does_not_count_as_integer_one(aggregate,field):
    # A typed model can still be altered internally with assignment validation
    # disabled. Equality True==1 must not make the dedicated clock guard pass.
    physical=aggregate['calculated']['cases']['actual']['physical_input']
    setattr(physical.zones[0].hours[744],field,True)
    result=check(aggregate)
    assert 'annual_calendar_actual' in blocker_ids(result)


@pytest.mark.parametrize('reason',['missing current E attribution','failed current E source/hash reconciliation'])
def test_current_E_reporting_review_cannot_be_overridden_by_complete_protocol_E(aggregate,monkeypatch,reason):
    monkeypatch.setattr(section_e,'evaluate',lambda *args,**kwargs:dict(
        reporting_convention_verified=False,reasons=[reason]))
    aggregate['protocol']['sections'][4]['data_available']=True
    aggregate['protocol']['sections'][4]['calculation_validated']=True
    aggregate['calculated']['section_E_accepted']=True
    result=check(aggregate)
    assert not result['can_generate_complete_unsigned_penb']
    assert 'section_E_reporting' in blocker_ids(result)


def test_verified_annual_E_replaces_legacy_protocol_availability_in_aggregator(aggregate,monkeypatch):
    monkeypatch.setattr(section_e,'evaluate',lambda *args,**kwargs:dict(
        version=section_e.ANNUAL_VERSION,reporting_convention_verified=True,reasons=[]))
    aggregate['protocol']['sections'][4]['data_available']=False
    result=check(aggregate)
    assert {'section_E_reporting','protocol_E'}.isdisjoint(blocker_ids(result))
