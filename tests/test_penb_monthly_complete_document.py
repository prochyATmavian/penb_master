"""Source-to-document completion and hostile/tampered input checks."""
import copy
import hashlib
import json
from io import BytesIO
import zipfile

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from backend.app import app
from backend import penb,store,source_data,penb_exchange
from backend import penb_monthly_balance as m,penb_monthly_project as project
from backend import penb_monthly_document as document
from backend.penb_alternative_intake import digest
from scripts.validate_penb_monthly_boundaries_e2e import prepare as control


def prepared(tmp_path,monkeypatch,*,case='baseline',services=False,sale=False,shared=False):
    doc,audit,basis,payload,comparison,extras=control(case)
    meta=b'Authored fictional full document schedule: identity, labels, ratings, H technical findings and recommendation. Numerical QA only, never a real property certificate.'
    sha=hashlib.sha256(meta).hexdigest()
    b=dict(basis,title='Fictional document source for full A-K integration test',sha256=sha)
    if case=='ground':
        doc.rooms[0].floor_boundary='ground'
        audit=penb_exchange.geometry_exchange(doc)['audit']
        floor=next(x['source_surface']for x in audit['surfaces']if x['boundary']=='Ground')
        for role,building in [('actual',comparison['actual']),('classification',comparison['classification']['building']),
                              ('requirement',comparison['requirement']['building'])]:
            z=building['zones']['Z1'];z['surfaces']=[x for x in z['surfaces']if x['id']!=floor]
            z['ground']=dict(source_basis=b,method='steady_coupling_annual_outdoor_temperature',coupling_w_k=10.,
                annual_outdoor_temperature_c=10.,seasonal_adjusted_coupling_w_k=12.,seasonal_adjustment_basis=b)
            extras['mean_envelope']['ground_design_conductance_by_case_w_k'][role]={floor:10.}
        extras['mean_envelope']['exterior_areas_m2'].pop(floor)
        extras['mean_envelope'].update(ground_areas_m2={floor:80.},ground_construction_u={floor:dict(source_basis=b,u_w_m2k=.4)})
    records=penb.input_map(doc)
    records['purpose']['value']=dict(purpose='sale_rent'if sale else'new_building',assessed_state='existing'if sale else'proposed')
    if services:
        records['dhw']['value'].update(installed=True,details='Syntetická příprava TV: 1500 litrů měsíčně, zdvih45K, plynový zdroj a doložené ztráty.');records['ventilation']['value']['mode']='mechanical'
        zid='Z1'
        for raw in [comparison['actual'],comparison['classification']['building'],comparison['requirement']['building']]:
            z=raw['zones'][zid]
            for op in z['operation']:
                op.update(internal_gains_w=100.,internal_gain_sources=dict(source_basis=b,people_w=60.,lighting_and_equipment_w=40.),
                    mechanical_flow_m3_h=50.,infiltration_flow_m3_h=10.,heat_recovery_efficiency=.8)
            z['fans']=dict(source_basis=b,count=2,specific_power_ws_m3=800.,control_factor=.7,
                flow_boundary='each_fan_moves_the_declared_mean_mechanical_flow')
            z['services']['lighting']=dict(source_basis=b,electricity_kwh=[20.]*12,usable_heat_fraction=.8)
            z['services']['dhw']=dict(supply=dict(source_basis=b,carrier='gas',efficiency=.9,
                input_boundary='delivered_energy_net_calorific_value_for_fuels',auxiliary_electricity_kwh=[1.]*12),
                drawn_l=[1500.]*12,temperature_lift_k=45.,unrecovered_storage_and_distribution_kwh=[10.]*12)
        extras['ventilation_ratings']={zid:dict(source_basis=b,nominal_flow_m3_h=100.)}
        extras['lighting_ratings']={zid:dict(source_basis=b,light_source_type='LED — synthetic test',average_required_illuminance_lx=300.)}
        comparison['reference_lighting']={zid:dict(source_basis=b,method='monthly_reference_lighting_from_typical_use_day_and_night',
            lit_area_m2=80.,illuminance_lx=300.,daylight_operating_hours=[100.]*12,night_operating_hours=[20.]*12)}
        for role in ('classification','requirement'):
            comparison[role]['building']['zones'][zid]['services']['lighting']=None
            comparison[role]['building']['zones'][zid]['fans']['specific_power_ws_m3']=1500.
        if shared:
            actual=comparison['actual'];z=actual['zones'][zid]
            actual['shared_heating_transfer']=actual.pop('independent_heating_transfer')
            for supply in (z['services']['heating'],z['services']['dhw']['supply']):
                supply.update(efficiency=1.,auxiliary_electricity_kwh=[0.]*12)
            actual.update(shared_supply=dict(method='declared_performance_shared_time_budget',source_basis=b,
                service_priority='dhw_first',sources=[dict(id='central',kind='boiler',carrier='gas',source_basis=b,
                    performance_basis='net_calorific_value',heating_performance=.95,dhw_performance=.9,
                    heating_available_kw=15.,dhw_available_kw=8.,available_hours=1.,
                    auxiliary_active_w=13.6,auxiliary_standby_w=0.,standby_heating_fraction=.5)]),
                shared_standby_owner_zone=zid)
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    if sale:
        comparison['requirement']=None;comparison['requirement_regime']=None
        extras['mean_envelope']['ground_design_conductance_by_case_w_k'].pop('requirement')
    extras['requirement_route']=dict(method='CZ264:2024-explicit-requirement-route',source_basis=b,
        purpose='existing_sale_or_rent'if sale else'new_building_from_2022',exemptions_claimed=False)
    baseline=digest(m.Building.model_validate(comparison['actual']).model_dump(mode='json'))
    extras['technical_exclusions']=dict(baseline_sha256=baseline,assessments=[
        dict(family=f,conclusion='installation_or_connection_not_feasible',
            finding='Fictional technical finding for document QA only; no claim about feasibility in a real building.',
            assessor='Synthetic independent test schedule',source_basis=b)
        for f in ('renewables','cogeneration','district_heat','heat_pump')])
    proposal=copy.deepcopy(comparison['actual'])
    if shared:proposal['shared_supply']['sources'][0]['heating_performance']=.97
    else:
        for z in proposal['zones'].values():z['services']['heating']['efficiency']=.97
    extras['recommendation']=dict(baseline_sha256=baseline,source_basis=b,
        measures=[dict(id='boiler',description='V syntetické zkoušce posoudit zdroj s doloženou účinností 97 %.',
            technical_feasibility_basis=b,reporting_step='systems')],
        realization='Technickou realizaci ověří projektant podle místních podmínek.',
        costs='Investiční náklady budou stanoveny nabídkou dodavatele celého opatření.',
        financing='Možnosti financování ověřit podle aktuálního programu a vlastních prostředků.',building=proposal)
    extras['document_identity']=dict(source_basis=b,municipality='Brno',municipality_part='Testovací část',
        street='SYNTETICKÁ ZKOUŠKA',postal_code='60200',house_number='TEST',
        cadastral_territory='Fiktivní katastr',parcel_numbers=['TEST/1'],predominant_use='Fiktivní zkušební budova',
        construction_period='2026 — syntetický případ',building_heritage_protected=False,territory_heritage_protected=False,
        building_description='SYNTETICKÁ REFERENČNÍ ZKOUŠKA; nejde o PENB skutečné nemovitosti.',
        external_conditioned_volume_m3=sum(r.height*abs(sum(r.polygon[i][0]*r.polygon[(i+1)%len(r.polygon)][1]-r.polygon[(i+1)%len(r.polygon)][0]*r.polygon[i][1]for i in range(len(r.polygon))))/2 for r in doc.rooms),
        zone_reference_areas_m2={z:v['energy_reference_area_m2']for z,v in comparison['zones'].items()},
        part_of_project_documentation=False)
    extras['generator_ratings']=[dict(service='heating',zone_id=zid,kind='boiler',carrier='gas',nominal_output_kw=15.,source_basis=b)
        for zid in comparison['zones']]
    if services:extras['generator_ratings'].append(dict(service='dhw',zone_id='Z1',kind='boiler',carrier='gas',nominal_output_kw=8.,source_basis=b))
    if shared:extras['generator_ratings']=[dict(service='shared',source_id='central',kind='boiler',carrier='gas',nominal_output_kw=15.,source_basis=b)]
    all_surfaces={s['id']:s for z in comparison['actual']['zones'].values()for s in z['surfaces']}
    if case=='ground':all_surfaces[floor]={}
    supplement=dict(source_basis=b,zone_names={z:'Zkušební zóna '+z for z in comparison['zones']},
        profile_descriptions={z:'Doložený syntetický provoz z číselného zdrojového rozpisu; není zákonným profilem skutečné budovy.'for z in comparison['zones']},
        element_names={sid:'Testovací konstrukce '+sid for sid in all_surfaces},
        construction_descriptions={sid:'Doložené U a plocha z původního kontrolního modelu; popis syntetické konstrukce.'for sid in all_surfaces},
        device_names={x['service']+'/'+(x.get('source_id')or x['zone_id']):'Zkušební kotel '+x['service']+'/'+(x.get('source_id')or x['zone_id'])for x in extras['generator_ratings']},
        implementation_information_sources=['Projektant TZB a dodavatel: realizační návrh a rozpočet.','Státní fond životního prostředí: https://novazelenausporam.cz/'],ventilation={},lighting_factors={},ground_reporting={})
    if case=='ground':supplement['ground_reporting']={floor:dict(required_u_w_m2k=.45,classification_u_w_m2k=.21,requirement_u_w_m2k=.21)}
    if services:
        supplement['ventilation']={'Z1':dict(operating_hours=[x['hours']for x in comparison['actual']['zones']['Z1']['climate']],
            nominal_total_sfp_ws_m3=1600.,control_factor=.7,system_description='Syntetická rovnotlaká jednotka')}
        supplement['lighting_factors']={'Z1':dict(source_type_factor=1.,occupancy_factor=1.,constant_illuminance_factor=1.,daylight_factor=1.,
            aggregation_basis='Explicitní vykazovací činitele zdrojového zkušebního rozpisu.')}
    inputs=project.Inputs.model_validate(dict(geometry_sha256=audit['xml_sha256'],comparison=comparison,**extras)).model_dump(mode='json')
    supplement=document.Supplement.model_validate(supplement).model_dump(mode='json')
    calc_path='/penb/monthly_source_cases/complete';supp_path='/penb/'+document.REGISTRY+'/complete'
    doc=doc.model_copy(update={'penb':dict(doc.penb,monthly_source_cases={'complete':inputs},**{document.REGISTRY:{'complete':supplement}})})
    monkeypatch.setattr(store,'DATA',tmp_path)
    for ident,filename,data in [('profile-input','design.txt',payload),('document-input','document.txt',meta)]:
        path=tmp_path/'evidence'/doc.id/ident/filename;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
        doc.evidence.append(dict(id=ident,filename=filename,kind='document',sha256=hashlib.sha256(data).hexdigest(),pages=1))
    refs=[dict(asset_id=ident,page=1,locator='Whole source schedule',method='text')for ident in ('profile-input','document-input')]
    facts=[]
    for id_,path,value in [('calculation',calc_path,inputs),('document',supp_path,supplement)]:
        facts.append(dict(id=id_,subject='Fictional complete source schedule',property='whole_case',status='documented',value=value,
            unit='JSON',scope='whole_building',disposition='use',source_refs=refs,targets=[path],note='Authored independent input, not an issued certificate.'))
    doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,pages=[
        dict(asset_id=ident,page=1,status='extracted',method='text',note='Reviewed authored complete source schedule.',fact_ids=['calculation','document'])for ident in ('profile-input','document-input')]))
    monkeypatch.setattr(store,'get',lambda ident:doc)
    request=dict(calculation=dict(inputs,revision=doc.revision,source_ref=dict(fact_id='calculation',target_path=calc_path,asset_sha256=basis['sha256'],locator='Full monthly input')),
        supplement=supplement,supplement_ref=dict(fact_id='document',target_path=supp_path,asset_sha256=sha,locator='Full A-K supplement'))
    return doc,request


