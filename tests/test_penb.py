"""Synthetic contracts only. These fixtures are never presented as real PENB."""
import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pydantic import ValidationError

from backend import penb,store
from backend.app import app
from backend.models import demo_document
from backend.penb_exchange import geometry_exchange


def declaration(key,value,**kw):
    return dict(key=key,status='documented',value=value,basis='survey',source_note='SYNTHETIC TEST ONLY: surveyed demonstration data.',uncertainty='Test fixture, not a real building.',next_action='Review against actual source before any real calculation.',**kw)


def complete(doc,**changes):
    zones=doc.thermal_zones or doc.rooms;ids=[r.id for r in zones]
    windows=[o.id for r in zones for o in r.openings if o.kind=='window'];doors=[o.id for r in zones for o in r.openings if o.kind=='door']
    data=dict(identity=dict(address='SYNTHETIC TEST',building_identifier='fixture',scope='whole building'),
        purpose=dict(purpose='sale_rent',assessed_state='existing'),geometry=dict(dimension_basis='external',verification='Synthetic surveyed dimensions',north_deg=20,opening_inventory_verified=True,opening_inventory_method='Synthetic fixture contains exactly the tested four openings.'),
        reference_area=dict(value_m2=90,method='Synthetic external survey'),
        zones=dict(assignments=[dict(zone_id=r.id,profile_id='TEST-NONRES',residential=False,conditioned=r.thermal_role=='conditioned') for r in zones]),
        opaque=dict(constructions=[dict(id=k,kind=k,u_w_m2k=.3,method='Synthetic test calculation',zone_ids=ids) for k in ['wall','roof','floor']]),
        openings=dict(types=[a for a in [dict(id='window',kind='window',u_w_m2k=1.1,g_value=.5,method='Synthetic Uw',opening_ids=windows),dict(id='door',kind='door',u_w_m2k=1.4,method='Synthetic Ud',opening_ids=doors)] if a['opening_ids']]),
        bridges=dict(method='synthetic',parameters={'delta_u':.05},justification='Synthetic test only'),
        boundaries=dict(method='synthetic',contacts=['ground','outdoors'],assumptions='Fixture survey'),
        shading=dict(method='synthetic',sources=['fixture'],assumptions='Test only'),
        climate=dict(dataset_id='NOT-REAL-CLIMATE',edition='test',sha256='a'*64,normative_basis='SYNTHETIC normative dataset'),
        profiles=dict(standard='NOT-REAL-STANDARD',edition='test',profile_ids=['TEST-NONRES'],assignments=ids),
        heating=dict(installed=True,generators=[{'fuel':'gas','efficiency':.9}],distribution='Synthetic test'),
        cooling=dict(installed=False),ventilation=dict(mode='natural',details='Synthetic profile'),humidity=dict(installed=False),
        dhw=dict(installed=True,details='Synthetic storage test'),lighting=dict(method='synthetic',details='Test fixture only'),
        renewables=dict(installed=False,produces_electricity=False),
        alternatives=dict(alternatives=['test'],measures=['test'],technical_economic_environmental_assessment='Synthetic fixture only'))
    data.update(changes)
    rows=[]
    for key,v in data.items():
        row=declaration(key,v)
        if key in ['climate','profiles']:row.update(basis='norm',status='normative')
        rows.append(row)
    return penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=rows,engine='deksoft'))


def heating_with_chp():
    from test_penb_chp_annual import profile
    from test_penb_pipeline_technologies import native_case

    case=native_case()
    services=dict(zones={zone.id:dict(residential=False) for zone in case.zones})
    chp=profile(case,services).model_dump(mode='json')
    return dict(installed=True,generators=[{'fuel':'gas','efficiency':.9}],
        distribution='Synthetic test',pipeline_systems={'chp':{'actual':chp}})


@pytest.fixture
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    d=store.save(demo_document('synthetic-penb'))
    return TestClient(app,base_url='http://127.0.0.1:8765'),d


