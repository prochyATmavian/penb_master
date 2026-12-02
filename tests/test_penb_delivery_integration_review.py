"""Independent integration regressions; no normative PENB acceptance claim."""
import copy
import pytest
from backend import penb_questions as q, penb_workflow as w, penb_document, store
from backend.models import demo_document
from backend.penb_envelope import DesignConditions
from backend.penb_requirements import Route
from test_penb_workflow import supplied, replace
from test_penb_questions import accept_request
from test_penb_reference_calculation import BASIS
from test_penb_document_data import metadata
from penb_examples import candidate


def test_source_checked_reference_needs_real_design_before_workflow_or_input_acceptance():
    doc=replace(supplied(demo_document('reference-preflight-review')),'opaque',
        lambda row:row['value']['calculation'].update(reference_selection_policy='source_checked_geometry'))
    report=w.report(doc)
    assert not report['building_inputs']['complete']
    assert not report['calculation']['ready_for_working_preview']
    assert report['calculation']['configuration'] is None
    assert any(row['path']=='envelope_design' and row['group']=='boundaries'
        for row in report['building_inputs']['missing_parameters'])
    assert not q.acceptance_preview(doc,report)['ready']
    assert report['calculation']['draft']['envelope_design'] is None

    # An explicitly supplied synthetic design removes this particular gap;
    # no production default or operational setpoint is substituted for it.
    design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15,
        zone_temperatures_c={room.id:20 for room in doc.rooms}).model_dump(mode='json')
    doc=replace(doc,'boundaries',lambda row:row['value']['calculation'].update(envelope_design=design))
    ready=w.report(doc)
    assert ready['calculation']['ready_for_working_preview'],ready['building_inputs']
    assert ready['calculation']['configuration']['envelope_design']==design
    assert not ready['engine']['complete_czech_penb'] and not ready['can_issue']


def test_requirement_route_missing_document_area_is_an_exact_input_gap():
    route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='major_change',exemptions_claimed=False,
        change=dict(source_basis=BASIS,original_energy_reference_area_m2=90,
            resulting_energy_reference_area_m2=90)).model_dump(mode='json')
    doc=replace(supplied(demo_document('reference-route-review')),'purpose',
        lambda row:row['value']['calculation'].update(requirement_route=route))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert any(row['path']=='document_data' and row['group']=='identity'
        for row in report['building_inputs']['missing_parameters'])

    doc=replace(doc,'identity',lambda row:row['value']['calculation'].update(
        document_data=metadata([room.id for room in doc.rooms])))
    doc=replace(doc,'purpose',lambda row:row['value']['calculation']['requirement_route']['change'].update(
        resulting_energy_reference_area_m2=91))
    conflict=w.report(doc)
    assert not conflict['calculation']['ready_for_working_preview']
    assert any(row['path']=='requirement_route' and row['group']=='purpose'
        for row in conflict['building_inputs']['conflicts'])


@pytest.mark.parametrize('purpose,indicators,available',[
    ('new_building_from_2022',{},False),
    ('new_building_from_2022',{key:dict(actual=2,reference=1)
        for key in ['nonrenewable_primary','delivered','mean_u']},True),
    ('existing_sale_or_rent',{},True),
])
def test_protocol_section_i_requires_decided_applicability_or_complete_requirement(purpose,indicators,available):
    cfg=candidate(demo_document('protocol-section-i-review'))
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose=purpose,exemptions_claimed=False)
    # The reporting mapper also receives G: explicitly retain this fixture's
    # zero-energy services instead of relying on absent result fields.
    result=dict(configuration=cfg.model_dump(mode='json'),cases={'actual':dict(systems=dict(carrier_end_uses_kwh={},
        primary_carrier_end_uses_kwh={},monthly=[],end_uses={k:0. for k in ['heating','dhw','cooling','ventilation','lighting','humidity']},
        zones={z:dict(heating_generator_input_kwh=0.,dhw_generator_input_kwh=0.) for z in cfg.zones}),thermal=dict(annual_heating_need_kwh=0,
        annual_cooling_need_kwh=0))},energy_reference_area_m2=90,envelope_actual=dict(area_m2=100),
        indicators={'actual':{}},requirement_indicators=indicators)
    protocol=penb_document.prepare(result,cfg)
    section=next(row for row in protocol['sections'] if row['id']=='I')
    assert section['data_available'] is available
    assert not section['calculation_validated']
    assert not protocol['can_generate_complete_unsigned_penb'] and not protocol['can_issue']


@pytest.mark.parametrize('tamper',['preview_hash','partial_operands'])
def test_forged_stored_acceptance_cannot_be_current_even_with_matching_snapshot(tamper):
    doc=supplied(demo_document('forged-receipt-state-review'))
    accepted=q.accept(doc,accept_request(doc))
    accepted.revision+=1
    receipt=accepted.penb['question_ledger']['acceptances'][-1]
    if tamper=='preview_hash':receipt['preview_sha256']='0'*64
    else:receipt['critical_operand_paths']=receipt['critical_operand_paths'][:-1]
    assert not q.state(accepted)['input_review']['current']


@pytest.mark.parametrize('tamper',['empty_operands','preview_hash','partial_operands','wrong_revision'])
def test_ordinary_save_cannot_append_a_receipt_without_its_exact_acceptance_proof(tmp_path,monkeypatch,tamper):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('forged-receipt-save-review'))
    doc=store.save(supplied(base),expected=base.revision)
    accepted=q.accept(doc,accept_request(doc))
    receipt=accepted.penb['question_ledger']['acceptances'][-1]
    if tamper=='empty_operands':receipt['critical_operand_paths']=[]
    elif tamper=='preview_hash':receipt['preview_sha256']='0'*64
    elif tamper=='partial_operands':receipt['critical_operand_paths']=receipt['critical_operand_paths'][:-1]
    else:receipt['accepted_input_revision']-=1;receipt['receipt_revision']-=1
    with pytest.raises(ValueError):
        store.save(accepted,expected=doc.revision)
    assert store.get(doc.id).model_dump_json()==doc.model_dump_json()


def test_stored_acceptance_revision_and_operand_list_are_structurally_checked():
    doc=supplied(demo_document('stored-receipt-schema-review'))
    receipt=q.accept(doc,accept_request(doc)).penb['question_ledger']['acceptances'][-1]
    for update in [dict(critical_operand_paths=[]),dict(receipt_revision=receipt['receipt_revision']+1),
            dict(critical_operand_paths=receipt['critical_operand_paths']*2)]:
        with pytest.raises(ValueError):q.StoredAcceptance.model_validate({**copy.deepcopy(receipt),**update})
