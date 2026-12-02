"""Current seasonal H/DHW -> isolated annual HTTP assessment -> PDF/XML/ZIP.

Synthetic geometry and explicit selected SEI factors exercise the production
path. They are not building defaults or a vendor whole-building acceptance.
No native result is opened or inferred; vendor comparison remains conditional
on a separately verified identical-input contract and completed native run.
"""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import zipfile
from xml.etree import ElementTree as ET

import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def configuration(output):
    from backend.penb_assessment_models import Assessment
    from backend.penb_heat_pump_seasonal import SeasonalHeatPump
    from backend import penb_profiles
    source=ROOT/'artifacts/penb-vendor-full-chain-2026-10-22/own/configuration.json'
    factors=ROOT/'artifacts/penb-seasonal-completion-2026-10-25/systems/arithmetic-examples.json'
    source_audit=ROOT/'artifacts/penb-seasonal-completion-2026-10-25/systems/source-audit.json'
    raw=json.loads(source.read_text())
    contract=dict(schema='seasonal-annual-controlled-input-1',profile='Adm1',residential=False,
        geometry=dict(area_m2=80.,external_volume_m3=216.,length_m=10.,width_m=8.,height_m=2.7,
                      floor_boundary='outdoors',openings=[]),
        constructions={k:dict(u_w_m2k=v['u_w_m2k'],capacity_j_m2k=v['capacity_j_m2k'],
                              mass_class=v['mass_class'],absorptance=v['absorptance']) for k,v in raw['constructions'].items()},
        bridge_delta_u_w_m2k=.05,heating_distribution=.89,heating_emission=.88,
        dhw=dict(enabled=True,hot_c=55.,cold_c=10.,storage_l=0.,pipe_length_m=0.,storage_losses=0.,pipe_losses=0.),
        source_factor_example=dict(url='https://sei.gov.cz/?page_id=3476',nominal_cop=4.6,
            nominal_condition='A2/W35',heating_coefficient=.83,dhw_coefficient=.685,
            heating_operating_factor=3.818,dhw_operating_factor=3.151,
            factor_is_test_input_not_building_default=True,internal_auxiliary_included=True),
        classification_reference='nzeb_2022',requirement_route='existing_sale_or_rent',
        inherited_inputs_source=str(source.relative_to(ROOT)),inherited_inputs_sha256=digest(source),
        factor_example_source=str(factors.relative_to(ROOT)),factor_example_sha256=digest(factors),
        factor_source_audit_sha256=digest(source_audit),
        mpo_profile_payload_sha256=penb_profiles.PROFILE_SHA,mpo_calendar_sha256=penb_profiles.CALENDAR_SHA,
        purpose='Synthetic nonresidential full-path integration; no claim of this equipment being installed in a real building.',
        vendor_comparison='Not performed by this script; requires independently completed identical-input native assessment.')
    dump(output/'input-contract.json',contract)
    basis=dict(title='Explicit synthetic seasonal annual assessment contract',edition='2026-10-25',
               sha256=digest(output/'input-contract.json'),locator='input-contract.json; test input decisions, not building defaults')
    profile=json.loads(factors.read_text())['source_examples']['heating']['input']['profile']
    profile=SeasonalHeatPump.model_validate(profile).model_dump(mode='json')
    for service in ['heating','dhw']:
        profile[service]['applicability_basis']=basis
    raw['address']='SYNTHETICKÁ NEOBYTNÁ KONTROLNÍ BUDOVA80m²'
    raw['purpose']='Controlled current seasonal-factor integration, no legal issuance'
    raw['zones']['Z1'].update(profile_id='Adm1',residential=False,design_units=None,declared_profile=None)
    raw['thermal_bridge_delta_u']=.05
    raw['controlled_bridge_input_basis']=None
    raw['zone_coupling']='uncoupled_iso52016'
    raw['reference_selection_policy']='source_checked_geometry'
    raw['reference_boundary_contexts']={}
    raw['envelope_design']=dict(source_basis=basis,outdoor_temperature_c=-15.,zone_temperatures_c={'Z1':20.})
    raw['document_data']=dict(source_basis=basis,municipality='SYNTHETIC',municipality_part='',street='',house_number='1',
        cadastral_territory='Synthetic territory',parcel_numbers=['1/1'],predominant_use='Synthetic administrative control',
        construction_period='Controlled test, no real construction date',building_heritage_protected=False,
        territory_heritage_protected=False,building_description='Synthetic administrative building for a current isolated annual seasonal heat-pump document-path test.',
        external_conditioned_volume_m3=216.,zone_reference_areas_m2={'Z1':80.},part_of_project_documentation=False)
    raw['requirement_route']=dict(method='CZ264:2024-explicit-requirement-route',source_basis=basis,
                                  purpose='existing_sale_or_rent',exemptions_claimed=False)
    raw['requirement_reference_regime']=None
    raw['heating'].update(kind='heat_pump',carrier='electricity',performance=1.,seasonal_heat_pump=profile,
                           fuel_energy_basis='net_calorific_value',fuel_hhv_lhv_ratio=None)
    raw['hot_water'].update(enabled=True,hot_c=55.,cold_c=10.,storage_l=0.,storage_loss_wh_l_day=0.,
                            pipe_length_m=0.,pipe_loss_wh_m_day=0.)
    raw['hot_water']['generator'].update(kind='heat_pump',carrier='electricity',performance=1.,seasonal_heat_pump=profile,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.,auxiliary_input=None,
        fuel_energy_basis='net_calorific_value',fuel_hhv_lhv_ratio=None)
    raw['include_sensitivity']=False;raw['include_gain_attribution']=False
    raw['source_notes']=['Synthetic controlled annual integration, not a real building or statutory acceptance.',
        'SEI example factors are explicit selected operands only, never defaults or catalogue SCOP.',
        'Adm1 is the official expanded MPO nonresidential profile; no custom hourly matrix.',
        'No vendor annual output is used as an operand; native comparison requires a separate identical-input check.']
    return Assessment.model_validate(raw)