def test_defaults_are_not_normative_and_unknown_unavailable_is_not_zero():
    d=demo_document('test');s=penb.state(d)
    assert not s['ready_for_calculation'] and not s['can_issue'] and len(s['inputs'])==20
    assert all(not r['declared_complete'] for r in s['inputs'])
    row=declaration('opaque',None);row.update(status='unknown',basis='unknown',availability='unavailable')
    d=penb.save_inputs(d,penb.Configuration(revision=0,inputs=[row]))
    assert 'opaque' not in {q['id'] for q in penb.state(d)['questions']}
    with pytest.raises(ValidationError):penb.Input.model_validate({**row,'value':0})
    with pytest.raises(ValidationError):penb.Input.model_validate(declaration('opaque',{'checked':True})|{'source_note':''})
    with pytest.raises(ValueError):penb.save_inputs(d,penb.Configuration(revision=0,inputs=[declaration('opaque',{'checked':True},source_refs=[{'asset_id':'missing'}])]))


def test_geometric_and_source_changes_invalidate_declarations_but_receipt_upload_does_not():
    d=complete(demo_document('test'));assert penb.state(d)['ready_for_calculation']
    sig=penb.signature(d);d.revision+=1
    d.evidence.append(dict(id='external-result',sha256='b'*64,kind='penb_artifact',filename='result.json'))
    assert penb.signature(d)==sig and penb.state(d)['ready_for_calculation']
    d.rooms[0].height+=.2
    assert penb.signature(d)!=sig and not penb.state(d)['ready_for_calculation']
    # Enabling/changing the engine never silently renews old evidence.
    d=penb.save_inputs(d,penb.Configuration(revision=d.revision,inputs=[]))
    assert all(r['status']=='stale' for r in penb.state(d)['inputs'])
    d=demo_document('ref');d.evidence=[dict(id='plan',sha256='a'*64,kind='document',filename='plan.pdf',pages=2)]
    row=declaration('reference_area',dict(value_m2=90,method='External survey'),source_refs=[dict(asset_id='plan',page=2)])
    d=penb.save_inputs(d,penb.Configuration(revision=0,inputs=[row]));assert penb.state(d)['inputs'][3]['declared_complete']
    d.evidence[0]['sha256']='b'*64
    assert penb.state(d)['inputs'][3]['status']=='stale'


def test_input_structure_and_hourly_requirement():
    d=demo_document('test')
    for change in [dict(reference_area={'value_m2':70}),dict(geometry={'dimension_basis':'internal','north_deg':0,'verification':'scan'}),
            dict(zones={'assignments':[{'zone_id':'not-here'}]}),dict(openings={'types':[]}),dict(opaque={'constructions':[]}),dict(profiles={'standard':'fake'})]:
        with pytest.raises(ValueError):complete(d,**change)
    d=complete(d);assert penb.required_timestep(d)=='monthly_or_hourly'
    d=complete(d,renewables=dict(installed=True,produces_electricity=True,details={'pv_kwp':3.8}))
    assert penb.required_timestep(d)=='hourly'
    assert not penb.monthly_unsupported_systems(d)
    state = penb.state(d, include_question_lifecycle=False)
    assert state['hourly_timestep_reasons'] == {'renewables': 'present'}
    chp=complete(demo_document('chp-timestep'),heating=heating_with_chp())
    assert penb.required_timestep(chp)=='hourly'
    assert penb.hourly_timestep_reasons(chp)=={'cogeneration':'electricity_generation_present'}
    assert 'chp' in penb.monthly_unsupported_systems(chp)
    from test_penb_active_ahu_annual import native,profile,coil,steam_parameters
    case,services=native()
    dry=profile(case,services)
    ventilation=dict(mode='mechanical',details='Synthetic test',
        pipeline_systems={'ahu':{'actual':dry.model_dump(mode='json')}})
    assert penb.required_timestep(complete(demo_document('dry-ahu'),ventilation=ventilation))=='monthly_or_hourly'
    cooled=profile(case,services,cooling_coil=coil().model_dump(mode='json'))
    ventilation['pipeline_systems']['ahu']['actual']=cooled.model_dump(mode='json')
    cooled_doc=complete(demo_document('cooled-ahu'),ventilation=ventilation)
    assert penb.required_timestep(cooled_doc)=='hourly'
    assert penb.hourly_timestep_reasons(cooled_doc)=={'cooling':'ahu_cooling_coil_present'}
    humidified=profile(case,services,**steam_parameters())
    ventilation['pipeline_systems']['ahu']['actual']=humidified.model_dump(mode='json')
    humidified_doc=complete(demo_document('humidified-ahu'),ventilation=ventilation)
    assert penb.hourly_timestep_reasons(humidified_doc)=={'humidity':'ahu_humidity_equipment_present'}
    from backend import penb_workflow
    from test_penb_local_cold_main import cold_design
    cold=complete(demo_document('cold-storage-timestep'),cooling=dict(installed=False,
        pipeline_systems={'cold_storage':{'actual':cold_design(case,services)}}))
    assert penb.hourly_timestep_reasons(cold)=={'cooling':'cold_storage_present'}
    for document,group in ((cold,'cooling'),(cooled_doc,'cooling'),(humidified_doc,'humidity')):
        report=penb_workflow.report(document)
        assert any(row['group']==group and row['path']=='installed'
            for row in report['building_inputs']['conflicts'])
        assert not report['calculation']['ready_for_working_preview']


