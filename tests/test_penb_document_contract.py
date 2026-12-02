"""Document arithmetic/content tests; not acceptance of physical methods."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from backend import penb_document_contract as contract,penb_document,penb_protocol_acceptance as mapping
from test_penb_protocol_acceptance import result as ledger_fixture
from test_penb_document_data import metadata
from test_epb_building import BASIS


def document_case(monkeypatch):
    result=ledger_fixture();meta=metadata(['z']);meta['zone_reference_areas_m2']={'z':100.}
    meta.update(postal_code='66432',implementation_information_sources=[BASIS])
    cfg=dict(document_data=meta,zones={'z':{}},requirement_route=dict(
        method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,purpose='existing_sale_or_rent',exemptions_claimed=False),
        alternative_assessments=[dict(id=k,system=k,technically_feasible=False,technical_basis=BASIS)
            for k in ('renewables','cogeneration','district_heat','heat_pump')])
    result['configuration']=cfg
    result['protocol']['metadata']=deepcopy(meta)
    result['protocol']['signature_block']={key:'' for key in contract.SIGNATURE_FIELDS}
    # Presentation fixture has a deliberately non-A primary class. The
    # package selects a single combined recomputation, no sum of savings.
    result['cases']['retrofit']=deepcopy(result['cases']['actual'])
    result['cases']['retrofit']['thermal']['input_sha256']='a'*64
    result['cases']['retrofit']['thermal']['annual_heating_need_kwh']=800.
    result['cases']['retrofit']['systems']['annual_nonrenewable_primary_kwh']=3000.
    result['cases']['retrofit']['systems']['annual_delivered_kwh']=2000.
    package=dict(source_basis=BASIS,measures=[dict(id='wall',description='Doložené zateplení obvodové stěny.',technical_feasibility_basis=BASIS)],
        combined_case_key='retrofit',combined_case_input_sha256='a'*64,
        included_alternative_ids=[],indoor_environment_and_cost_effectiveness_basis=BASIS)
    cfg['document_data']['recommended_package']=package
    result['protocol']['metadata']=deepcopy(cfg['document_data'])
    # Fixture indicators must reflect the source ledger, independently of
    # the fields already covered by the older mapper tests.
    uses=result['cases']['actual']['systems']['end_uses']
    from backend.penb_normative import classify
    for key in mapping.END_USES:
        row=result['indicators']['actual'][key];row['actual']=uses[key]/100.
        if key=='cooling':continue
        group={'heating':'heating_cooling','dhw':'dhw_humidity','humidity':'dhw_humidity',
            'lighting':'lighting_ventilation','ventilation':'lighting_ventilation'}[key]
        row['energy_class']=classify(group,row['actual'],row['reference'])['energy_class']
    result['indicators']['actual']['delivered']=dict(actual=24.,reference=40.,energy_class='A')
    # These three mocked content providers isolate documentary completeness;
    # they cannot make create_client_pdf full mode pass method acceptance.
    monkeypatch.setattr(mapping,'envelope_table',lambda source:dict(rows=[],complete_row_data=True))
    monkeypatch.setattr(mapping,'systems_table',lambda source:dict(services=[],equipment_sources=[],ventilation=[],lighting=[],complete_row_data=True))
    from backend import penb_gain_attribution
    monkeypatch.setattr(penb_gain_attribution,'complete_reporting_data',lambda value, *, expected_actual_input_sha256=None:value=={'fixture':'document only'})
    result['interior_gain_attribution']={'section_E':{'fixture':'document only'}}
    return result


def assert_legacy_reporting_stays_unaccepted(outcome, *, missing_enabled=False):
    """Old presentation-only fixtures lack current normative DHW evidence.

    Keep their arithmetic/layout tests while explicitly requiring the newer
    report-admission boundary to reject a complete-PENB claim. The fresh
    source-bound SC1D0 E2E supplies the positive complete-document witness.
    """
    expected={'normative_reporting_DHW_eta_unverified'}
    if missing_enabled:expected.add('DHW_current_thermal_source_ports')
    assert {r['path'] for r in outcome['missing_fields']}==expected
    assert not outcome['fields_complete']
    assert not outcome['current_template_verified']


def test_document_contract_uses_current_data_not_cached_ready_flags(monkeypatch):
    result=document_case(monkeypatch);original=deepcopy(result)
    outcome=contract.evaluate(result)
    assert_legacy_reporting_stays_unaccepted(outcome,missing_enabled=True)
    assert outcome['calculation_methods_accepted'] is False
    assert outcome['source_artwork_current_version_verified'] is True
    assert outcome['current_template_verified'] is False # old aggregate-only fixture lacks statutory fields
    assert outcome['can_issue'] is False
    assert outcome['independent_checks'][0]['primary_net_kwh']==5040.
    assert outcome['presentation']['measures']['savings']==dict(heating_need_kwh=200.,delivered_kwh=400.,nonrenewable_primary_kwh=2040.)
    assert result==original
    result['configuration']['document_data']['postal_code']=None
    result['protocol'].update(all_required_data_available=True,can_generate_complete_unsigned_penb=True)
    result['case_readiness']={'can_generate_complete_unsigned_penb':True}
    after=contract.evaluate(result)
    assert not after['fields_complete']
    assert any(row['path'].endswith('postal_code') for row in after['missing_fields'])


@pytest.mark.parametrize('change',['ledger','monthly','graphic','primaryclass','signature','zone_area','postal','advice','cached_metadata','package_hash','package_target','alternatives'])
def test_content_mutations_cannot_be_promoted_to_complete(monkeypatch,change):
    result=document_case(monkeypatch);cfg=result['configuration'];s=result['cases']['actual']['systems']
    if change=='ledger':s['annual_delivered_kwh']+=1
    elif change=='monthly':s['monthly'][0]['carrier_end_uses_kwh']['electricity']['heating']+=1
    elif change=='graphic':result['indicators']['actual']['heating']['actual']+=1
    elif change=='primaryclass':result['indicators']['actual']['nonrenewable_primary']['energy_class']='A'
    elif change=='signature':result['protocol']['signature_block']['specialist']='Falešný podpis'
    elif change=='zone_area':cfg['document_data']['zone_reference_areas_m2']['z']+=1
    elif change=='postal':del cfg['document_data']['postal_code']
    elif change=='advice':cfg['document_data']['implementation_information_sources']=[]
    elif change=='cached_metadata':result['protocol']['metadata']['municipality']='Jiný dům'
    elif change=='package_hash':cfg['document_data']['recommended_package']['combined_case_input_sha256']='b'*64
    elif change=='package_target':result['cases']['retrofit']['systems']['annual_nonrenewable_primary_kwh']=20000.
    else:cfg['alternative_assessments'].pop()
    outcome=contract.evaluate(result)
    assert not outcome['fields_complete'],change
    assert outcome['blockers']
    expected={'ledger':'B/C/D','monthly':'B/C/D','graphic':'B/C/D','primaryclass':'B/C/D',
        'signature':'K','zone_area':'A','postal':'graphic','advice':'J','cached_metadata':'A',
        'package_hash':'H','package_target':'H','alternatives':'H'}[change]
    assert any(row['section']==expected for row in outcome['missing_fields']),outcome['missing_fields']
    assert not outcome['calculation_methods_accepted']


def test_double_a_exception_is_recalculated_not_declared(monkeypatch):
    result=document_case(monkeypatch)
    row=result['indicators']['actual']['nonrenewable_primary'];row.update(reference=100.,energy_class='A')
    result['configuration']['document_data'].pop('recommended_package')
    result['configuration']['document_data'].pop('implementation_information_sources')
    result['protocol']['metadata']=deepcopy(result['configuration']['document_data'])
    outcome=contract.evaluate(result)
    assert_legacy_reporting_stays_unaccepted(outcome,missing_enabled=True)
    assert outcome['presentation']['measures']['required'] is False
    row['reference']=40.
    assert not contract.evaluate(result)['fields_complete']


def test_empty_envelope_is_a_concrete_content_blocker(monkeypatch):
    result=document_case(monkeypatch)
    monkeypatch.setattr(mapping,'envelope_table',lambda source:dict(rows=[],complete_row_data=False))
    assert any(row['section']=='F' for row in contract.evaluate(result)['missing_fields'])


def test_legacy_document_serialization_is_unchanged_when_new_fields_unused():
    raw=metadata(['z']);parsed=penb_document.DocumentData.model_validate(raw).model_dump(mode='json')
    for key in ('postal_code','implementation_information_sources','recommended_package'):assert key not in parsed


def test_full_client_mode_requires_fresh_typed_calculation_not_public_flags(monkeypatch,tmp_path):
    from backend.penb_assessment_pdf import create_client_pdf
    result=document_case(monkeypatch);result['case_readiness']={'can_generate_complete_unsigned_penb':True}
    with pytest.raises(ValueError,match='typovanou konfiguraci'):
        create_client_pdf(tmp_path/'not-created.pdf',result)
    assert not (tmp_path/'not-created.pdf').exists()


def test_full_mode_does_not_override_current_calculation_blocker(monkeypatch,tmp_path):
    from backend import penb_completion
    from backend.penb_assessment_pdf import create_client_pdf
    result=document_case(monkeypatch);result['case_readiness']={'can_generate_complete_unsigned_penb':True}
    calls=[]
    def reject(configuration,compiled,current,protocol,**kwargs):
        calls.append((configuration,compiled,current))
        return dict(can_generate_complete_unsigned_penb=False,status='incomplete',blockers=[dict(reason='Neověřená aktivní metoda.')])
    monkeypatch.setattr(penb_completion,'evaluate',reject)
    cfg=SimpleNamespace(model_dump=lambda **kwargs:result['configuration'])
    with pytest.raises(ValueError,match='Neověřená aktivní metoda'):
        create_client_pdf(tmp_path/'not-created.pdf',result,configuration=cfg,compiled={})
    assert len(calls)==1 and not (tmp_path/'not-created.pdf').exists()


def test_combined_measures_wrapper_does_not_change_legacy_configuration(monkeypatch):
    result=document_case(monkeypatch)
    package=result['configuration']['document_data'].pop('recommended_package')
    result['protocol']['metadata']=deepcopy(result['configuration']['document_data'])
    result['document_context']={'recommended_package':package}
    cfg=deepcopy(result['configuration'])
    outcome=contract.evaluate(result)
    assert_legacy_reporting_stays_unaccepted(outcome,missing_enabled=True)
    assert result['configuration']==cfg


def test_annex_case_labels_support_new_combined_and_before_state_roles():
    from backend.penb_assessment_pdf import case_label
    assert case_label('recommended_package')=='Doporučený soubor opatření'
    assert case_label('before_reference_requirement')=='Před změnou / Reference pro požadavky'
    assert case_label('before_actual')=='Před změnou / Výchozí stav'
    assert case_label('actual')=='Výchozí stav'


def test_annex_months_do_not_invent_missing_retrofit_case():
    from backend.penb_assessment_pdf import monthly_case_table
    monthly=[dict(delivered_kwh=float(n)) for n in range(1,13)]
    result=dict(cases={key:dict(systems=dict(monthly=monthly)) for key in ('actual','reference','recommended_package','before_actual')})
    headers,rows=monthly_case_table(result,str)
    assert len(headers)==5 and len(rows)==12
    assert 'Doporučený soubor opatření kWh' in headers
    assert not any('Zateplení' in value for value in headers)
    assert rows[0]==[1,'1.0','1.0','1.0','1.0']


def test_pdf_render_uses_current_H_source_and_standalone_verification_has_no_callback(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from backend import penb_assessment_pdf, penb_document_contract, penb_h_study_document

    result, configuration, source = {}, object(), object()
    request = SimpleNamespace(alternative_study_id='study')
    observed = []

    def fresh(payload, config, *, source_document, expected_request):
        assert payload is result and config is configuration
        assert source_document is source and expected_request is request
        observed.append('current source')

    def evaluate(*args, _source_H_review=None):
        if _source_H_review is None:
            observed.append('standalone')
        else:
            _source_H_review()
        raise ValueError('stop before PDF')

    monkeypatch.setattr(penb_h_study_document, 'fresh', fresh)
    monkeypatch.setattr(penb_document_contract, 'evaluate', evaluate)
    path = tmp_path/'penb.pdf'
    with pytest.raises(ValueError, match='stop before PDF'):
        penb_assessment_pdf.create_client_pdf(path, result, configuration=configuration,
            source_document=source, pipeline_request=request, preview=True)
    with pytest.raises(ValueError, match='stop before PDF'):
        penb_assessment_pdf.verify_client_pdf(path, result, configuration)
    assert observed == ['current source', 'standalone']
    assert not path.exists()


def test_client_pdf_is_separate_ordered_a_to_k_document(monkeypatch,tmp_path):
    import fitz
    from backend.penb_assessment_pdf import create_client_pdf,verify_client_pdf
    result=document_case(monkeypatch);path=tmp_path/'client-preview.pdf'
    proof=create_client_pdf(path,result,preview=True)
    assert proof['output_kind']=='client_penb' and proof['preview']
    assert not proof['calculation_gate_recomputed'] and not proof['can_issue']
    assert proof['all_expected_text_present'] and proof['sections_a_to_k_ordered']
    assert set(proof['section_pages'])==set('ABCDEFGHIJK')
    assert proof['section_source_map']['B']['source_paths']==list(contract.FIELD_MAP['B'])
    assert proof['field_values_verified']['D.month.1.heating']=='0,100'
    alternatives = [row for row in proof['source_table_rows_verified']
                    if row['section'] == 'H' and row['key'].startswith('alternative.')]
    assert len(alternatives) == 4
    assert all(row['cells'][2:4] == ['neposuzuje se'] * 2 for row in alternatives)
    with fitz.open(path) as pdf:
        text=' '.join(page.get_text() for page in pdf)
        assert 'A – Identifikační údaje' in text and 'K – Energetický specialista' in text
        assert '315' not in text and 'normových zkoušek' not in text
        for page in pdf:
            for block in page.get_text('blocks'):
                assert block[0]>=40 and block[2]<=page.rect.width-40+.2
                assert block[1]>=20 and block[3]<=page.rect.height-12
    result['configuration']['document_data']['municipality']='Odlišná obec která není ve výstupu'
    with pytest.raises(ValueError,match='chybí vykazovaný obsah'):verify_client_pdf(path,result)


def test_section_e_checks_the_humidity_source_and_printed_rows(monkeypatch,tmp_path):
    from backend import penb_assessment_pdf,penb_section_e_humidity,penb_section_e_outdoor_air

    result=document_case(monkeypatch)
    result['configuration']['include_gain_attribution']=True
    result['configuration']['zones']['z']['future_fitout']={'services':{'humidity':{
        'status':'unspecified','humidity_design':{'room_effects':{'humidification':{}}}}}}
    balance=dict(zones={'z':{}},by_mode={
        'heating':dict(added_kwh=200.,removed_kwh=1300.,net_kwh=-1100.),
        'cooling':dict(added_kwh=0.,removed_kwh=410.,net_kwh=-410.),
        'free':dict(added_kwh=500.,removed_kwh=0.,net_kwh=500.)},
        annual=dict(added_kwh=700.,removed_kwh=1710.,net_kwh=-1010.),
        load_effect={'annual':dict(heating_kwh=1100.,cooling_kwh=-410.)})
    def rebuild(actual,*,include_load_effect):
        assert include_load_effect is True
        return balance
    monkeypatch.setattr(penb_section_e_humidity,'calculate',rebuild)
    section=result['interior_gain_attribution']['section_E']
    section['humidity_sensible_balance']=deepcopy(balance)
    result['original_services_for_reporting']={'zones':{}}
    precooling=dict(effects_kwh=dict(ventilation=300.,infiltration=210.,combined=510.),
        humidity_replay_bound=True,
        envelope=dict(effect_kwh=170.,selected_hours_by_bridge={'zone':{'z':50}},
            observed_outgoing_by_environment_kwh={'outdoors':90.,'ground':30.,'external_unconditioned':50.}),
        envelope_after_removing_outdoor_air=True,supply_air_representations={'z':'predictive_passive'},
        pressure_infiltration={'z':{'selected_hours':120,'observed_outgoing_kwh':214.}},
        gains=dict(gains_kwh=dict(internal=600.,transmitted_solar=800.,other=500.),total_gains_kwh=1900.,
            actual_cooling_need_kwh=1220.,actual_cooling_need_kwh_m2=12.2))
    section['cooling_outdoor_air']=deepcopy(precooling)
    def rebuild_cooling(actual,services,*,include_envelope,cooling_reference_area_m2):
        assert include_envelope is True
        assert cooling_reference_area_m2==result['energy_reference_area_m2']
        return precooling
    monkeypatch.setattr(penb_section_e_outdoor_air,'calculate',rebuild_cooling)

    path=tmp_path/'humidity-preview.pdf'
    proof=penb_assessment_pdf.create_client_pdf(path,result,preview=True)
    rows=[row['cells'] for row in proof['source_table_rows_verified'] if row['section']=='E']
    assert rows==[['Vytápění','0,200','1,300','-1,100'],['Chlazení','0,000','0,410','-0,410'],
        ['Bez vytápění a chlazení','0,500','0,000','0,500'],['Celkem','0,700','1,710','-1,010'],
        ['Změna potřeby vytápění','1,100'],['Změna potřeby chlazení','-0,410'],
        ['Prostup obálkou','0,170'],['Větrání','0,300'],['Netěsnosti obálky','0,210'],['Celkem','0,680'],
        ['Vnitřní zisky','0,600'],['Solární zisky průsvitnými konstrukcemi','0,800'],['Ostatní zisky','0,500'],
        ['Zisky celkem','1,900'],['Potřeba energie na chlazení','1,220','12,200']]
    import fitz
    with fitz.open(path) as pdf:
        assert any('se jeho teplota přepočte ze zbývajících vazeb' in page.get_text() for page in pdf)
        assert any('U pasivní rekuperace' in page.get_text() for page in pdf)
        assert any('U tlakové infiltrace' in page.get_text() for page in pdf)
        assert any('Zkouška předchlazení zachovává zdrojové průtoky pro bilanci vody.' in ' '.join(page.get_text().split())
            for page in pdf)
        assert any('E / zisky pro chlazení' in page.get_text() and 'E / předchlazení a potřeba' in page.get_text()
            for page in pdf)
    assert not proof['can_issue']
    section['humidity_sensible_balance']['annual']['net_kwh']=1010.
    section['cooling_outdoor_air']['gains']['gains_kwh']['internal']=700.
    reviewed=contract.evaluate(result)
    assert 'humidity_sensible_balance' not in reviewed['presentation']['section_E']
    assert 'cooling_outdoor_air' not in reviewed['presentation']['section_E']
    assert any(row['section']=='E' and row['path']=='humidity_sensible_balance' for row in reviewed['missing_fields'])
    assert any(row['section']=='E' and row['path']=='cooling_outdoor_air' for row in reviewed['missing_fields'])

    reason='z: přepočet předchlazení překročil doložený rozsah pasivní VZT v hodině 2.'
    precooling.clear()
    precooling['air_unavailable_reason']=reason
    section['cooling_outdoor_air']=deepcopy(precooling)
    path=tmp_path/'passive-domain-preview.pdf'
    penb_assessment_pdf.create_client_pdf(path,result,preview=True)
    with fitz.open(path) as pdf:
        assert any(reason in page.get_text() for page in pdf)
        assert all('Bilance zisků pro chlazení' not in page.get_text() for page in pdf)


def test_section_e_prints_verified_annual_heating_gains_with_negative_contributions(monkeypatch,tmp_path):
    from backend import penb_assessment_pdf, penb_section_e_heating_gains as annual
    from test_penb_assessment import service_fixture

    result=document_case(monkeypatch)
    template=service_fixture()[0].model_dump(mode='json')
    result['configuration']={**template,**result['configuration'],'zones':{'z':next(iter(template['zones'].values()))},
        'include_gain_attribution':True,'energy_reference_area_m2':100.}
    result['original_services_for_reporting']={'zones':{}}
    report=dict(losses_kwh=dict(envelope=800.,ventilation=300.,infiltration=100.,total=1200.),
        loss_audit=dict(interzone=dict(net_kwh=40.),room_system_exchange=dict(net_loss_kwh=-10.)),
        useful_gains_kwh=dict(solar=180.,people=240.,lighting_technology=-20.),
        total_useful_gains_kwh=400.,without_gains_heating_need_kwh=1230.,actual_heating_need_kwh=830.)
    section=result['interior_gain_attribution']['section_E']
    section['heating_annual_gains']=deepcopy(report)
    monkeypatch.setattr(annual,'calculate',lambda *args,**kwargs:report)
    path=tmp_path/'annual-heating-gains.pdf'
    proof=penb_assessment_pdf.create_client_pdf(path,result,preview=True)
    rows=[row['cells'] for row in proof['source_table_rows_verified'] if row['key'].startswith('heating.annual_gains.')]
    assert rows==[['Prostup obálkou a akumulace','0,800'],['Větrání','0,300'],
        ['Netěsnosti obálky – infiltrace','0,100'],['Ztráty celkem','1,200'],
        ['Přenos a akumulace mezi zónami','0,040'],
        ['Místní tepelná výměna se soustavami','-0,010'],
        ['Solární zisky okny','0,180'],['Tepelné zisky od osob','0,240'],
        ['Osvětlení, technologie a vratné teplo','-0,020'],['Využitelné zisky celkem','0,400'],
        ['Potřeba tepla bez těchto zisků','1,230'],['Potřeba tepla se zisky','0,830']]
    assert any(row['key']=='heating.annual_need_per_area' for row in proof['source_table_rows_verified'])
    section['heating_annual_gains']['losses_kwh']['infiltration']=1000.
    review=contract.evaluate(result)
    assert 'heating_annual_gains' not in review['presentation']['section_E']
    assert any(row['path']=='heating_annual_gains' for row in review['missing_fields'])
    del section['heating_annual_gains']['losses_kwh']
    del section['heating_annual_gains']['loss_audit']
    assert 'heating_annual_gains' in contract.evaluate(result)['presentation']['section_E']
    section['heating_annual_gains']['losses_unavailable_reason']='Mezizónové proudění nebo tepelné vazby potřebují vlastní výkaz přenosu.'
    refreshed=contract.evaluate(result)['presentation']['section_E']['heating_annual_gains']
    assert refreshed['loss_audit']['interzone']['net_kwh']==40.


def test_replayed_annual_heating_fulfills_document_section_e_without_daily_rows(monkeypatch,tmp_path):
    from backend import epb_building,penb_assessment_pdf,penb_section_e_acceptance,penb_section_e_heating_gains
    from test_penb_section_e_independent import reduced_case,source_services
    from test_penb_assessment import service_fixture

    result=document_case(monkeypatch)
    template=service_fixture()[0].model_dump(mode='json')
    result['configuration']={**template,**result['configuration'],'zones':{'Z1':next(iter(template['zones'].values()))},
        'include_gain_attribution':True,'energy_reference_area_m2':100.}
    result['configuration']['document_data']['zone_reference_areas_m2']={'Z1':100.}
    result['protocol']['metadata']=deepcopy(result['configuration']['document_data'])
    case=reduced_case([0.]*8760)
    actual=result['cases']['actual']
    actual.update(physical_input=case,thermal=epb_building.calculate(case,include_hourly=True),
        applied_recoveries_kwh={'Z1':[0.]*8760})
    services=source_services([0.]*8760)
    result['original_services_for_reporting']=services
    result['interior_gain_attribution']['section_E']=dict(heating_annual_gains=
        penb_section_e_heating_gains.calculate(actual,services))
    checked=contract.evaluate(result)
    assert not [row for row in checked['missing_fields'] if row['section']=='E'],checked['missing_fields']
    assert checked['presentation']['section_E']['cooling']['applicable'] is False
    protocol=dict(sections=[dict(id='E',data_available=False,reason='daily-only'),
        dict(id='K',data_available=False,required_for_complete_unsigned=False)])
    review=penb_section_e_acceptance.evaluate(actual,result['interior_gain_attribution'],
        configuration=result['configuration'],compiled=dict(actual=case,services=services))
    penb_section_e_acceptance.mark_annual_available(protocol,review)
    assert protocol['sections'][0]['data_available'] and protocol['all_required_data_available']
    path=tmp_path/'annual-section-e.pdf'
    proof=penb_assessment_pdf.create_client_pdf(path,result,preview=True)
    assert any(row['cells']==['Větrání','1,752'] for row in proof['source_table_rows_verified'])
    assert any(row['cells']==['Prostup obálkou a akumulace','0,000'] for row in proof['source_table_rows_verified'])


def test_cooling_only_document_prints_actual_cooling_and_marks_heating_not_applicable(monkeypatch,tmp_path):
    import fitz
    from backend import epb_building,penb_assessment_pdf,penb_section_e_acceptance,penb_section_e_outdoor_air
    from test_penb_section_e_independent import reduced_case
    from test_penb_assessment import service_fixture

    result=document_case(monkeypatch)
    template=service_fixture()[0].model_dump(mode='json')
    use=dict(next(iter(template['zones'].values())),cooling_enabled=True,heating_enabled=False)
    result['configuration']={**template,**result['configuration'],'zones':{'Z1':use},
        'include_gain_attribution':True,'energy_reference_area_m2':100.}
    result['configuration']['document_data']['zone_reference_areas_m2']={'Z1':100.}
    result['protocol']['metadata']=deepcopy(result['configuration']['document_data'])
    raw=reduced_case([0.]*8760).model_dump(mode='json')
    zone=raw['zones'][0]
    zone.update(heating_capacity_w=0.,cooling_capacity_w=1e4,initial_temperature_c=26.)
    for hour in zone['hours']:
        hour.update(temperature_c=35.,cooling_enabled=True,cooling_setpoint_c=26.,heating_enabled=False)
    case=epb_building.Building.model_validate(raw)
    actual=result['cases']['actual']
    actual.update(physical_input=case,thermal=epb_building.calculate(case,include_hourly=True))
    services={'zones':{'Z1':{'outdoor_flow_m3_h':[10./.34]*8760,'infiltration_flow_m3_h':0.}}}
    result['original_services_for_reporting']=services
    result['interior_gain_attribution']['section_E']={'cooling_outdoor_air':
        penb_section_e_outdoor_air.calculate(actual,services,include_envelope=True,cooling_reference_area_m2=100.)}
    compiled=dict(actual=case,services=services,energy_reference_area_m2=100.)
    cfg=result['configuration']
    replay=penb_section_e_acceptance.annual_reviewer(result,cfg,compiled)
    decision=penb_section_e_acceptance.evaluate(actual,result['interior_gain_attribution'],
        configuration=cfg,compiled=compiled,_annual_E_review=replay)
    assert decision['reporting_convention_verified'],decision
    checked=contract.evaluate(result,_annual_E_review=replay)
    assert not [row for row in checked['missing_fields'] if row['section']=='E'],checked['missing_fields']
    path=tmp_path/'cooling-only-section-e.pdf'
    proof=penb_assessment_pdf.create_client_pdf(path,result,preview=True,_annual_E_review=replay)
    assert any(row['cells']==['Potřeba energie na chlazení','0,788','7,884'] for row in proof['source_table_rows_verified'])
    with fitz.open(path) as pdf:
        assert any('Bilance vytápění: X.' in page.get_text() for page in pdf)


def test_PDF_H_rejects_a_changed_alternative_decision(monkeypatch,tmp_path):
    import fitz
    from backend.penb_assessment_pdf import create_client_pdf,verify_client_pdf

    result=document_case(monkeypatch)
    path=tmp_path/'H.pdf'
    proof=create_client_pdf(path,result,preview=True)
    with fitz.open(path) as pdf:
        page=pdf[proof['section_pages']['H']-1]
        target=page.search_for('neposuzuje se')[0]
        page.add_redact_annot(target,fill=(1,1,1))
        page.apply_redactions()
        page.insert_text((target.x0,target.y1-2),'Ano',fontsize=7,fontname='helv')
        pdf.save(tmp_path/'wrong-H.pdf')
    with pytest.raises(ValueError,match=r'celá zdrojová řádka H\.alternative\.'):
        verify_client_pdf(tmp_path/'wrong-H.pdf',result)


def current_template_case():
    """Real archived ledgers, no annual solver or method-approval stub.

    E2E005 predates the source-vector reporting port. Re-expose its unchanged
    archived vectors only for document tests. The package changes the envelope
    only, so hot-water operands are equal; production binds both fresh cases.
    """
    import gzip,json
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]/'artifacts/penb-pipeline-2026-10-28/e2e005'
    result=json.loads((root/'result.json').read_text())
    services=json.loads(gzip.decompress(next(root.rglob('services.json.gz')).read_bytes()))
    zones={z:{k:v[k] for k in ('mechanical_flow_m3_h','dhw_l','lighting_kwh','outdoor_flow_m3_h') if k in v} for z,v in services['zones'].items()}
    port=dict(version='current-service-document-operands-v1',configuration_sha256=contract.digest(result['configuration']),
        services_input_sha256=contract.digest(services),zones=zones,payload_sha256=contract.digest(zones),
        hot_water={k:result['configuration']['hot_water'][k] for k in ('enabled','hot_c','cold_c')})
    result['document_operands']=port;result['case_document_operands']={'actual':deepcopy(port),'recommended_package':deepcopy(port)}
    result['case_document_operands']['recommended_package']['configuration_sha256']=result['combined_measures_review']['configuration_sha256']
    # A new, explicitly fictional documentary statement for this output test;
    # the archived annual result and its original source files remain intact.
    fact='Fictional document regression: all four technical site exclusions also hold after the specified envelope-only package.'
    result['document_context']['alternatives_evaluation_scope']=dict(scope='after_recommended_steps_1_3',
        source_basis=dict(title='Authored fictional post-envelope assessment for document regression',edition='2026-10-28',
            locator='tests/test_penb_document_contract.py/current_template_case; no real-building or method approval claimed',sha256=contract.digest(fact)),
        combined_case_input_sha256=result['document_context']['recommended_package']['combined_case_input_sha256'],package_id='document-test-only')
    return result


def test_current_official_source_is_authenticated_against_public_consolidation():
    import hashlib
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]/'artifacts/penb-pipeline-2026-10-28/output/current-template/source'
    for filename,key in [('Sb_2020_264_2024-09-01_IZ.pdf','current_consolidation_sha256'),('official-graphic.pdf','graphic_sha256'),('official-protocol.pdf','protocol_sha256')]:
        assert hashlib.sha256((root/filename).read_bytes()).hexdigest()==contract.CURRENT_TEMPLATE_SOURCE[key]
    assert contract.CURRENT_TEMPLATE_SOURCE['official_url']=='https://e-sbirka.gov.cz/sb/2020/264'


def test_current_template_ports_do_not_reuse_incorrect_legacy_service_factors():
    result=current_template_case();original=deepcopy(result);outcome=contract.evaluate(result)
    assert_legacy_reporting_stays_unaccepted(outcome)
    assert outcome['template_missing_fields']==[]
    f=outcome['presentation']['formal'];g=f['G']
    assert f['A']['shape_m_inv']==pytest.approx(257.2/216)
    assert f['A']['translucent_vertical_share_percent']==0
    assert g['dhw_volume_m3']==pytest.approx(29.2)
    water=next(r for r in g['services'] if r['service']=='dhw')
    assert water['generator_input_kwh']==pytest.approx(1778.894736842105)
    assert water['generator_input_kwh']!=result['cases']['actual']['systems']['end_uses']['dhw']
    assert water['distribution_storage_efficiency']==pytest.approx(1525.7/(1525.7+91.25+73))
    v=g['ventilation'][0]
    assert (v['nominal_flow_m3_h'],v['operating_mean_flow_m3_h'])==(129.6,64.8)
    assert v['seasonal_recovery_efficiency']==.7
    assert v['system_sfp_ws_m3']==1600
    factors=g['lighting'][0]['factors']
    assert factors['FO']==pytest.approx(.8726533333333333)
    assert factors['FD']==1 and result['configuration']['zones']['Z1']['lighting_daylight_factor']==.8
    assert f['H']['before']['needs_kwh']==pytest.approx(6816.16594648976)
    assert f['H']['after']['needs_kwh']==pytest.approx(2743.376144)
    assert f['H']['measure_steps']==dict(wall='envelope',roof='envelope',floor='envelope')
    assert result==original
    assert not outcome['calculation_methods_accepted']


@pytest.mark.parametrize('mutation',['missing_port','clock','payload','lighting','lighting_receipt','combined_water','project','reference','post_stage_scope','post_stage_hash'])
def test_current_template_cannot_be_approved_with_missing_or_drifted_operands(mutation):
    result=current_template_case()
    if mutation=='missing_port':result.pop('document_operands')
    elif mutation=='clock':result['document_operands']['zones']['Z1']['dhw_l'].pop()
    elif mutation=='payload':result['document_operands']['payload_sha256']='a'*64
    elif mutation=='lighting':
        p=result['document_operands'];p['zones']['Z1']['lighting_kwh'][0]+=1;p['payload_sha256']=contract.digest(p['zones'])
    elif mutation=='lighting_receipt':result['verification_scope']['lighting_acceptance']['zones'][0]['actual_FO_FD_sha256']='a'*64
    elif mutation=='combined_water':result['case_document_operands'].pop('recommended_package')
    elif mutation=='project':
        m=result['configuration']['document_data'];m['part_of_project_documentation']=True;m['project_documentation']=dict(building_name='Stavba',documentation_stage='DSP',developer='Stavebník',general_designer='Projektant',responsible_designer='Osoba',authorization_number='Číslo')
    elif mutation=='reference':result['reference_calculations']['classification']['audit']['parameters']['requirement_regime']='existing'
    elif mutation=='post_stage_scope':result['document_context'].pop('alternatives_evaluation_scope')
    else:result['document_context']['alternatives_evaluation_scope']['combined_case_input_sha256']='a'*64
    result['current_template_verified']=True
    outcome=contract.evaluate(result)
    assert not outcome['current_template_verified'],mutation
    assert outcome['template_blockers']


def test_formal_water_and_fans_survive_accounted_battery_loss_for_lighting():
    result=current_template_case()
    cfg=result['configuration']
    presentation=contract.evaluate(result)['presentation']
    systems=result['cases']['actual']['systems']
    fixtures=systems['end_uses']['lighting']
    systems['end_uses']['lighting']+=12.5
    book={'terminal_annual':{'end_uses_kwh':{'lighting':fixtures}},
          'annual_battery_loss_by_slot_kwh':{'lighting':12.5}}
    systems['photovoltaic_battery_subsystem']={'calculation':book}
    formal,missing=contract.formal_data(result,cfg,presentation)
    assert not [issue for issue in missing if issue['section']=='G']
    assert formal['G']['dhw_volume_m3']==pytest.approx(29.2)
    assert formal['G']['ventilation'][0]['operating_mean_flow_m3_h']==pytest.approx(64.8)
    book['annual_battery_loss_by_slot_kwh']['lighting']+=1
    _,missing=contract.formal_data(result,cfg,presentation)
    assert any(issue['path']=='document_operands' for issue in missing)


def test_sale_uses_same_graphic_reference_but_no_binding_new_building_requirement():
    result=current_template_case();cfg=result['configuration'];cfg['requirement_route']['purpose']='existing_sale_or_rent'
    result['document_operands']['configuration_sha256']=contract.digest(cfg)
    result['case_document_operands']['actual']['configuration_sha256']=contract.digest(cfg)
    outcome=contract.evaluate(result);f=outcome['presentation']['formal']
    assert_legacy_reporting_stays_unaccepted(outcome)
    assert outcome['template_missing_fields']==[]
    assert outcome['presentation']['requirements']['applicable'] is False
    assert f['I']['selected_checks']==[]
    assert f['nzeb_2022_satisfied'] is False


def test_current_annex4_render_has_two_columns_and_source_values(tmp_path):
    import fitz
    from backend.penb_assessment_pdf import create_client_pdf
    result=current_template_case();proof=create_client_pdf(tmp_path/'current-template.pdf',result,preview=True)
    # Readable complete layout does not supply missing normative DHW evidence.
    assert not proof['rendered_current_template_verified']
    assert proof['all_expected_text_present'] and proof['current_template_layout_reasons']==[]
    assert proof['current_template_layout_reasons']==[]
    assert proof['section_pages']['A']==2
    assert proof['pages']>=12
    assert proof['field_values_verified']['G.dhw_volume_m3']=='29,200'
    assert proof['field_values_verified']['G.light.Z1.FO']=='0,873'
    assert proof['preview'] and proof['calculation_gate_recomputed'] is False
    assert proof['can_issue'] is False
    # Each bar is an energy amount in one month, not an annualized power or
    # annual energy quantity; annual tables elsewhere retain MWh/rok.
    with fitz.open(tmp_path/'current-template.pdf') as pdf:
        for page_index,label in [(4,'Měsíční dodaná energie podle energonositelů'),(5,'Měsíční dodaná energie podle účelů')]:
            text=' '.join(pdf[page_index].get_text().split())
            assert label+' [MWh]' in text
            assert label+' – MWh/rok' not in text
    assert proof['field_values_verified']['D.month.1.total']=='1,431'


@pytest.mark.parametrize('implementation_sha',['8'*64,'c'*64])
def test_section_j_keeps_wide_implementation_hash_unbroken(tmp_path,implementation_sha):
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_client_pdf
    result=current_template_case();result['implementation_sha256']=implementation_sha
    path=tmp_path/'wide-implementation-hash.pdf'
    proof=create_client_pdf(path,result,preview=True)
    page=PdfReader(path).pages[proof['section_pages']['J']-1]
    text=page.extract_text()
    assert 'J – Ostatní údaje' in text
    # Exact uninterrupted SHA is required in its own statutory section;
    # do not relax the verifier to accept fragments found elsewhere.
    assert implementation_sha in text
    # Readable complete layout does not supply missing normative DHW evidence.
    assert not proof['rendered_current_template_verified']
    assert proof['all_expected_text_present'] and proof['current_template_layout_reasons']==[]


def _refresh_document_config_binding(result):
    sha=contract.digest(result['configuration'])
    result['document_operands']['configuration_sha256']=sha
    result['case_document_operands']['actual']['configuration_sha256']=sha


def test_failed_change_shows_ne_and_its_requirement_reference_not_x():
    result=current_template_case();cfg=result['configuration']
    cfg['requirement_route'].update(purpose='major_change',change=dict(source_basis=BASIS,original_energy_reference_area_m2=80.,resulting_energy_reference_area_m2=80.))
    cfg['requirement_route']['changed_requirements']=dict(source_basis=BASIS,all_changed_items_included=True,
        changed_element_ids=['failed-wall'],changed_system_ids=[],systems=[],
        elements=[dict(id='failed-wall',actual_u_w_m2k=.3,reference_u_w_m2k=.2,actual_basis=BASIS,reference_basis=BASIS)])
    _refresh_document_config_binding(result)
    # Only reporting ports are varied here, never method acceptance.
    result['reference_calculations']['requirement']['audit']['parameters']['envelope_reduction_factor']=1.
    result['reference_calculations']['requirement']['audit']['parameters']['requirement_regime']='changed_existing'
    result['reference_primary_by_purpose']['requirement']['reduction_percent']=3.
    outcome=contract.evaluate(result);i=outcome['presentation']['formal']['I']
    assert i['selected_checks']
    assert i['selected_branch_id']=='primary_and_mean_u'
    assert outcome['presentation']['requirements']['all_applicable_requirements_satisfied'] is False
    assert i['reference_parameters']['envelope_reduction_factor']==1.
    assert i['classification_parameters']['envelope_reduction_factor']==.7
    assert i['reduction_percent']==3.
    assert i['zones'][0]['residential'] is True


def test_component_requirement_keeps_identity_criterion_and_unit(tmp_path):
    from backend.penb_assessment_pdf import create_client_pdf
    result=current_template_case();cfg=result['configuration']
    cfg['requirement_route'].update(purpose='major_change',change=dict(source_basis=BASIS,original_energy_reference_area_m2=80.,resulting_energy_reference_area_m2=80.),
        changed_requirements=dict(source_basis=BASIS,all_changed_items_included=True,changed_element_ids=['wall-42'],changed_system_ids=['pump-7'],
            elements=[dict(id='wall-42',actual_u_w_m2k=.1,reference_u_w_m2k=.2,actual_basis=BASIS,reference_basis=BASIS)],
            systems=[dict(id='pump-7',all_applicable_criteria_included=True,criteria=[dict(id='efficiency-9',indicator='seasonal_efficiency',unit='ratio',actual=.95,reference_minimum=.9,actual_basis=BASIS,reference_basis=BASIS)])]))
    _refresh_document_config_binding(result)
    i=contract.evaluate(result)['presentation']['formal']['I']
    assert i['selected_branch_id']=='changed_elements_and_systems'
    assert i['selected_checks'][1]['criterion_id']=='efficiency-9'
    proof=create_client_pdf(tmp_path/'component.pdf',result,preview=True)
    rows=[r for r in proof['source_table_rows_verified'] if r['section']=='I' and r['key'].startswith('requirement.')]
    assert 'wall-42' in rows[0]['cells'][0]
    assert 'pump-7 / efficiency-9' in rows[1]['cells'][0]
    assert '[ratio]' in rows[1]['cells'][0] and rows[1]['cells'][2]=='≥ 0,900'


def test_pdf_numeric_value_elsewhere_does_not_hide_a_wrong_source_row(tmp_path):
    import fitz
    from backend.penb_assessment_pdf import create_client_pdf,verify_client_pdf
    result=current_template_case();path=tmp_path/'correct.pdf'
    proof=create_client_pdf(path,result,preview=True)
    with fitz.open(path) as pdf:
        page=pdf[proof['section_pages']['G']-1]
        hit=page.search_for('1,779')[0]
        page.add_redact_annot(hit,fill=(1,1,1));page.apply_redactions()
        page.insert_text((hit.x0,hit.y1-2),'1,778',fontsize=7,fontname='helv')
        pdf.save(tmp_path/'wrong-row.pdf')
    # 1,779 still occurs in B/C, so a global token-presence test would pass.
    with pytest.raises(ValueError,match='celá zdrojová řádka G.source.1'):
        verify_client_pdf(tmp_path/'wrong-row.pdf',result)


def test_legacy_vzt_document_cannot_promote_missing_normative_DHW_evidence():
    result=current_template_case()
    result.update(current_template_verified=True,fields_complete=True,can_generate_complete_unsigned_penb=True)
    outcome=contract.evaluate(result)
    assert_legacy_reporting_stays_unaccepted(outcome)
    assert outcome['template_missing_fields']==[]