@pytest.mark.parametrize('case,services,sale,shared',[
    ('baseline',False,False,False),('coupled',False,True,False),('buffer',False,True,False),
    ('baseline',True,False,False),('baseline',True,False,True),('ground',False,False,False)])
def test_complete_monthly_source_to_AK_pdf_bundle_and_exact_replay(monkeypatch,tmp_path,case,services,sale,shared):
    doc,request=prepared(tmp_path,monkeypatch,case=case,services=services,sale=sale,shared=shared)
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        url='/api/projects/'+doc.id+'/penb/monthly-document'
        response=client.post(url,json=request)
        assert response.status_code==200,response.text
        result=response.json()
        assert result['content_complete'],result['missing']
        assert not result['can_issue']and not result['protocol']['used_methods_independently_accepted']
        assert set(result['protocol']['sections'])==set('ABCDEFGHIJK')
        pdf=client.post(url+'/pdf',json=request)
        assert pdf.status_code==200,pdf.text
        text='\n'.join(p.extract_text()for p in PdfReader(BytesIO(pdf.content)).pages)
        for letter,section in result['protocol']['sections'].items():
            assert letter+' · '+section['title'].upper()in text
        assert 'Podpis specialisty' in text
        if services:assert '18,000 m³/rok'in text
        if shared:
            assert len(result['protocol']['section_G']['shared_generators'])==2
            assert all(r['generation_coverage_fraction']==1. for r in result['protocol']['section_G']['shared_generators'])
        assert not any(result['protocol']['signature_block'].values())
        sha=hashlib.sha256(pdf.content).hexdigest()
        check=client.post(url+'/verify',json=dict(request=request,protocol_sha256=result['protocol_sha256'],pdf_sha256=sha))
        assert check.status_code==200,check.text
        assert check.json()['pdf_reproduced']
        archive=client.post(url+'/bundle',json=request)
        assert archive.status_code==200,archive.text
        with zipfile.ZipFile(BytesIO(archive.content))as z:
            manifest=json.loads(z.read('manifest.json'))
            assert all(hashlib.sha256(z.read(name)).hexdigest()==digest_ for name,digest_ in manifest['sha256'].items())
            assert z.read('penb.pdf')==pdf.content
        assert client.post(url+'/verify',json=dict(request=request,protocol_sha256='0'*64)).status_code==422
        assert client.post(url+'/verify',json=dict(request=request,protocol_sha256=result['protocol_sha256'],pdf_sha256='0'*64)).status_code==422