def test_geometry_exchange_closed_schema_and_pairing_without_assumed_u():
    d=demo_document('test');result=geometry_exchange(d);a=result['audit']
    assert a['schema_valid'] and a['space_count']==3 and a['enclosure']['closed']
    assert a['surface_count']+a['paired_source_surfaces']==a['source_surface_count']
    assert a['opening_count']==4 and not a['vendor_import_verified']
    assert len(a['zone_quantities'])==3 and len(a['openings'])==4
    assert all(abs(x['gross_area_m2']-x['opening_area_m2']-x['opaque_area_m2'])<1e-8 for x in a['surfaces'])
    assert 'parameterType="AirVolume"' in result['xml'] and 'parameterType="FloorArea"' in result['xml']
    assert 'U-value' not in result['xml'] and 'IdealLoads' not in result['xml']
    assert 'energet' not in result['xml'] or 'not Czech energy reference area' in result['xml']
    d.rooms=[];result=geometry_exchange(d)
    assert result['xml'] is None and not result['audit']['schema_valid']


def test_api_revision_package_hashes_and_mcp(local):
    c,d=local;base=f'/api/projects/{d.id}/penb'
    schema=c.get('/api/penb/schema');assert schema.status_code==200 and 'calculation' in schema.json()
    result=c.post(base+'/inputs',json={'revision':d.revision,'inputs':[]});assert result.status_code==200
    assert c.post(base+'/inputs',json={'revision':d.revision,'inputs':[]}).status_code==409
    d=store.get(d.id)
    preview=c.post(base+'/preview',json={'revision':d.revision}).json()
    assert c.post(base+'/prepare',json={'revision':d.revision,'preview_sha256':'0'*64}).status_code==422
    r=c.post(base+'/prepare',json={'revision':d.revision,'preview_sha256':preview['preview_sha256']});assert r.status_code==200,r.text
    data=r.json();assert not data['issued_penb'] and data['geometry']['schema_valid']
    with zipfile.ZipFile(io.BytesIO(c.get(data['url']).content)) as z:
        manifest=json.loads(z.read('manifest.json'));assert not manifest['issued_penb']
        assert all(hashlib.sha256(z.read(k)).hexdigest()==v for k,v in manifest['files'].items())
        assert set(['geometry.gbxml','input.json','requirements.json','assessment.json','review.html'])<=set(z.namelist())
    html=c.get(data['review_url']);assert html.status_code==200 and "default-src 'none'" in html.headers['content-security-policy']
    spec=importlib.util.spec_from_file_location('penb_bridge',Path(__file__).resolve().parents[1]/'integrations/mcp_server.py')
    bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    class Context:
        def __enter__(self):return c
        def __exit__(self,*args):pass
    original=bridge.httpx.Client
    try:
        bridge.httpx.Client=lambda **kwargs:Context()
        assert bridge.get_penb_assessment(d.id)['project_id']==d.id
        assert len(bridge.get_penb_requirements()['input_requirements'])==20
        assert bridge.preview_penb_package(d.id,d.revision)['input_sha256']==preview['input_sha256']
        resumed=bridge.prepare_penb_intake('Existing synthetic house',project_id=d.id)
        assert resumed['revision']==d.revision and resumed['assessment']['enabled']
        assert any(x['id']=='penb' and x['required'] for x in resumed['reconstruction_plan']['steps'])
    finally:bridge.httpx.Client=original