def run(output):
    from backend.models import Document,Room
    from backend import penb_protocol_acceptance
    import fitz
    if output.exists():raise ValueError('Use a new output directory; preserved runs are not overwritten.')
    output.mkdir(parents=True)
    cfg=configuration(output);dump(output/'input-configuration.json',cfg.model_dump(mode='json'))
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1')
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    api='http://127.0.0.1:'+str(port);checks=[]
    def check(name,condition,**extra):
        checks.append(dict(id=name,passed=bool(condition),**extra));dump(output/'checks.json',checks)
        if not condition:raise AssertionError(name)
    with (output/'server.log').open('w') as log:
        server=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/serve_penb_e2e.py'),
            '--data',str(output/'data'),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url=api,timeout=120,trust_env=False) as client:
                for _ in range(200):
                    if server.poll() is not None:raise RuntimeError('Isolated server stopped; inspect server.log')
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise RuntimeError('Isolated server did not start')
                response=client.post('/api/projects',json=dict(name='SYNTHETIC seasonal current annual80m2',demo=False))
                check('isolated_project_created',response.status_code==200)
                created=response.json();pid=created['id']
                doc=Document(id=pid,revision=created['revision'],name='SYNTHETIC Adm1 seasonal80m2',rooms=[
                    Room(id='Z1',name='Administrative control zone',polygon=[(0,0),(10,0),(10,8),(0,8)],height=2.7,
                         floor_boundary='outdoors',origin='manual',notes=['Explicit suspended outside floor; synthetic geometry.'])])
                response=client.put('/api/projects/'+pid,json=doc.model_dump(mode='json'))
                check('geometry_saved',response.status_code==200,error=response.text[:300] if response.status_code!=200 else None)
                doc=Document.model_validate(response.json());dump(output/'project.json',doc.model_dump(mode='json'))
                body=dict(revision=doc.revision,configuration=cfg.model_dump(mode='json'))
                response=client.post(f'/api/projects/{pid}/penb/assessment/preview',json=body)
                check('preview',response.status_code==200,error=response.text[:800] if response.status_code!=200 else None)
                preview=response.json();dump(output/'preview.json',preview)
                check('closed_geometry',preview['geometry']['schema_valid'])
                body.update(preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
                response=client.post(f'/api/projects/{pid}/penb/assessment/run',json=body)
                check('background_started',response.status_code==200,error=response.text[:300] if response.status_code!=200 else None)
                jid=response.json()['id'];start=time.monotonic();last_progress=None
                while time.monotonic()-start<1800:
                    job=client.get('/api/jobs/'+jid).json()
                    if job.get('progress')!=last_progress:
                        print(json.dumps(dict(elapsed_seconds=round(time.monotonic()-start,1),progress=job.get('progress')),ensure_ascii=False),flush=True)
                        last_progress=job.get('progress')
                    if job['status'] in ['complete','failed','interrupted','cancelled']:break
                    time.sleep(.5)
                dump(output/'job.json',job)
                check('annual_job_completed',job['status']=='complete',error=job.get('error'))
                r=job['result']
                for name,url in r['files'].items():
                    response=client.get(url);check('download.'+name,response.status_code==200)
                    (output/name).write_bytes(response.content)
                check('input_revision_unchanged',client.get('/api/projects/'+pid).json()==doc.model_dump(mode='json'))
            check('unsigned_status_preserved',not r['can_issue'] and not r['full_czech_penb_validated'])
            check('specialist_fields_blank',all(v=='' for v in r['protocol']['signature_block'].values()))
            check('protocol_A_to_K',{s['id'] for s in r['protocol']['sections']}==set('ABCDEFGHIJK'))
            s=r['cases']['actual']['systems'];thermal=r['cases']['actual']['thermal']
            check('full_8760_thermal_year',thermal['hours_calculated']==8760)
            for service,factor in [('heating',3.818),('dhw',3.151)]:
                check(service+'.source_factor',math.isclose(s['seasonal_heat_pump_audit'][service]['seasonal_operating_factor'],factor,rel_tol=1e-12))
                check(service+'.no_dynamic_COP_claim',not s['seasonal_heat_pump_audit'][service]['hourly_dynamic_cop_calculated'])
            check('reference_factor_independent',r['cases']['reference']['systems']['seasonal_heat_pump_audit']=={})
            with zipfile.ZipFile(output/'replay.zip') as archive:
                manifest=json.loads(archive.read('manifest.json'))
                check('replay_file_hashes',all(hashlib.sha256(archive.read(name)).hexdigest()==sha for name,sha in manifest['files'].items()))
                physical=json.loads(gzip.decompress(archive.read('actual-input.json.gz')))
                services=json.loads(gzip.decompress(archive.read('services.json.gz')))
            check('ordinary_geometry_adapter',len(physical['zones'])==1 and physical['zones'][0]['floor_area_m2']==80.)
            check('official_MPO_Adm1_profile',services['zones']['Z1']['profile_id']=='Adm1' and not services['zones']['Z1']['residential'])
            check('hourly_profiles_not_constant',len({h['internal_gains_w'] for h in physical['zones'][0]['hours']})>1)
            expected_heating_unit=thermal['annual_heating_need_kwh']/(.89*.88)/3.818
            expected_water_unit=math.fsum(services['zones']['Z1']['dhw_l'])*4.18*(55.-10.)/3600/3.151
            heating_unit=math.fsum(z['heating_generator_input_kwh'] for z in s['zones'].values())
            dhw_unit=math.fsum(z['dhw_generator_input_kwh'] for z in s['zones'].values())
            check('heating_energy_identity',math.isclose(heating_unit,expected_heating_unit,rel_tol=1e-10))
            check('DHW_energy_identity',math.isclose(dhw_unit,expected_water_unit,rel_tol=1e-10))
            check('actual_environmental_input_positive',s['carriers']['ambient']>0)
            check('energy_ledger_closed',s['maximum_carrier_use_balance_error_kwh']<1e-8)
            tables=penb_protocol_acceptance.energy_tables(r);dump(output/'presentation-energy-tables.json',tables)
            check('B_C_D_presentation_data',all(tables['data_available'].values()))
            xml=ET.parse(output/'enex-draft.xml').getroot();audit=json.loads((output/'enex-export-audit.json').read_text())
            check('local_XML_draft_export',xml.tag=='penb' and audit['can_submit'] is False and not audit['xsd_validation_performed'])
            with fitz.open(output/'report.pdf') as pdf:
                texts=[p.get_text() for p in pdf];full='\n'.join(texts)
                check('two_graphic_pages',all('PRACOVNÍ GRAFICKÝ SOUHRN PENB' in t for t in texts[:2]))
                check('B_C_D_F_G_rendered',all(t in full for t in ['B / Celková dodaná energie','C / Neobnovitelná primární energie',
                    'D / Roční průběh dodané energie','F / Obálka budovy','G / Technické systémy budovy']))
                check('no_footer_only_pages',all(len(t.strip().splitlines())>2 for t in texts))
                check('seasonal_factors_in_pdf','3,818' in full and '3,151' in full)
                page_count=len(pdf)
            summary=dict(schema='seasonal-document-path-verification-1',reviewed_on='2026-10-25',checks=len(checks),passed=sum(c['passed'] for c in checks),
                current_implementation_sha256=r['implementation_sha256'],configuration_sha256=r['configuration_sha256'],
                model_sha256=r['model_sha256'],input_contract_sha256=digest(output/'input-contract.json'),
                own_calculation=dict(performed=True,transport='ordinary isolated HTTP assessment worker',
                    complete_thermal_hours=8760,profile='MPO Adm1',residential=False,pdf_pages=page_count,
                    annual_heating_need_kwh=thermal['annual_heating_need_kwh'],annual_delivered_kwh=s['annual_delivered_kwh'],
                    annual_nonrenewable_primary_kwh=s['annual_nonrenewable_primary_kwh'],carriers_kwh=s['carriers'],
                    unit_electricity_kwh=dict(heating=heating_unit,dhw=dhw_unit),energyplus_used=False),
                vendor_conditional_check=dict(performed=False,new_DEKSOFT_native_result_obtained=False,new_Energie_native_result_obtained=False,
                    reason='Requires completed native runs and verified identical geometry, climate, Adm1 calendar, bridge allowance, source factors and H/DHW loss/auxiliary settings.',
                    numerical_agreement_claimed=False),
                ENEX=dict(local_draft_exported=True,xsd_validation=False,authorized_import=False),
                ISO13789_complete_review='TODO',complete_penb_accepted=False,can_issue=False,
                artifact_sha256={name:digest(output/name) for name in ['report.pdf','configuration.json','protocol-data.json','enex-draft.xml','enex-export-audit.json','replay.zip','manifest.json']})
            dump(output/'summary.json',summary)
            print(json.dumps(dict(checks=len(checks),passed=summary['passed'],output=str(output),pages=page_count)),flush=True)
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args().output.resolve())