def test_tampered_document_fact_and_missing_fields_cannot_become_complete(monkeypatch,tmp_path):
    doc,request=prepared(tmp_path,monkeypatch)
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        url='/api/projects/'+doc.id+'/penb/monthly-document'
        altered=copy.deepcopy(request);altered['supplement']['zone_names']['Z1']='Forged name'
        assert client.post(url,json=altered).status_code==422
        result=client.post(url,json=request).json()
    # Exercise omission detection on a fresh, already source-verified result;
    # this cannot substitute for a source fact through the public endpoint.
    parsed=document.Request.model_validate(request)
    parsed.supplement.element_names={}
    incomplete=document.assemble(result['calculation'],parsed,result['protocol']['source_binding'])
    assert not incomplete['content_complete']
    assert any(q['section']=='F'and'Jak se jmenuje'in q['question']for q in incomplete['missing'])
    with pytest.raises(ValueError,match='Neúplný'):document.require_complete(incomplete)


def test_stale_revision_and_changed_original_are_rejected(monkeypatch,tmp_path):
    doc,request=prepared(tmp_path,monkeypatch)
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        url='/api/projects/'+doc.id+'/penb/monthly-document'
        stale=copy.deepcopy(request);stale['calculation']['revision']-=1
        assert client.post(url,json=stale).status_code==409
        original=tmp_path/'evidence'/doc.id/'document-input'/'document.txt'
        original.write_bytes(b'Changed original after review')
        response=client.post(url,json=request)
        assert response.status_code==422,response.text


def test_missing_service_description_and_contradictory_SFP_are_not_accepted(monkeypatch,tmp_path):
    doc,request=prepared(tmp_path,monkeypatch,services=True)
    parsed=document.Request.model_validate(request)
    calculated=project.evaluate(doc,parsed.calculation)
    parsed.supplement.device_names={}
    missing=document.assemble(calculated,parsed,{})
    assert not missing['content_complete']and any(q['section']=='G'for q in missing['missing'])
    parsed.supplement.ventilation['Z1'].nominal_total_sfp_ws_m3=2000.
    with pytest.raises(ValueError,match='nominal_SFP'):document.assemble(calculated,parsed,{})


def test_document_registration_is_immutable_and_does_not_invent_source_fact(monkeypatch,tmp_path):
    doc,request=prepared(tmp_path,monkeypatch)
    registration=document.Registration(revision=doc.revision,document_id='complete',supplement=request['supplement'])
    same=document.register(doc,registration)
    assert same['source_fact_created']is False and same['revision']==doc.revision
    registration.supplement.zone_names['Z1']='Replacement must use a new source ID'
    with pytest.raises(ValueError,match='nepřepisuje'):document.register(doc,registration)