def artifacts(c,d):
    out={};pdf=io.BytesIO();writer=PdfWriter();writer.add_blank_page(width=300,height=400);writer.write(pdf)
    for role,name,content in [('protocol','synthetic.pdf',pdf.getvalue()),('native_input','synthetic.xml',b'<test>SYNTHETIC editable input</test>'),('result','synthetic.json',b'{"synthetic":true}')]:
        r=c.post(f'/api/projects/{d.id}/penb/artifacts',data={'revision':str(d.revision),'role':role},files={'file':(name,content)});assert r.status_code==200,r.text
        d=store.get(d.id);out[role]=d.evidence[-1]['id']
        if role=='protocol':
            assert d.evidence[-1]['preview'] is True
            preview=c.get(f'/api/projects/{d.id}/assets/{out[role]}/preview')
            assert preview.status_code==200 and preview.headers['content-type']=='image/jpeg'
    return d,out


def result_data(d,ids):
    return dict(revision=d.revision,input_sha256=penb.signature(d),engine='deksoft',engine_version='SYNTHETIC TEST ONLY',methodology=penb.METHOD,timestep='monthly',scope='whole_building',reference_area_m2=90,
        delivered_kwh_m2a=dict(actual=120,reference=150),nonrenewable_primary_kwh_m2a=dict(actual=140,reference=180),mean_u_w_m2k=dict(actual=.4,reference=.5),monthly_delivered_kwh=[900]*12,
        protocol_asset_id=ids['protocol'],native_input_asset_id=ids['native_input'],result_asset_id=ids['result'],energy_carriers={'gas':10000,'electricity':800},
        uses=dict(heating=9000,cooling=0,ventilation=0,humidity=0,dhw=1600,lighting=200),author_note='SYNTHETIC CONTRACT TEST, not an actual vendor calculation or PENB.')


def test_external_receipt_checks_real_files_energy_balance_and_freshness(local):
    c,d=local;d=store.save(complete(d),expected=d.revision);d,ids=artifacts(c,d);body=result_data(d,ids)
    for edits in [dict(energy_carriers={'gas':1}),dict(uses={'heating':10800}),dict(mean_u_w_m2k={'actual':.4,'reference':0})]:
        with pytest.raises(ValidationError):penb.Calculation.model_validate({**body,**edits})
    for edits in [dict(input_sha256='0'*64),dict(engine='energie'),dict(reference_area_m2=89,delivered_kwh_m2a={'actual':10800/89,'reference':150}),dict(native_input_asset_id=ids['result'])]:
        with pytest.raises(ValueError):penb.record_calculation(d,penb.Calculation.model_validate({**body,**edits}))
    r=c.post(f'/api/projects/{d.id}/penb/calculation',json=body);assert r.status_code==200,r.text
    d=store.get(d.id);s=penb.state(d)
    assert s['calculation_current'] and s['status']=='calculation_received' and not s['can_issue']
    d.evidence[-1]['sha256']='b'*64;assert not penb.state(d)['calculation_current']
    with pytest.raises(ValueError,match='otisk'):penb.verify_calculation(d,penb.Calculation.model_validate(body))
    d=store.get(d.id);d.rooms[0].height+=.1
    assert penb.state(d)['status']=='calculation_stale'


def test_hourly_and_foreign_or_ideal_loads_results_cannot_pass(local):
    c,d=local;d=store.save(complete(d,cooling=dict(installed=True,details={'source':'Synthetic test chiller'})),expected=d.revision)
    d,ids=artifacts(c,d);body=result_data(d,ids)
    with pytest.raises(ValueError,match='hodin'):penb.record_calculation(d,penb.Calculation.model_validate(body))
    for engine in ['custom','EnergyPlus','ideal_loads']:
        with pytest.raises(ValidationError):penb.Calculation.model_validate({**body,'engine':engine})


def test_html_escaping_and_artifact_upload_never_executes_or_accepts_invalid_pdf(local):
    c,d=local;d.name='<img src=x onerror=alert(1)>'
    out=penb.report_html(d,penb.state(d));assert '<img ' not in out and '&lt;img ' in out
    for role,name,content in [('protocol','bad.pdf',b'Not a PDF'),('native_input','evil.py',b'print(1)')]:
        r=c.post(f'/api/projects/{d.id}/penb/artifacts',data={'revision':str(d.revision),'role':role},files={'file':(name,content)})
        assert r.status_code==422
    assert store.get(d.id).revision==d.revision


def test_partial_updates_do_not_renew_stale_zone_assignments_and_invalid_ids_are_422(local):
    c,d=local;d=complete(d);d.rooms[0].id='changed-zone'
    updated=penb.save_inputs(d,penb.Configuration(revision=d.revision,inputs=[declaration('identity',dict(address='Test',building_identifier='synthetic',scope='whole house'))]))
    assert next(r for r in penb.state(updated)['inputs'] if r['key']=='identity')['declared_complete']
    assert next(r for r in penb.state(updated)['inputs'] if r['key']=='zones')['status']=='stale'
    r=c.post(f'/api/projects/{d.id}/penb/inputs',json=dict(revision=d.revision,inputs=[declaration('opaque',dict(constructions=[dict(id='wall',kind='wall',u_w_m2k=.5,method='test',zone_ids=[{}])]))]))
    assert r.status_code==422


def test_known_missing_windows_block_even_otherwise_complete_declarations():
    d=demo_document('test');d.reconstruction={'public_source_review':{'known_gaps':['User reports additional unlocated windows.']}}
    d=complete(d);s=penb.state(d)
    assert not s['ready_for_calculation'] and any(x['code']=='geometry.known_gaps' for x in s['blockers'])


def test_penb_metadata_does_not_change_operational_physical_input():
    from backend.energy_export import input_signature
    d=demo_document('test');sig=input_signature(d)
    d=complete(d)
    assert input_signature(d)==sig


def test_generic_project_edit_cannot_bypass_regulatory_record_validation(local):
    c,d=local;raw=d.model_dump(mode='json');raw['penb']={'inputs':['invalid'],'can_issue':True}
    r=c.put(f'/api/projects/{d.id}',json=raw);assert r.status_code==200
    assert store.get(d.id).penb is None and c.get(f'/api/projects/{d.id}/penb').json()['can_issue'] is False


def test_export_preserves_model_source_originals_but_not_unreferenced_uploads(local):
    c,d=local
    for aid,content in [('used-plan',b'Actual synthetic plan source'),('unrelated',b'Unrelated upload')]:
        folder=store.DATA/'evidence'/d.id/aid;folder.mkdir(parents=True)
        (folder/'note.txt').write_bytes(content)
        d.evidence.append(dict(id=aid,filename='note.txt',kind='document',sha256=hashlib.sha256(content).hexdigest(),bytes=len(content)))
    d.rooms[0].source_ids=['used-plan'];d=store.save(d,expected=d.revision)
    preview=penb.preview(d);bundle=penb.package(d,preview['preview_sha256'])
    with zipfile.ZipFile(io.BytesIO(c.get(bundle['url']).content)) as z:
        assert z.read('sources/used-plan/note.txt')==b'Actual synthetic plan source'
        assert not any('unrelated' in x for x in z.namelist())
